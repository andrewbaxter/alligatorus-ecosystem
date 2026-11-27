"""java.atz, part one: the representation the java target compiles to, shared by its types (java_types.py), its
declarations (java_declarations.py), its hooks (java_hooks.py) and its module (java.py). See java.py.

Code is a list of symbolic JVM instructions (`java_instruction`: opcodes with their operands, labels as ints, members by
name and descriptor, function symbols by name), replayed into a jvm_assembler.atz method builder when the application
assembles its classes (`host_class_bytes`). Every value lives in a local: an operation loads its operands, runs, and
stores its result into a fresh local, so the operand stack is empty between statements and control flow never crosses a
non-empty stack; a `java_value` names a value's type and where it is (`java_operand`: a local, a constant, a static
field, an instance field of an object in a local, an element of an array in a local, a function symbol or a JDK static
method: a `MethodHandle` constant when loaded). A function compiles in a `java_module`, a builder of its own (locals,
labels, the landings' locals and classes, the units and dependency cells it uses); a compiled function is a `java_unit`
whose spec is a method (`function`), a declared type's class a `java_unit` whose spec is a class (`class`); every unit
carries the builder's items as its needs (`java_needs`, gathered transitively when the application assembles) and the
location its assembly errors are reported at."""

import functools

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    accessor,
    body,
    code_type,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_object,
    has_aspect,
    inner_field,
    int_type,
    loc,
    loc_type,
    lowered_object_type,
    method,
    construct,
    outer,
    reinterpret,
    return_method,
    string_type,
    object_type,
    eval_type,
    xx,
    xx_type,
)
from . import assembler
from . import jar as jar_module
from .assembler import AssemblerShorthands
from .assembler_tables import ARRAY_TYPES, HANDLE_KINDS, OP

TARGET = "java"
MAJOR = 65  # Java 21

# the JVM sorts of a type's values: how they load, store, return and how many local slots they take
SORT_INT, SORT_LONG, SORT_FLOAT, SORT_DOUBLE, SORT_REFERENCE, SORT_VOID = range(6)
LOAD_OPCODES = {
    SORT_INT: OP["iload"],
    SORT_LONG: OP["lload"],
    SORT_FLOAT: OP["fload"],
    SORT_DOUBLE: OP["dload"],
    SORT_REFERENCE: OP["aload"],
}
STORE_OPCODES = {
    SORT_INT: OP["istore"],
    SORT_LONG: OP["lstore"],
    SORT_FLOAT: OP["fstore"],
    SORT_DOUBLE: OP["dstore"],
    SORT_REFERENCE: OP["astore"],
}
RETURN_OPCODES = {
    SORT_INT: OP["ireturn"],
    SORT_LONG: OP["lreturn"],
    SORT_FLOAT: OP["freturn"],
    SORT_DOUBLE: OP["dreturn"],
    SORT_REFERENCE: OP["areturn"],
    SORT_VOID: OP["return"],
}
# array element access by the element's descriptor: (load, store, newarray code)
ARRAY_OPCODES = {
    "I": ("iaload", "iastore", ARRAY_TYPES["int"]),
    "J": ("laload", "lastore", ARRAY_TYPES["long"]),
    "F": ("faload", "fastore", ARRAY_TYPES["float"]),
    "D": ("daload", "dastore", ARRAY_TYPES["double"]),
    "B": ("baload", "bastore", ARRAY_TYPES["byte"]),
    "Z": ("baload", "bastore", ARRAY_TYPES["boolean"]),
    "S": ("saload", "sastore", ARRAY_TYPES["short"]),
    "C": ("caload", "castore", ARRAY_TYPES["char"]),
}
OBJECT = "java/lang/Object"
METHOD_HANDLE = "java/lang/invoke/MethodHandle"
HANDLE_DESCRIPTOR = "L" + METHOD_HANDLE + ";"
ERROR = "java/lang/Error"
EXCEPTION = "java/lang/Exception"
THROWABLE = "java/lang/Throwable"
OBJECT_METHODS = "java/lang/runtime/ObjectMethods"
OBJECT_METHODS_DESCRIPTOR = (
    "(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/TypeDescriptor;Ljava/lang/Class;"
    "Ljava/lang/String;[Ljava/lang/invoke/MethodHandle;)Ljava/lang/Object;"
)
# the bytes a str key's text may not hold to be a field name as it is
FIELD_NAME_FORBIDDEN = [ord(c) for c in ".;[/"]
# the constant pool slots a holder class packs function methods up to (the limit is 65534)
POOL_PACK = 60000

# pool constants of an invokedynamic site
POOL_CONSTANT_KINDS = {
    "class": [("name", "string")],
    "string": [("value", "string")],
    "handle": [
        ("kind", "int"),
        ("owner", "string"),
        ("name", "string"),
        ("descriptor", "string"),
        ("interface", "bool"),
    ],
}
# the symbolic instructions
INSTRUCTION_KINDS = {
    "no_operand": [("opcode", "int")],
    "local": [("opcode", "int"), ("index", "int")],
    "iinc": [("index", "int"), ("delta", "int")],
    "push_int": [("value", "int")],
    "push_long": [("value", "long")],
    "push_float": [("bits", "uint")],
    "push_double": [("bits", "ulong")],
    "push_string": [("value", "string")],
    "field": [("opcode", "int"), ("owner", "string"), ("name", "string"), ("descriptor", "string")],
    "invoke": [
        ("opcode", "int"),
        ("owner", "string"),
        ("name", "string"),
        ("descriptor", "string"),
        ("interface", "bool"),
    ],  # a function symbol's static method (relocated into its holder class at assembly): the call, the handle
    "call_function": [("symbol", "string"), ("descriptor", "string")],
    "push_function": [("symbol", "string"), ("descriptor", "string")],
    # a method handle constant of a JDK member
    "push_handle": [
        ("kind", "int"),
        ("owner", "string"),
        ("name", "string"),
        ("descriptor", "string"),
        ("interface", "bool"),
    ],
    "invokedynamic": [
        ("name", "string"),
        ("descriptor", "string"),
        ("handle", "java_pool_constant"),
        ("arguments", "list_java_pool_constant"),
    ],
    "type_operation": [("opcode", "int"), ("name", "string")],
    "newarray": [("atype", "int")],
    "jump": [("opcode", "int"), ("label", "int")],
    "mark": [("label", "int")],
    # a guarded region whose catch class is the class of the landing `dest`, resolved at the end of the function
    "guard": [("start", "int"), ("end", "int"), ("handler", "int"), ("dest", "jump_key")],
    "try_catch": [("start", "int"), ("end", "int"), ("handler", "int"), ("catch", "option_string")],
    "line": [("line_number", "int")],
}
# where a value is
OPERAND_KINDS = {
    "local": [("index", "int")],
    "constant_int": [("value", "int")],
    "constant_long": [("value", "long")],
    "constant_float": [("bits", "uint")],
    "constant_double": [("bits", "ulong")],
    "constant_string": [("value", "string")],
    "constant_null": [],
    "static_field": [("owner", "string"), ("name", "string"), ("descriptor", "string")],
    "field": [("object_local", "int"), ("owner", "string"), ("name", "string"), ("descriptor", "string")],
    # an element of the array in local `array_local` at the index in local `index` (`descriptor`: the element's)
    "element": [("array_local", "int"), ("index", "int"), ("descriptor", "string")],
    # a function value: a function's symbol, or a JDK static method (`interface`: declared on an interface)
    "symbol": [("name", "string")],
    "static_method": [("owner", "string"), ("name", "string"), ("interface", "bool")],
}


class JavaShorthands(AssemblerShorthands):
    """Shorthands for the java target's builders: the assembler builder's (`A`: types, lists, arithmetic) plus the
    symbolic instructions and value sources."""

    def __init__(self, builder, library):
        super().__init__(builder, library)
        # map values are boxed
        self.int_box = builder.module_builder.types_int_box()

    def field_type(self, name):
        builder = self.builder
        if name == "option_string":
            return self.library.option_type(self.string_type)
        if name == "jump_key":
            return builder.types_jump_key()
        if name == "java_pool_constant":
            return self.library.union_type("java_pool_constant")
        if name == "list_java_pool_constant":
            return builder.list_type(self.library.union_type("java_pool_constant"))
        return super().field_type(name)

    def symbolic_instruction(self, tag, **fields):
        """A symbolic instruction value (in a body)."""
        library = self.library
        return library.union_value(
            "java_instruction",
            tag,
            library.make("instruction_" + tag, *[entry(key, value) for key, value in fields.items()]),
        )

    def operand(self, tag, **fields):
        library = self.library
        return library.union_value(
            "java_operand", tag, library.make("operand_" + tag, *[entry(key, value) for key, value in fields.items()])
        )

    def opcode(self, name):
        return self.symbolic_instruction("no_operand", opcode=self.int_of(OP[name]))

    def local(self, name, index):
        return self.symbolic_instruction("local", opcode=self.int_of(OP[name]), index=index)

    def jump(self, name, label):
        return self.symbolic_instruction("jump", opcode=self.int_of(OP[name]), label=label)

    def mark(self, label):
        return self.symbolic_instruction("mark", label=label)

    def field(self, name, owner, field_name, descriptor):
        return self.symbolic_instruction(
            "field", opcode=self.int_of(OP[name]), owner=owner, name=field_name, descriptor=descriptor
        )

    def invoke(self, name, owner, method_name, descriptor, is_interface=None):
        interface_flag = self.library.false() if is_interface is None else is_interface
        return self.symbolic_instruction(
            "invoke",
            opcode=self.int_of(OP[name]),
            owner=owner,
            name=method_name,
            descriptor=descriptor,
            interface=interface_flag,
        )

    def type_instruction(self, name, class_name):
        return self.symbolic_instruction("type_operation", opcode=self.int_of(OP[name]), name=class_name)

    def string(self, text):
        return self.builder.string(text)


def instructions_new(builder):
    return builder.list_new(builder.lower(builder.use("java_instruction_type")))


def call_arguments_converted(builder):
    """The module function `java_call_arguments`: a call's argument converted to its parameters
    (`target_builder.call_arguments_function`), each operand the converted code value itself."""
    return target_builder.call_arguments_function(
        builder,
        "java",
        lambda: target_builder.object_type(builder, "java_module"),
        lambda: builder.use("java_instruction_type"),
        functools.partial(code_value_type, builder),
        lambda out, code: append_code(builder, out, code),
        lambda xx_, loc_, module, type_, code_value: target_builder.must_ok(
            builder, target_builder.cast_value(builder, xx_, loc_, type_, code_value)
        ),
        lambda code_value: code_value,
        False,
    )


def java_value(builder, type_, operand, temporary=False, place=False):
    """A java value: its type and where it is (`src`). `temp`: a fresh local of its own (a binding reuses it);
    `place`: it can be assigned to (a local binding, a field, an array element)."""
    return target_builder.temporary_place_value(builder, "java_value", type_, "src", operand, temporary, place)


def java_value_of(builder, code_value):
    return reinterpret(builder, code_value_value(builder, code_value), "java_value")


def java_code_value(builder, code, type_, operand, temporary=False, place=False):
    """A code value of the java value of type `ty_` at `src`."""
    return target_builder.code_value_of(builder, code, java_value(builder, type_, operand, temporary, place))


def java_value_operand(builder, code_value):
    return builder.call_method(java_value_of(builder, code_value), "src", builder.tuple())


def append_code(builder, out, code):
    return host_call_record(builder, "host_append", entry("out", out), entry("code", code))


def host_call(builder, name, argument_value):
    return target_builder.host_call(builder, name, argument_value)


def host_call_record(builder, name, *fields):
    return target_builder.host_call_record(builder, name, *fields)


def code_of(builder, instructions):
    return host_call(builder, "host_code", instructions)


def load(builder, out, code_value):
    """Appends the loads of the value `cv` to `out` (its code is appended by the caller) (the module function
    `java_load`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_load",
            [
                ("xx", functools.partial(target_builder.xx_type, builder)),
                ("out", lambda: builder.list_type(builder.use("java_instruction_type"))),
                ("value", functools.partial(target_builder.code_value_type, builder)),
            ],
            lambda: None,
            lambda: body(
                builder,
                builder.foreach(
                    host_call_record(
                        builder,
                        "host_load",
                        entry("xx", xx(builder)),
                        entry("value", java_value_of(builder, argument(builder, "value"))),
                    ),
                    "__instruction",
                    target_builder.push(builder, argument(builder, "out"), builder.use("__instruction")),
                ),
            ),
        ),
        entry("xx", xx(builder)),
        entry("out", out),
        entry("value", code_value),
    )


def current_module(builder):
    return current_module_in(builder, builder.module_builder.types_code_value())


def current_module_in(builder, result_inner):
    return target_builder.target_module_current(builder, "java", result_inner)


def current_module_must(builder, xx_):
    return builder.call_method(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(builder.field(xx_, "target"), lowered_object_type(builder, "java_target")),
        ),
        "module",
        builder.tuple(),
    )


def sort_of(builder, xx_, type_):
    return aspect_call(builder, xx_, type_, "aspect_java_type", "sort")


def descriptor_of(builder, xx_, type_):
    return aspect_call(builder, xx_, type_, "aspect_java_type", "descriptor")


def method_descriptor_of(builder, xx_, type_):
    """The method descriptor of the function type `typ` (its values are method handles: `desc_of` is the handle's)."""
    return aspect_call(builder, xx_, type_, "aspect_function", "method_descriptor")


def class_of(builder, xx_, type_):
    """The internal class name of the reference type `typ`."""
    return host_call(builder, "host_class_of_descriptor", descriptor_of(builder, xx_, type_))


def width_of(builder, xx_, type_):
    return host_call(builder, "host_width", sort_of(builder, xx_, type_))


def fresh_local(builder, module, type_):
    """A fresh local of the module `mod` for a value of type `typ`."""
    return builder.call_method(module, "fresh_local", width_of(builder, xx(builder), type_))


def store_into(builder, out, index, type_):
    """Appends the store of the stack top into local `index` (a value of type `typ`): the module function
    `java_store_into`."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_store_into",
            [
                ("xx", functools.partial(xx_type, builder)),
                ("out", lambda: builder.list_type(builder.use("java_instruction_type"))),
                ("index", functools.partial(target_builder.int_type, builder)),
                ("type", functools.partial(eval_type, builder)),
            ],
            lambda: None,
            functools.partial(_store_into_body, builder),
        ),
        entry("xx", xx(builder)),
        entry("out", out),
        entry("index", index),
        entry("type", type_),
    )


def _store_into_body(builder):
    return body(
        builder,
        target_builder.push(
            builder,
            argument(builder, "out"),
            host_call_record(
                builder,
                "host_store",
                entry("index", argument(builder, "index")),
                entry("sort", sort_of(builder, xx(builder), argument(builder, "type"))),
            ),
        ),
    )


def push_opcode(builder, shorthands, out, name):
    """Appends the operand-less instruction `name` to `out` (the module function `java_push_opcode`)."""
    return push_opcode_value(builder, shorthands, out, builder.int_of(OP[name]))


def push_opcode_value(builder, shorthands, out, opcode):
    """Appends the operand-less instruction of the opcode `opcode` (an int expression) to `out` (the module function
    `java_push_opcode`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_push_opcode",
            [
                ("out", lambda: builder.list_type(builder.use("java_instruction_type"))),
                ("opcode", functools.partial(target_builder.int_type, builder)),
            ],
            lambda: None,
            functools.partial(_push_opcode_body, builder, shorthands),
        ),
        entry("out", out),
        entry("opcode", opcode),
    )


def opcodes_operation(builder, shorthands, names):
    """The instructions of the operand-less instructions `names`, in order (the module function `java_opcodes`)."""
    return opcodes_operation_of(
        builder,
        shorthands,
        builder.list_new(target_builder.int_type(builder), *[builder.int_of(OP[name]) for name in names]),
    )


def opcodes_operation_of(builder, shorthands, opcodes):
    """The instructions of the operand-less instructions of the opcodes `opcodes` (a list of ints), in order (the
    module function `java_opcodes`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_opcodes",
            [("opcodes", lambda: builder.list_type(target_builder.int_type(builder)))],
            lambda: builder.list_type(builder.use("java_instruction_type")),
            functools.partial(_opcodes_operation_body, builder, shorthands),
        ),
        entry("opcodes", opcodes),
    )


def _opcodes_operation_body(builder, shorthands):
    return body(
        builder,
        builder.let("operation", instructions_new(builder)),
        builder.foreach(
            argument(builder, "opcodes"),
            "opcode",
            push_opcode_value(builder, shorthands, builder.use("operation"), builder.use("opcode")),
        ),
        builder.return_(builder.use("operation")),
    )


def _push_opcode_body(builder, shorthands):
    return body(
        builder,
        target_builder.push(
            builder,
            argument(builder, "out"),
            shorthands.symbolic_instruction("no_operand", opcode=argument(builder, "opcode")),
        ),
    )


def is_java(builder, xx_, code_value):
    return host_call_record(builder, "host_is_java", entry("xx", xx_), entry("cv", code_value))


def converted_to(builder, type_, code_value):
    """`cv` converted to the java type `ty_` (in a body returning eresult(cve))."""
    return target_builder.unwrap_code_value_method(
        builder, target_builder.cast_value(builder, xx(builder), loc(builder), type_, code_value)
    )


def result_local(builder, out, module, type_, loads):
    """Appends `loads` (statements appending the operation's instructions to `out`), then stores the stack top into a
    fresh local of `mod`, bound as `__rl`; yields the value in it (a temp)."""
    return builder.sequence(
        builder.let("__result_local", fresh_local(builder, module, type_)),
        *loads,
        store_into(builder, out, builder.use("__result_local"), type_),
    )


def value_type(builder, xx_, type_):
    """The java type holding the values of `typ`: a declaration's stand-in (a dependency, a static) is the type it
    names; any other type is itself."""
    return builder.if_else(
        has_aspect(builder, xx_, type_, "java_function_dependency_interface"),
        aspect_call(builder, xx_, type_, "java_function_dependency_interface", "type"),
        builder.if_else(
            has_aspect(builder, xx_, type_, "aspect_static"),
            aspect_call(builder, xx_, type_, "aspect_static", "type"),
            type_,
        ),
    )


def ensure_local(builder, shorthands, out, module, code_value, type_, bind="__local"):
    """Statements binding `bind` to a local holding the value `cv` (its own local, or a fresh one it is stored into);
    the value's code is appended by the caller."""
    return [
        builder.let(bind + "_value", java_value_of(builder, code_value)),
        builder.let(
            bind,
            shorthands.match(
                builder.call_method(builder.use(bind + "_value"), "src", builder.tuple()),
                bind + "_operand",
                [("local", builder.field(builder.use(bind + "_operand"), "index"))],
                builder.module_builder.labeled(
                    bind + "_block",
                    builder.sequence(
                        builder.let(bind + "_new", fresh_local(builder, module, type_)),
                        load(builder, out, code_value),
                        store_into(builder, out, builder.use(bind + "_new"), type_),
                        builder.module_builder.return_to(bind + "_block", builder.use(bind + "_new")),
                    ),
                ),
            ),
        ),
    ]


def exception_classes(builder, xx_, throws_option):
    """The `Exceptions` entries of a function type's `throws` (an option of a class type): its class, or none."""
    return builder.match_of(
        throws_option,
        "__exception_types",
        None,
        entry("some", builder.list_new(string_type(builder), class_of(builder, xx_, builder.use("__exception_types")))),
        entry("none", builder.list_new(string_type(builder))),
    )


def java_method_record(builder, name, descriptor, flags, instructions, throws=None):
    """A `java_method` value (in a body)."""
    return builder.module_builder.as_(
        builder.record(
            entry("name", name),
            entry("descriptor", descriptor),
            entry("flags", flags),
            entry("instructions", instructions),
            entry("throws", builder.list_new(string_type(builder)) if throws is None else throws),
        ),
        builder.lower(builder.use("java_method_record_type")),
    )


def java_class_record(builder, name, super_name, interfaces, flags, fields, methods, permitted=None):
    """A `java_class` value (in a body)."""
    return builder.module_builder.as_(
        builder.record(
            entry("name", name),
            entry("super_name", super_name),
            entry("interfaces", interfaces),
            entry("flags", flags),
            entry("fields", fields),
            entry("methods", methods),
            entry("permitted", builder.list_new(string_type(builder)) if permitted is None else permitted),
        ),
        builder.lower(builder.use("java_class_record_type")),
    )


# --- records, unions and objects ---


def records(builder, library, shorthands, statements):
    """The constant, instruction and source unions, the class specification records, the unit spec union, the
    builder's bookkeeping records."""
    for kind, fields in POOL_CONSTANT_KINDS.items():
        library.record(statements, "pool_constant_" + kind)
        library.implement(
            statements,
            "pool_constant_" + kind,
            *[entry(name, shorthands.field_type(type_name)) for name, type_name in fields],
        )
    library.union(statements, "java_pool_constant")
    for kind in POOL_CONSTANT_KINDS:
        library.variant(statements, "java_pool_constant", kind, "pool_constant_" + kind)
    statements.append(builder.let("java_pool_constant_type", library.union_type("java_pool_constant")))
    for kind, fields in INSTRUCTION_KINDS.items():
        library.record(statements, "instruction_" + kind)
        library.implement(
            statements,
            "instruction_" + kind,
            *[entry(name, shorthands.field_type(type_name)) for name, type_name in fields],
        )
    library.union(statements, "java_instruction")
    for kind in INSTRUCTION_KINDS:
        library.variant(statements, "java_instruction", kind, "instruction_" + kind)
    statements.append(builder.let("java_instruction_type", library.union_type("java_instruction")))
    for kind, fields in OPERAND_KINDS.items():
        library.record(statements, "operand_" + kind)
        library.implement(
            statements,
            "operand_" + kind,
            *[entry(name, shorthands.field_type(type_name)) for name, type_name in fields],
        )
    library.union(statements, "java_operand")
    for kind in OPERAND_KINDS:
        library.variant(statements, "java_operand", kind, "operand_" + kind)
    statements.append(builder.let("java_operand_type", library.union_type("java_operand")))
    library.record(statements, "java_field")
    library.implement(
        statements,
        "java_field",
        entry("name", shorthands.string_type),
        entry("descriptor", shorthands.string_type),
        entry("flags", shorthands.int),
    )
    library.record(statements, "java_method")
    library.implement(
        statements,
        "java_method",
        entry("name", shorthands.string_type),
        entry("descriptor", shorthands.string_type),
        entry("flags", shorthands.int),
        entry("instructions", builder.list_type(library.union_type("java_instruction"))),
        entry("throws", builder.list_type(shorthands.string_type)),
    )
    library.record(statements, "java_class")
    library.implement(
        statements,
        "java_class",
        entry("name", shorthands.string_type),
        entry("super_name", shorthands.string_type),
        entry("interfaces", builder.list_type(shorthands.string_type)),
        entry("flags", shorthands.int),
        entry("fields", builder.list_type(library.record_type("java_field"))),
        entry("methods", builder.list_type(library.record_type("java_method"))),
        entry("permitted", builder.list_type(shorthands.string_type)),
    )
    # a unit's spec: a class, or a function's static method (packed into a holder class by the application)
    library.record(statements, "unit_spec_class")
    library.implement(statements, "unit_spec_class", entry("class", library.record_type("java_class")))
    library.record(statements, "unit_spec_function")
    library.implement(statements, "unit_spec_function", entry("method", library.record_type("java_method")))
    # a jar dependency: the `type_jar` object (java_jar.py) as an `eval.value` (the object type is defined after
    # the records)
    library.record(statements, "unit_spec_jar")
    library.implement(statements, "unit_spec_jar", entry("jar", builder.module_builder.eval_value()))
    library.union(statements, "java_unit_spec")
    library.variant(statements, "java_unit_spec", "class", "unit_spec_class")
    library.variant(statements, "java_unit_spec", "function", "unit_spec_function")
    library.variant(statements, "java_unit_spec", "jar", "unit_spec_jar")
    library.record(statements, "java_slot")
    library.implement(statements, "java_slot", entry("key", builder.types_jump_key()), entry("index", shorthands.int))
    library.record(statements, "java_label")
    library.implement(statements, "java_label", entry("key", builder.types_jump_key()), entry("label", shorthands.int))
    library.record(statements, "java_parameter")
    library.implement(
        statements, "java_parameter", entry("name", shorthands.string_type), entry("type", eval_type(builder))
    )
    # the landings' classes: a landing catching a class, a landing passing on to its parent (or out of the function)
    library.record(statements, "java_landing_class")
    library.implement(
        statements, "java_landing_class", entry("key", builder.types_jump_key()), entry("class", shorthands.string_type)
    )
    library.record(statements, "java_landing_parent")
    library.implement(
        statements,
        "java_landing_parent",
        entry("key", builder.types_jump_key()),
        entry("parent", library.option_type(builder.types_jump_key())),
    )


def objects(builder, library, shorthands, statements):
    """`java_code`, `java_value`, `java_binding`, `java_dependency_cell`, `java_dependency_use`, `java_unit`,
    `java_needs`, `java_module`, `java_target`, the type objects."""
    target_builder.define_interface(
        builder,
        statements,
        "aspect_java_type",
        entry("descriptor", string_type(builder)),
        entry("sort", int_type(builder)),
        entry("base", eval_type(builder)),
    )
    for marker in [
        "aspect_int",
        "aspect_long",
        "aspect_float",
        "aspect_double",
        "aspect_bool",
        "aspect_byte",
        "aspect_short",
        "aspect_char",
        "aspect_string",
        "aspect_void",
        "aspect_unit",
    ]:
        target_builder.define_interface(builder, statements, marker)
    target_builder.define_interface(
        builder,
        statements,
        "aspect_function",
        entry("parameters", builder.list_type(eval_type(builder))),
        entry("return_type", eval_type(builder)),
        entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
        entry("method_descriptor", string_type(builder)),
    )
    target_builder.define_interface(builder, statements, "aspect_array", entry("element", eval_type(builder)))
    target_builder.define_interface(builder, statements, "aspect_array_new", entry("element", eval_type(builder)))
    target_builder.define_interface(builder, statements, "aspect_is", entry("type", eval_type(builder)))
    target_builder.define_interface(builder, statements, "aspect_cast", entry("type", eval_type(builder)))
    target_builder.define_interface(builder, statements, "java_module_interface")
    target_builder.define_interface(builder, statements, "aspect_binding")
    target_builder.define_interface(builder, statements, "java_throw_interface")
    target_builder.define_interface(builder, statements, "java_panic_interface")
    define_object(
        builder,
        statements,
        "java_code",
        "java code",
        builder.record(entry("instructions", builder.list_type(builder.use("java_instruction_type")))),
    )
    statements.append(
        builder.implement_interface(builder.use("java_code"), builder.module_builder.builtin("eval", "code_dyn"))
    )
    method(
        builder,
        statements,
        "java_code",
        "instructions",
        builder.tuple(),
        builder.list_type(builder.use("java_instruction_type")),
        inner_field(builder, "instructions"),
    )
    define_object(
        builder,
        statements,
        "java_value",
        "java value",
        builder.record(
            entry("type", eval_type(builder)),
            entry("src", builder.use("java_operand_type")),
            entry("temp", shorthands.bool),
            entry("place", shorthands.bool),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("java_value"),
            builder.field(builder.use("values"), "retag"),
            entry(
                "retag",
                java_value(
                    builder,
                    builder.use("arg"),
                    inner_field(builder, "src"),
                    inner_field(builder, "temp"),
                    inner_field(builder, "place"),
                ),
            ),
        )
    )
    accessor(builder, statements, "java_value", "type", eval_type(builder))
    accessor(builder, statements, "java_value", "src", builder.use("java_operand_type"))
    accessor(builder, statements, "java_value", "temp", shorthands.bool)
    accessor(builder, statements, "java_value", "place", shorthands.bool)
    statements.append(
        builder.implement_interface(
            builder.use("java_value"),
            builder.module_builder.eval_value(),
            entry("type", inner_field(builder, "type")),
            entry("artifact_exporter", target_builder.artifact_exporter_implementation(builder, "java_value")),
        )
    )
    # a binding: a local of the type
    define_object(
        builder,
        statements,
        "java_binding",
        "java binding",
        builder.record(entry("index", shorthands.int), entry("type", eval_type(builder))),
    )
    accessor(builder, statements, "java_binding", "index", shorthands.int)
    accessor(builder, statements, "java_binding", "type", eval_type(builder))
    statements.append(
        builder.implement_interface(builder.use("java_binding"), builder.module_builder.eval_binding_slot())
    )
    statements.append(
        builder.implement_interface(
            builder.use("java_binding"),
            builder.field(builder.use("values"), "retag_slot"),
            entry(
                "retag_slot",
                construct(
                    builder,
                    "java_binding",
                    entry("index", inner_field(builder, "index")),
                    entry("type", builder.use("arg")),
                ),
            ),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("java_binding"),
            builder.module_builder.eval_binding(),
            entry(
                "use",
                target_builder.ok_code_value(
                    builder,
                    target_builder.code_value_of(
                        builder,
                        argument(builder, "code"),
                        java_value(
                            builder,
                            inner_field(builder, "type"),
                            shorthands.operand("local", index=inner_field(builder, "index")),
                            place=True,
                        ),
                    ),
                ),
            ),
            entry("drop", target_builder.binding_drop_body(builder)),
            entry("fork", outer(builder)),
            entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )
    target_builder.define_empty_binding(builder, statements, "java_empty_binding", "java empty value binding")
    target_builder.dependency_cell(builder, statements, "java_dependency_cell", "java dependency cell")
    target_builder.define_record(
        builder,
        statements,
        "java_dependency_use",
        "java dependency use",
        [("cell", object_type(builder, "java_dependency_cell")), ("loc", loc_type(builder))],
    )
    target_builder.define_interface(
        builder,
        statements,
        "java_function_dependency_interface",
        entry("id", target_builder.unique_type(builder)),
        entry("name", string_type(builder)),
        entry("parameters", builder.list_type(string_type(builder))),
        entry("type", eval_type(builder)),
        entry("cell", object_type(builder, "java_dependency_cell")),
    )
    target_builder.define_interface(
        builder,
        statements,
        "aspect_static",
        entry("owner", string_type(builder)),
        entry("name", string_type(builder)),
        entry("type", eval_type(builder)),
        entry("is_field", shorthands.bool),
        entry("is_interface", shorthands.bool),
    )
    # a unit: its symbol (a class name, or a function's symbol), its spec, what it needs (a `java_needs`, as an
    # `eval.value`) and where its assembly errors are reported
    target_builder.define_record(
        builder,
        statements,
        "java_unit",
        "java unit",
        [
            ("symbol", string_type(builder)),
            ("spec", library.union_type("java_unit_spec")),
            ("needs", builder.module_builder.eval_value()),
            ("loc", loc_type(builder)),
        ],
    )
    define_object(
        builder,
        statements,
        "java_needs",
        "java needs",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("funcs", builder.list_type(object_type(builder, "java_unit"))),
            entry("type_units", builder.list_type(object_type(builder, "java_unit"))),
            entry("uses", builder.list_type(object_type(builder, "java_dependency_use"))),
        ),
    )
    for field, field_type in [
        ("id", target_builder.unique_type(builder)),
        ("funcs", builder.list_type(object_type(builder, "java_unit"))),
        ("type_units", builder.list_type(object_type(builder, "java_unit"))),
        ("uses", builder.list_type(object_type(builder, "java_dependency_use"))),
    ]:
        accessor(builder, statements, "java_needs", field, field_type)
    _needs_gather(builder, library, shorthands, statements)
    # the function builder: counters, locals, labels, the landings' slots and classes, the exception destinations
    # transferred to, the function's exception class, the units and cells it uses
    define_object(
        builder,
        statements,
        "java_module",
        "java module",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("fresh_count", shorthands.int),
            entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            entry("locals", shorthands.int),
            entry("funcs", builder.list_type(object_type(builder, "java_unit"))),
            entry("type_units", builder.list_type(object_type(builder, "java_unit"))),
            entry("uses", builder.list_type(object_type(builder, "java_dependency_use"))),
            entry("labels", builder.list_type(library.record_type("java_label"))),
            entry("exits", builder.list_type(library.record_type("java_slot"))),
            entry("exception_slots", builder.list_type(library.record_type("java_slot"))),
            entry("landing_classes", builder.list_type(library.record_type("java_landing_class"))),
            entry("landing_parents", builder.list_type(library.record_type("java_landing_parent"))),
            entry("dests", builder.list_type(builder.types_jump_key())),
            entry("exception_class", builder.call(builder.module_builder.types_option(), string_type(builder))),
        ),
    )
    define_object(
        builder,
        statements,
        "java_target",
        "java target",
        builder.record(entry("module", object_type(builder, "java_module"))),
    )
    accessor(builder, statements, "java_target", "module", object_type(builder, "java_module"))
    accessor(builder, statements, "java_module", "id", target_builder.unique_type(builder))
    accessor(builder, statements, "java_module", "funcs", builder.list_type(object_type(builder, "java_unit")))
    accessor(builder, statements, "java_module", "uses", builder.list_type(object_type(builder, "java_dependency_use")))
    for marker_object in ["java_module"]:
        target_builder.marker_type(
            builder,
            statements,
            marker_object,
            marker_object,
            marker_object + "_interface",
            builder.aspect_dispatch(target_builder.lower_use(builder, marker_object + "_interface_id")),
        )
        statements.append(
            builder.implement_interface(builder.use(marker_object), object_type(builder, marker_object + "_interface"))
        )
    # the type objects (implemented by java_types.py and java_declarations.py) and their identity markers
    for object_name, descriptor in [
        ("type_int", "java int type"),
        ("type_long", "java long type"),
        ("type_float", "java float type"),
        ("type_double", "java double type"),
        ("type_byte", "java byte type"),
        ("type_short", "java short type"),
        ("type_char", "java char type"),
        ("type_bool", "java bool type"),
        ("type_string", "java string type"),
        ("type_void", "java void type"),
        ("type_unit", "java unit type"),
        ("java_throw", "java throw"),
        ("java_panic", "java panic"),
    ]:
        define_object(builder, statements, object_name, descriptor, builder.tuple())
    define_object(
        builder,
        statements,
        "type_function",
        "java function type",
        builder.record(
            entry("parameters", builder.list_type(eval_type(builder))),
            entry("return_type", eval_type(builder)),
            entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            entry("method_descriptor", string_type(builder)),
        ),
    )
    # an array type and its constructor carry the element's descriptor (a type answers its descriptor without a
    # context)
    define_object(
        builder,
        statements,
        "type_array",
        "java array type",
        builder.record(entry("element", eval_type(builder)), entry("descriptor", string_type(builder))),
    )
    define_object(
        builder,
        statements,
        "type_array_new",
        "java array constructor",
        builder.record(entry("element", eval_type(builder)), entry("descriptor", string_type(builder))),
    )
    define_object(builder, statements, "type_is", "java instanceof", builder.record(entry("type", eval_type(builder))))
    define_object(builder, statements, "type_cast", "java checkcast", builder.record(entry("type", eval_type(builder))))
    keys_type = builder.list_type(builder.module_builder.types_constkey())
    unit_option_type = builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit"))
    members_type = builder.list_type(
        builder.record(
            entry("key", builder.module_builder.types_constkey()),
            entry("name", string_type(builder)),
            entry("type", eval_type(builder)),
        )
    )
    variants_type = builder.list_type(
        builder.record(entry("key", builder.module_builder.types_constkey()), entry("type", eval_type(builder)))
    )
    define_object(
        builder,
        statements,
        "type_record",
        "java record type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("symbol", string_type(builder)),
            entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            entry("implemented", shorthands.bool),
            entry("keys", keys_type),
            entry("elements", builder.list_type(eval_type(builder))),
            entry("names", builder.list_type(string_type(builder))),
            entry("super_name", string_type(builder)),
            entry("constructor_descriptor", string_type(builder)),
            entry("unit", unit_option_type),
        ),
    )
    define_object(
        builder,
        statements,
        "type_tagged",
        "java tagged union type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("symbol", string_type(builder)),
            entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            entry("implemented", shorthands.bool),
            entry("variants", variants_type),
            entry("unit", unit_option_type),
            entry("java_units", builder.list_type(object_type(builder, "java_unit"))),
        ),
    )
    define_object(
        builder,
        statements,
        "type_variant",
        "java variant constructor",
        builder.record(
            entry("type", eval_type(builder)),
            entry("key", builder.module_builder.types_constkey()),
            entry("index", shorthands.int),
            entry("payload", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        statements,
        "type_object",
        "java object type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("name", string_type(builder)),
            entry("host", shorthands.bool),
            entry("interface", shorthands.bool),
            entry("methods", members_type),
            entry("fields", members_type),
            entry("unit", unit_option_type),
        ),
    )
    define_object(
        builder,
        statements,
        "type_host_new",
        "java host constructor",
        builder.record(entry("class", eval_type(builder)), entry("parameters", builder.list_type(eval_type(builder)))),
    )
    define_object(
        builder,
        statements,
        "type_method_reference",
        "java method reference",
        builder.record(
            entry("object", eval_type(builder)), entry("name", string_type(builder)), entry("sig", eval_type(builder))
        ),
    )
    define_object(
        builder,
        statements,
        "type_implementation",
        "java implementation type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("symbol", string_type(builder)),
            entry("name", string_type(builder)),
            entry("object", eval_type(builder)),
            entry("inner", eval_type(builder)),
            entry("methods", members_type),
            entry("unit", object_type(builder, "java_unit")),
        ),
    )
    define_object(
        builder,
        statements,
        "type_implementation_new",
        "java implementation constructor",
        builder.record(entry("type", eval_type(builder))),
    )
    target_builder.define_interface(
        builder,
        statements,
        "aspect_record",
        entry("keys", keys_type),
        entry("elements", builder.list_type(eval_type(builder))),
        entry("id", target_builder.unique_type(builder)),
        entry("symbol", string_type(builder)),
        entry("super_name", string_type(builder)),
    )
    target_builder.define_interface(
        builder,
        statements,
        "aspect_tagged",
        entry("variants", variants_type),
        entry("id", target_builder.unique_type(builder)),
        entry("symbol", string_type(builder)),
    )
    target_builder.define_interface(
        builder,
        statements,
        "aspect_variant",
        entry("type", eval_type(builder)),
        entry("key", builder.module_builder.types_constkey()),
    )
    target_builder.define_interface(
        builder,
        statements,
        "aspect_object",
        entry("id", target_builder.unique_type(builder)),
        entry("name", string_type(builder)),
        entry("host", shorthands.bool),
        entry("interface", shorthands.bool),
    )
    target_builder.define_interface(
        builder,
        statements,
        "aspect_method_reference",
        entry("object", eval_type(builder)),
        entry("name", string_type(builder)),
    )
    target_builder.define_interface(
        builder,
        statements,
        "aspect_implementation",
        entry("id", target_builder.unique_type(builder)),
        entry("object", eval_type(builder)),
        entry("inner", eval_type(builder)),
        entry("methods", members_type),
    )
    target_builder.define_interface(builder, statements, "aspect_implementation_new", entry("type", eval_type(builder)))
    target_builder.define_interface(
        builder,
        statements,
        "aspect_host_new",
        entry("class", eval_type(builder)),
        entry("parameters", builder.list_type(eval_type(builder))),
    )


def module_new_statements(builder, id_expr):
    """Statements binding `new_module` to a fresh builder of identity `id_expr` with its own context."""
    return [
        builder.let(
            "new_module",
            construct(
                builder,
                "java_module",
                entry("id", id_expr),
                entry("fresh_count", builder.int_of(0)),
                entry("xx", builder.option_none(builder.types_expr_context())),
                entry("locals", builder.int_of(0)),
                entry("funcs", builder.list_new(lowered_object_type(builder, "java_unit"))),
                entry("type_units", builder.list_new(lowered_object_type(builder, "java_unit"))),
                entry("uses", builder.list_new(lowered_object_type(builder, "java_dependency_use"))),
                entry("labels", builder.list_new(builder.lower(builder.use("java_label_record_type")))),
                entry("exits", builder.list_new(builder.lower(builder.use("java_slot_record_type")))),
                entry("exception_slots", builder.list_new(builder.lower(builder.use("java_slot_record_type")))),
                entry(
                    "landing_classes", builder.list_new(builder.lower(builder.use("java_landing_class_record_type")))
                ),
                entry(
                    "landing_parents", builder.list_new(builder.lower(builder.use("java_landing_parent_record_type")))
                ),
                entry("dests", builder.list_new(builder.types_jump_key())),
                entry("exception_class", builder.option_none(string_type(builder))),
            ),
        ),
        builder.let("java_target_value", construct(builder, "java_target", entry("module", builder.use("new_module")))),
        builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
        builder.let(
            "scope",
            builder.call(
                builder.eval_builtin("scope"),
                builder.record(
                    entry("vx", builder.use("vx")),
                    entry(
                        "entries",
                        builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
                    ),
                ),
            ),
        ),
        builder.let(
            "expression_context",
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    entry("scope", builder.use("scope")),
                    entry(
                        "target",
                        builder.module_builder.as_(
                            builder.use("java_target_value"), builder.module_builder.eval_target()
                        ),
                    ),
                    entry("vx", builder.use("vx")),
                    entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        ),
        builder.call_method(builder.use("new_module"), "set_xx", builder.use("expression_context")),
    ]


DEPENDENCY = target_builder.DependencyCompile(
    "java_unit",
    "$",
    lambda builder, field_of: module_new_statements(builder, field_of("id")),
    lambda builder, field: (),
)


# --- host functions ---


def host_functions(builder, library, shorthands, statements):
    """`host_instructions`, `host_code`, `host_append`, `host_is_java`, `host_width`, `host_load`, `host_store`,
    `host_store_to`, the array element opcodes, `host_class_of_descriptor`, `host_constant_string`,
    `host_function_descriptor`, `host_pool_bound`, `host_class_bytes`."""
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_instructions",
        code_type(builder),
        builder.list_type(builder.use("java_instruction_type")),
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_code",
        builder.list_type(builder.use("java_instruction_type")),
        code_type(builder),
    )
    statements.append(
        builder.let("host_append_definition", builder.define_function(builder.use("definer"), TARGET + ".host_append"))
    )
    statements.append(builder.let("host_append", builder.field(builder.use("host_append_definition"), "func")))
    builder.function_signatures["host_append"] = [
        builder.record(
            entry("out", builder.list_type(builder.use("java_instruction_type"))), entry("code", code_type(builder))
        ),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_is_java",
        builder.record(entry("xx", xx_type(builder)), entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    target_builder.function_definition(builder, statements, TARGET, "host_width", shorthands.int, shorthands.int)
    for name in ["host_load_opcode", "host_store_opcode", "host_return_opcode"]:
        target_builder.function_definition(
            builder,
            statements,
            TARGET,
            name,
            builder.record(entry("xx", xx_type(builder)), entry("type", eval_type(builder))),
            shorthands.int,
        )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_load",
        builder.record(entry("xx", xx_type(builder)), entry("value", object_type(builder, "java_value"))),
        builder.list_type(builder.use("java_instruction_type")),
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_store",
        builder.record(entry("index", shorthands.int), entry("sort", shorthands.int)),
        builder.use("java_instruction_type"),
    )
    for name in ["host_array_load_opcode", "host_array_store_opcode"]:
        target_builder.function_definition(builder, statements, TARGET, name, shorthands.string_type, shorthands.int)
    target_builder.function_definition(
        builder, statements, TARGET, "host_array_new", shorthands.string_type, builder.use("java_instruction_type")
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_class_of_descriptor", shorthands.string_type, shorthands.string_type
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_field_name", builder.module_builder.types_constkey(), shorthands.string_type
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_local_index", builder.use("java_operand_type"), shorthands.int
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_store_to",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("place", object_type(builder, "java_value")),
            entry("value", object_type(builder, "java_value")),
        ),
        builder.list_type(builder.use("java_instruction_type")),
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_constant_string",
        builder.record(entry("xx", xx_type(builder)), entry("cv", code_value_type(builder))),
        shorthands.string_type,
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_pool_bound", library.record_type("java_method"), shorthands.int
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_class_bytes",
        builder.record(
            entry("spec", library.record_type("java_class")),
            entry("holders", builder.map_type(shorthands.string_type, shorthands.string_type)),
            entry("supers", builder.map_type(shorthands.string_type, shorthands.string_type)),
            entry("loc", loc_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), shorthands.bytes),
    )
    # the JVM descriptor of a function type
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_function_descriptor",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("parameters", builder.list_type(eval_type(builder))),
            entry("return_type", eval_type(builder)),
        ),
        shorthands.string_type,
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_function_descriptor",
        body(
            builder,
            builder.let("__descriptors", builder.list_new(shorthands.string_type)),
            builder.foreach(
                argument(builder, "parameters"),
                "__parameter",
                target_builder.push(
                    builder,
                    builder.use("__descriptors"),
                    aspect_call(
                        builder, argument(builder, "xx"), builder.use("__parameter"), "aspect_java_type", "descriptor"
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("("),
                    builder.join(builder.use("__descriptors"), ""),
                    builder.string(")"),
                    aspect_call(
                        builder,
                        argument(builder, "xx"),
                        argument(builder, "return_type"),
                        "aspect_java_type",
                        "descriptor",
                    ),
                )
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_instructions",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "code",
                    None,
                    entry("none", instructions_new(builder)),
                    entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("code"), "cast", lowered_object_type(builder, "java_code")),
                            "code_object",
                            builder.call_method(builder.use("code_object"), "instructions", builder.tuple()),
                            builder.module_builder.panic(builder.string("java: code belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    target_builder.construct_with(
                        builder, "java_code", builder.record(entry("instructions", builder.use("arg")))
                    ),
                    code_type(builder),
                )
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_append",
        body(
            builder,
            builder.foreach(
                host_call(builder, "host_instructions", argument(builder, "code")),
                "instruction",
                target_builder.push(builder, argument(builder, "out"), builder.use("instruction")),
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_is_java",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, argument(builder, "cv")),
                        "aspect_java_type",
                    ),
                    builder.boolean(False),
                )
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_width",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    builder.if_else(
                        builder.equal(builder.use("arg"), shorthands.int_of(SORT_LONG)),
                        library.true(),
                        builder.equal(builder.use("arg"), shorthands.int_of(SORT_DOUBLE)),
                    ),
                    shorthands.int_of(2),
                    shorthands.int_of(1),
                )
            ),
        ),
    )

    def op_by_sort(sort_expression, table):
        out = library.panic(builder.string("java: a void value is loaded"))
        for sort, opcode in reversed(sorted(table.items())):
            out = builder.if_else(
                builder.equal(sort_expression, shorthands.int_of(sort)), shorthands.int_of(opcode), out
            )
        return out

    def by_desc(descriptor_expression, pick, fallback):
        out = fallback
        for descriptor, opcodes in reversed(list(ARRAY_OPCODES.items())):
            out = builder.if_else(builder.equal(descriptor_expression, builder.string(descriptor)), pick(opcodes), out)
        return out

    target_builder.function_implementation(
        builder,
        statements,
        "host_array_load_opcode",
        body(
            builder,
            builder.return_(
                by_desc(
                    builder.use("arg"),
                    lambda opcodes: shorthands.int_of(OP[opcodes[0]]),
                    shorthands.int_of(OP["aaload"]),
                )
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_array_store_opcode",
        body(
            builder,
            builder.return_(
                by_desc(
                    builder.use("arg"),
                    lambda opcodes: shorthands.int_of(OP[opcodes[1]]),
                    shorthands.int_of(OP["aastore"]),
                )
            ),
        ),
    )
    # a new array of the element descriptor `arg` (its length on the stack): a primitive's `newarray`, else
    # `anewarray` of the element's class
    target_builder.function_implementation(
        builder,
        statements,
        "host_array_new",
        body(
            builder,
            builder.return_(
                by_desc(
                    builder.use("arg"),
                    lambda opcodes: shorthands.symbolic_instruction("newarray", atype=shorthands.int_of(opcodes[2])),
                    shorthands.type_instruction(
                        "anewarray", host_call(builder, "host_class_of_descriptor", builder.use("arg"))
                    ),
                )
            ),
        ),
    )

    operand = builder.use("__operand")

    def ret_out(*body_statements):
        return builder.sequence(*body_statements, builder.return_(builder.use("__out")))

    def out_push(instruction):
        return target_builder.push(builder, builder.use("__out"), instruction)

    target_builder.function_implementation(
        builder,
        statements,
        "host_load",
        body(
            builder,
            builder.let("__out", instructions_new(builder)),
            builder.let("__value_type", builder.call_method(argument(builder, "value"), "type", builder.tuple())),
            builder.return_(
                shorthands.match(
                    builder.call_method(argument(builder, "value"), "src", builder.tuple()),
                    "__operand",
                    [
                        (
                            "local",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "local",
                                        opcode=host_call_record(
                                            builder,
                                            "host_load_opcode",
                                            entry("xx", argument(builder, "xx")),
                                            entry("type", builder.use("__value_type")),
                                        ),
                                        index=builder.field(operand, "index"),
                                    )
                                )
                            ),
                        ),
                        (
                            "constant_int",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction("push_int", value=builder.field(operand, "value"))
                                )
                            ),
                        ),
                        (
                            "constant_long",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction("push_long", value=builder.field(operand, "value"))
                                )
                            ),
                        ),
                        (
                            "constant_float",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction("push_float", bits=builder.field(operand, "bits"))
                                )
                            ),
                        ),
                        (
                            "constant_double",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction("push_double", bits=builder.field(operand, "bits"))
                                )
                            ),
                        ),
                        (
                            "constant_string",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "push_string", value=builder.field(operand, "value")
                                    )
                                )
                            ),
                        ),
                        ("constant_null", ret_out(out_push(shorthands.opcode("aconst_null")))),
                        (
                            "static_field",
                            ret_out(
                                out_push(
                                    shorthands.field(
                                        "getstatic",
                                        builder.field(operand, "owner"),
                                        builder.field(operand, "name"),
                                        builder.field(operand, "descriptor"),
                                    )
                                )
                            ),
                        ),
                        (
                            "field",
                            ret_out(
                                out_push(shorthands.local("aload", builder.field(operand, "object_local"))),
                                out_push(
                                    shorthands.field(
                                        "getfield",
                                        builder.field(operand, "owner"),
                                        builder.field(operand, "name"),
                                        builder.field(operand, "descriptor"),
                                    )
                                ),
                            ),
                        ),
                        (
                            "element",
                            ret_out(
                                out_push(shorthands.local("aload", builder.field(operand, "array_local"))),
                                out_push(shorthands.local("iload", builder.field(operand, "index"))),
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "no_operand",
                                        opcode=host_call(
                                            builder, "host_array_load_opcode", builder.field(operand, "descriptor")
                                        ),
                                    )
                                ),
                            ),
                        ),
                        # a function value loads as a method handle constant
                        (
                            "symbol",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "push_function",
                                        symbol=builder.field(operand, "name"),
                                        descriptor=method_descriptor_of(
                                            builder, argument(builder, "xx"), builder.use("__value_type")
                                        ),
                                    )
                                )
                            ),
                        ),
                        (
                            "static_method",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "push_handle",
                                        kind=shorthands.int_of(HANDLE_KINDS["invoke_static"]),
                                        owner=builder.field(operand, "owner"),
                                        name=builder.field(operand, "name"),
                                        descriptor=method_descriptor_of(
                                            builder, argument(builder, "xx"), builder.use("__value_type")
                                        ),
                                        interface=builder.field(operand, "interface"),
                                    )
                                )
                            ),
                        ),
                    ],
                    None,
                )
            ),
        ),
    )
    # the load/store/return opcodes of a type, by its sort (read off the type's `aspect_java_type` in the caller's
    # context)
    for name, table in [
        ("host_load_opcode", LOAD_OPCODES),
        ("host_store_opcode", STORE_OPCODES),
        ("host_return_opcode", RETURN_OPCODES),
    ]:
        target_builder.function_implementation(
            builder,
            statements,
            name,
            body(
                builder,
                builder.let("__sort", sort_of(builder, argument(builder, "xx"), argument(builder, "type"))),
                builder.return_(op_by_sort(builder.use("__sort"), table)),
            ),
        )
    target_builder.function_implementation(
        builder,
        statements,
        "host_store",
        body(
            builder,
            builder.return_(
                shorthands.symbolic_instruction(
                    "local",
                    opcode=op_by_sort(argument(builder, "sort"), STORE_OPCODES),
                    index=argument(builder, "index"),
                )
            ),
        ),
    )
    # the class an `L...;` descriptor names (an array descriptor is its own class name)
    target_builder.function_implementation(
        builder,
        statements,
        "host_class_of_descriptor",
        body(
            builder,
            builder.let(
                "__encoded",
                builder.call(
                    builder.lower(builder.field(builder.use("class_file"), "mutf8_encode")), builder.use("arg")
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("__encoded"), "get", shorthands.int_of(0)),
                            "wrap",
                            shorthands.int,
                        ),
                        shorthands.int_of(76),
                    )
                ),
                return_method(builder, builder.use("arg")),
            ),
            builder.let("__substring", builder.list_new(shorthands.ubyte)),
            builder.let("__byte_index", shorthands.int_of(1)),
            library.while_(
                "__encode_loop",
                shorthands.less(
                    builder.use("__byte_index"),
                    shorthands.subtract(shorthands.length(builder.use("__encoded")), shorthands.int_of(1)),
                ),
                target_builder.push(
                    builder,
                    builder.use("__substring"),
                    builder.call_method(builder.use("__encoded"), "get", builder.use("__byte_index")),
                ),
                builder.increment(builder.use("__byte_index")),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("class_file"), "mutf8_decode")), builder.use("__substring")
                )
            ),
        ),
    )
    # the field name of a member key: a str key's text when it has none of `. ; [ /` and is not empty, else `k_` and
    # the identifier of the key's canonical text (a str key's canonical text is quoted, `\` and `"` escaped)
    character_byte = builder.use("__character_byte")
    character_number = builder.module_builder.as_(character_byte, int_type(builder))
    forbidden = FIELD_NAME_FORBIDDEN[0:1]
    forbidden_character = builder.equal(character_number, target_builder.number(builder, forbidden[0]))
    for character in FIELD_NAME_FORBIDDEN[1:]:
        forbidden_character = target_builder.or_bool(
            builder, forbidden_character, builder.equal(character_number, target_builder.number(builder, character))
        )
    target_builder.function_implementation(
        builder,
        statements,
        "host_field_name",
        body(
            builder,
            builder.let("__canonical", builder.call(builder.eval_builtin("constkey_canonical"), builder.use("arg"))),
            builder.let(
                "__canonical_string", builder.call(builder.module_builder.eval_str_utf8(), builder.use("__canonical"))
            ),
            builder.let(
                "__is_quoted",
                builder.record(
                    entry(
                        "value",
                        shorthands.greater(shorthands.length(builder.use("__canonical_string")), shorthands.int_of(2)),
                    )
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__is_quoted"), "value"),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.module_builder.as_(
                                builder.call_method(builder.use("__canonical_string"), "get", shorthands.int_of(0)),
                                int_type(builder),
                            ),
                            target_builder.number(builder, ord('"')),
                        )
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__is_quoted"), "value"), target_builder.bool_false(builder)
                    ),
                ),
            ),
            builder.let("__text", builder.list_new(builder.module_builder.types_byte())),
            builder.if_only(
                builder.field(builder.use("__is_quoted"), "value"),
                builder.sequence(
                    builder.let("__byte_index", shorthands.int_of(1)),
                    library.while_(
                        "__canonical_loop",
                        shorthands.less(
                            builder.use("__byte_index"),
                            shorthands.subtract(
                                shorthands.length(builder.use("__canonical_string")), shorthands.int_of(1)
                            ),
                        ),
                        builder.let(
                            "__character_byte",
                            builder.call_method(builder.use("__canonical_string"), "get", builder.use("__byte_index")),
                        ),
                        builder.if_only(
                            builder.equal(character_number, target_builder.number(builder, ord("\\"))),
                            builder.sequence(
                                builder.increment(builder.use("__byte_index")),
                                builder.module_builder.set(
                                    builder.use("__character_byte"),
                                    builder.call_method(
                                        builder.use("__canonical_string"), "get", builder.use("__byte_index")
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            forbidden_character,
                            builder.module_builder.set(
                                builder.field(builder.use("__is_quoted"), "value"), target_builder.bool_false(builder)
                            ),
                        ),
                        target_builder.push(builder, builder.use("__text"), character_byte),
                        builder.increment(builder.use("__byte_index")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__is_quoted"), "value")),
                return_method(
                    builder,
                    builder.concatenate(
                        builder.string("k_"), target_builder.identifier_of(builder, builder.use("__canonical"))
                    ),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__text")),
                    "__operand",
                    None,
                    entry("some", builder.use("__operand")),
                    entry("none", library.panic(builder.string("java: a key's text is not valid UTF-8"))),
                )
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_local_index",
        body(
            builder,
            builder.return_(
                shorthands.match(
                    builder.use("arg"),
                    "__operand",
                    [("local", builder.field(builder.use("__operand"), "index"))],
                    library.panic(builder.string("java: a temp is not a local")),
                )
            ),
        ),
    )
    # a store to a place: the value's loads then the store by the place's kind
    loads = builder.foreach(
        builder.use("__loads"), "__load", target_builder.push(builder, builder.use("__out"), builder.use("__load"))
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_store_to",
        body(
            builder,
            builder.let("__out", instructions_new(builder)),
            builder.let("__type", builder.call_method(argument(builder, "place"), "type", builder.tuple())),
            builder.let("__sort", sort_of(builder, argument(builder, "xx"), builder.use("__type"))),
            builder.let(
                "__loads",
                host_call_record(
                    builder,
                    "host_load",
                    entry("xx", argument(builder, "xx")),
                    entry("value", argument(builder, "value")),
                ),
            ),
            shorthands.match(
                builder.call_method(argument(builder, "place"), "src", builder.tuple()),
                "__operand",
                [
                    (
                        "local",
                        builder.sequence(
                            loads,
                            out_push(
                                host_call_record(
                                    builder,
                                    "host_store",
                                    entry("index", builder.field(operand, "index")),
                                    entry("sort", builder.use("__sort")),
                                )
                            ),
                        ),
                    ),
                    (
                        "static_field",
                        builder.sequence(
                            loads,
                            out_push(
                                shorthands.field(
                                    "putstatic",
                                    builder.field(operand, "owner"),
                                    builder.field(operand, "name"),
                                    builder.field(operand, "descriptor"),
                                )
                            ),
                        ),
                    ),
                    (
                        "field",
                        builder.sequence(
                            out_push(shorthands.local("aload", builder.field(operand, "object_local"))),
                            loads,
                            out_push(
                                shorthands.field(
                                    "putfield",
                                    builder.field(operand, "owner"),
                                    builder.field(operand, "name"),
                                    builder.field(operand, "descriptor"),
                                )
                            ),
                        ),
                    ),
                    (
                        "element",
                        builder.sequence(
                            out_push(shorthands.local("aload", builder.field(operand, "array_local"))),
                            out_push(shorthands.local("iload", builder.field(operand, "index"))),
                            loads,
                            out_push(
                                shorthands.symbolic_instruction(
                                    "no_operand",
                                    opcode=host_call(
                                        builder, "host_array_store_opcode", builder.field(operand, "descriptor")
                                    ),
                                )
                            ),
                        ),
                    ),
                ],
                library.panic(builder.string("java: this value is not a place")),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_constant_string",
        body(
            builder,
            builder.let(
                "string_aspect",
                target_builder.aspect_lookup(
                    builder,
                    argument(builder, "xx"),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("string_aspect"), "is_some")),
                builder.module_builder.panic(builder.string("java: expected a constant string")),
            ),
            builder.return_(
                target_builder.interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("string_aspect"), "value"),
                    code_value_value(builder, argument(builder, "cv")),
                )
            ),
        ),
    )
    _pool_bound(builder, library, shorthands, statements)
    _class_bytes(builder, library, shorthands, statements)


def _pool_bound(builder, library, shorthands, statements):
    """`host_pool_bound(java_method)`: an upper bound of the constant pool slots the method's instructions intern: 6 per
    instruction naming a member, class, string, function or handle, 2 per long or double constant, 1 per int constant
    outside the `sipush` range, 2 for the method's name and descriptor."""
    pool_kinds = ["field", "invoke", "call_function", "push_function", "push_handle", "type_operation", "push_string"]
    instruction_index = builder.use("__instruction_index")
    target_builder.function_implementation(
        builder,
        statements,
        "host_pool_bound",
        body(
            builder,
            builder.let("__pool_count", builder.record(entry("value", shorthands.int_of(2)))),
            builder.foreach(
                builder.field(builder.use("arg"), "instructions"),
                "__instruction",
                shorthands.match(
                    builder.use("__instruction"),
                    "__instruction_index",
                    [
                        (
                            kind,
                            builder.module_builder.set(
                                builder.field(builder.use("__pool_count"), "value"),
                                shorthands.add(
                                    builder.field(builder.use("__pool_count"), "value"), shorthands.int_of(6)
                                ),
                            ),
                        )
                        for kind in pool_kinds
                    ]
                    + [
                        (
                            "invokedynamic",
                            builder.module_builder.set(
                                builder.field(builder.use("__pool_count"), "value"),
                                shorthands.add(
                                    builder.field(builder.use("__pool_count"), "value"),
                                    shorthands.add(
                                        shorthands.int_of(6),
                                        shorthands.multiply(
                                            shorthands.int_of(6),
                                            shorthands.length(builder.field(instruction_index, "arguments")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "push_long",
                            builder.module_builder.set(
                                builder.field(builder.use("__pool_count"), "value"),
                                shorthands.add(
                                    builder.field(builder.use("__pool_count"), "value"), shorthands.int_of(2)
                                ),
                            ),
                        ),
                        (
                            "push_double",
                            builder.module_builder.set(
                                builder.field(builder.use("__pool_count"), "value"),
                                shorthands.add(
                                    builder.field(builder.use("__pool_count"), "value"), shorthands.int_of(2)
                                ),
                            ),
                        ),
                        (
                            "push_int",
                            builder.if_only(
                                builder.if_else(
                                    shorthands.less(
                                        builder.field(instruction_index, "value"), shorthands.int_of(-32768)
                                    ),
                                    library.true(),
                                    shorthands.greater(
                                        builder.field(instruction_index, "value"), shorthands.int_of(32767)
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__pool_count"), "value"),
                                    shorthands.add(
                                        builder.field(builder.use("__pool_count"), "value"), shorthands.int_of(1)
                                    ),
                                ),
                            ),
                        ),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.return_(builder.field(builder.use("__pool_count"), "value")),
        ),
    )


def _class_bytes(builder, library, shorthands, statements):
    """`host_class_bytes({spec, holders, supers, loc})`: the class assembled by jvm_assembler with the hierarchy
    `supers`: each method's instructions replayed into a method builder, labels mapped as they are met, function symbols
    relocated into their holder classes (`holders`: symbol to class); a class file limit exceeded is a compile error
    at `loc`."""

    def assembler_field(*fields):
        return builder.lower(builder.field(builder.use("assembler"), *fields))

    method_instructions = builder.use("__method_instructions")
    instruction = builder.use("__instruction")
    bytes_type = shorthands.bytes

    def instruction_field(*fields):
        return builder.field(builder.use("__instruction_payload"), *fields)

    def lbl(label):
        """The asm label of the symbolic label `label` (allocated when first met)."""
        return library.block(
            "__label_block",
            library.while_(
                "__label_grow",
                shorthands.less_equal(shorthands.length(builder.use("__labels")), label),
                target_builder.push(builder, builder.use("__labels"), shorthands.int_of(-1)),
            ),
            builder.if_only(
                shorthands.less(shorthands.get(builder.use("__labels"), label), shorthands.int_of(0)),
                shorthands.set_at(
                    builder.use("__labels"), label, builder.call_method(method_instructions, "label", builder.tuple())
                ),
            ),
            shorthands.get(builder.use("__labels"), label),
        )

    def handle(kind, owner, name, descriptor, is_interface):
        return builder.call(
            assembler_field("constant_handle"),
            builder.module_builder.as_(
                builder.record(
                    entry("kind", kind),
                    entry("owner", owner),
                    entry("name", name),
                    entry("descriptor", descriptor),
                    entry("interface", is_interface),
                ),
                assembler_field("handle_arguments_type"),
            ),
        )

    def const_of(constant):
        """The asm constant of the `java_pool_constant` `constant`."""
        constant_case = builder.use("__constant_case")
        return shorthands.match(
            constant,
            "__constant_case",
            [
                ("class", builder.call(assembler_field("constant_class"), builder.field(constant_case, "name"))),
                ("string", builder.call(assembler_field("constant_string"), builder.field(constant_case, "value"))),
                (
                    "handle",
                    handle(
                        builder.field(constant_case, "kind"),
                        builder.field(constant_case, "owner"),
                        builder.field(constant_case, "name"),
                        builder.field(constant_case, "descriptor"),
                        builder.field(constant_case, "interface"),
                    ),
                ),
            ],
            None,
        )

    holder = builder.call_method(builder.field(builder.use("arg"), "holders"), "get", instruction_field("symbol"))
    target_builder.function_implementation(
        builder,
        statements,
        "host_class_bytes",
        body(
            builder,
            builder.let("__spec", builder.field(builder.use("arg"), "spec")),
            builder.let(
                "__class",
                builder.call(
                    assembler_field("class_new"),
                    builder.record(
                        entry("name", builder.field(builder.use("__spec"), "name")),
                        entry("super_name", builder.field(builder.use("__spec"), "super_name")),
                        entry("interfaces", builder.field(builder.use("__spec"), "interfaces")),
                        entry("flags", builder.field(builder.use("__spec"), "flags")),
                        entry("major", shorthands.int_of(MAJOR)),
                        entry("supers", builder.field(builder.use("arg"), "supers")),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "permitted"),
                "__permitted",
                builder.call_method(builder.use("__class"), "permitted", builder.use("__permitted")),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "fields"),
                "__field",
                builder.call_method(
                    builder.use("__class"),
                    "field",
                    builder.record(
                        entry("name", builder.field(builder.use("__field"), "name")),
                        entry("descriptor", builder.field(builder.use("__field"), "descriptor")),
                        entry("flags", builder.field(builder.use("__field"), "flags")),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "methods"),
                "__method",
                builder.sequence(
                    builder.let(
                        "__method_instructions",
                        builder.call_method(
                            builder.use("__class"),
                            "method",
                            builder.record(
                                entry("name", builder.field(builder.use("__method"), "name")),
                                entry("descriptor", builder.field(builder.use("__method"), "descriptor")),
                                entry("flags", builder.field(builder.use("__method"), "flags")),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("__method"), "throws"),
                        "__thrown",
                        builder.call_method(method_instructions, "throws", builder.use("__thrown")),
                    ),
                    builder.let("__labels", builder.list_new(shorthands.int)),
                    builder.foreach(
                        builder.field(builder.use("__method"), "instructions"),
                        "__instruction",
                        shorthands.match(
                            instruction,
                            "__instruction_payload",
                            [
                                (
                                    "no_operand",
                                    builder.call_method(method_instructions, "no_operand", instruction_field("opcode")),
                                ),
                                (
                                    "local",
                                    builder.call_method(
                                        method_instructions,
                                        "local",
                                        builder.tuple(instruction_field("opcode"), instruction_field("index")),
                                    ),
                                ),
                                (
                                    "iinc",
                                    builder.call_method(
                                        method_instructions,
                                        "iinc",
                                        builder.tuple(instruction_field("index"), instruction_field("delta")),
                                    ),
                                ),
                                (
                                    "push_int",
                                    builder.call_method(method_instructions, "push_int", instruction_field("value")),
                                ),
                                (
                                    "push_long",
                                    builder.call_method(method_instructions, "push_long", instruction_field("value")),
                                ),
                                (
                                    "push_float",
                                    builder.call_method(method_instructions, "push_float", instruction_field("bits")),
                                ),
                                (
                                    "push_double",
                                    builder.call_method(method_instructions, "push_double", instruction_field("bits")),
                                ),
                                (
                                    "push_string",
                                    builder.call_method(method_instructions, "push_string", instruction_field("value")),
                                ),
                                (
                                    "field",
                                    builder.call_method(
                                        method_instructions,
                                        "field",
                                        builder.tuple(
                                            instruction_field("opcode"),
                                            instruction_field("owner"),
                                            instruction_field("name"),
                                            instruction_field("descriptor"),
                                        ),
                                    ),
                                ),
                                (
                                    "invoke",
                                    builder.call_method(
                                        method_instructions,
                                        "invoke",
                                        builder.tuple(
                                            instruction_field("opcode"),
                                            instruction_field("owner"),
                                            instruction_field("name"),
                                            instruction_field("descriptor"),
                                            instruction_field("interface"),
                                        ),
                                    ),
                                ),
                                (
                                    "call_function",
                                    builder.call_method(
                                        method_instructions,
                                        "invoke",
                                        builder.tuple(
                                            shorthands.int_of(OP["invokestatic"]),
                                            holder,
                                            instruction_field("symbol"),
                                            instruction_field("descriptor"),
                                            library.false(),
                                        ),
                                    ),
                                ),
                                (
                                    "push_function",
                                    builder.call_method(
                                        method_instructions,
                                        "ldc",
                                        handle(
                                            shorthands.int_of(HANDLE_KINDS["invoke_static"]),
                                            holder,
                                            instruction_field("symbol"),
                                            instruction_field("descriptor"),
                                            library.false(),
                                        ),
                                    ),
                                ),
                                (
                                    "push_handle",
                                    builder.call_method(
                                        method_instructions,
                                        "ldc",
                                        handle(
                                            instruction_field("kind"),
                                            instruction_field("owner"),
                                            instruction_field("name"),
                                            instruction_field("descriptor"),
                                            instruction_field("interface"),
                                        ),
                                    ),
                                ),
                                (
                                    "invokedynamic",
                                    builder.sequence(
                                        builder.let(
                                            "__instruction_arguments",
                                            builder.list_new(assembler_field("constant_type")),
                                        ),
                                        builder.foreach(
                                            instruction_field("arguments"),
                                            "__instruction_constant",
                                            target_builder.push(
                                                builder,
                                                builder.use("__instruction_arguments"),
                                                const_of(builder.use("__instruction_constant")),
                                            ),
                                        ),
                                        builder.call_method(
                                            method_instructions,
                                            "invokedynamic",
                                            builder.module_builder.as_(
                                                builder.record(
                                                    entry("name", instruction_field("name")),
                                                    entry("descriptor", instruction_field("descriptor")),
                                                    entry("handle", const_of(instruction_field("handle"))),
                                                    entry("arguments", builder.use("__instruction_arguments")),
                                                ),
                                                assembler_field("invokedynamic_arguments_type"),
                                            ),
                                        ),
                                    ),
                                ),
                                (
                                    "type_operation",
                                    builder.call_method(
                                        method_instructions,
                                        "type_operation",
                                        builder.tuple(instruction_field("opcode"), instruction_field("name")),
                                    ),
                                ),
                                (
                                    "newarray",
                                    builder.call_method(method_instructions, "newarray", instruction_field("atype")),
                                ),
                                (
                                    "jump",
                                    builder.call_method(
                                        method_instructions,
                                        "jump",
                                        builder.tuple(instruction_field("opcode"), lbl(instruction_field("label"))),
                                    ),
                                ),
                                (
                                    "mark",
                                    builder.call_method(method_instructions, "mark", lbl(instruction_field("label"))),
                                ),
                                (
                                    "guard",
                                    library.panic(
                                        builder.string("java: a guard was not resolved at the end of its function")
                                    ),
                                ),
                                (
                                    "try_catch",
                                    builder.call_method(
                                        method_instructions,
                                        "try_catch",
                                        builder.record(
                                            entry("start", lbl(instruction_field("start"))),
                                            entry("end", lbl(instruction_field("end"))),
                                            entry("handler", lbl(instruction_field("handler"))),
                                            entry("catch", instruction_field("catch")),
                                        ),
                                    ),
                                ),
                                (
                                    "line",
                                    builder.call_method(method_instructions, "line", instruction_field("line_number")),
                                ),
                            ],
                            None,
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.module_builder.try_catch_finally(
                    builder.eresult_ok(
                        bytes_type, builder.call_method(builder.use("__class"), "bytes", builder.tuple())
                    ),
                    (
                        "__error",
                        assembler_field("error_type"),
                        builder.eresult_error(
                            bytes_type,
                            builder.field(builder.use("arg"), "loc"),
                            builder.concatenate(
                                builder.string("java: "), builder.field(builder.use("__error"), "message")
                            ),
                        ),
                    ),
                    None,
                )
            ),
        ),
    )


def default_constructor(builder, shorthands, super_name):
    """The instructions of a class's `<init>()V` calling its superclass's."""
    return builder.list_new(
        builder.lower(builder.use("java_instruction_type")),
        shorthands.local("aload", shorthands.int_of(0)),
        shorthands.invoke("invokespecial", super_name, builder.string("<init>"), builder.string("()V")),
        shorthands.opcode("return"),
    )


def constructor_instructions(builder, shorthands, xx_, symbol, super_name, names, types):
    """The instructions of a class's canonical constructor `<init>(tys...)V` (the module function
    `java_constructor_instructions`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_constructor_instructions",
            [
                ("xx", functools.partial(target_builder.xx_type, builder)),
                ("symbol", functools.partial(target_builder.string_type, builder)),
                ("super_name", functools.partial(target_builder.string_type, builder)),
                ("names", lambda: builder.list_type(target_builder.string_type(builder))),
                ("types", lambda: builder.list_type(eval_type(builder))),
            ],
            lambda: builder.list_type(builder.use("java_instruction_type")),
            functools.partial(_constructor_instructions_body, builder, shorthands),
        ),
        entry("xx", xx_),
        entry("symbol", symbol),
        entry("super_name", super_name),
        entry("names", names),
        entry("types", types),
    )


def _constructor_instructions_body(builder, shorthands):
    """The superclass's `<init>()V`, then each parameter (the locals from 1, by width) stored into the field of its
    name."""
    return body(
        builder,
        builder.return_(
            builder.module_builder.labeled(
                "__constructor_instructions",
                builder.sequence(
                    builder.let(
                        "__instructions",
                        builder.list_new(
                            builder.lower(builder.use("java_instruction_type")),
                            shorthands.local("aload", shorthands.int_of(0)),
                            shorthands.invoke(
                                "invokespecial",
                                argument(builder, "super_name"),
                                builder.string("<init>"),
                                builder.string("()V"),
                            ),
                        ),
                    ),
                    builder.let("__slot", builder.record(entry("value", shorthands.int_of(1)))),
                    target_builder.zip_lists(
                        builder,
                        argument(builder, "names"),
                        argument(builder, "types"),
                        "__class_name",
                        "__constructor_type",
                        eval_type(builder),
                        builder.sequence(
                            target_builder.push(
                                builder, builder.use("__instructions"), shorthands.local("aload", shorthands.int_of(0))
                            ),
                            target_builder.push(
                                builder,
                                builder.use("__instructions"),
                                shorthands.symbolic_instruction(
                                    "local",
                                    opcode=host_call_record(
                                        builder,
                                        "host_load_opcode",
                                        entry("xx", xx(builder)),
                                        entry("type", builder.use("__constructor_type")),
                                    ),
                                    index=builder.field(builder.use("__slot"), "value"),
                                ),
                            ),
                            target_builder.push(
                                builder,
                                builder.use("__instructions"),
                                shorthands.field(
                                    "putfield",
                                    argument(builder, "symbol"),
                                    builder.use("__class_name"),
                                    descriptor_of(builder, xx(builder), builder.use("__constructor_type")),
                                ),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("__slot"), "value"),
                                shorthands.add(
                                    builder.field(builder.use("__slot"), "value"),
                                    width_of(builder, xx(builder), builder.use("__constructor_type")),
                                ),
                            ),
                        ),
                    ),
                    push_opcode(builder, shorthands, builder.use("__instructions"), "return"),
                    builder.module_builder.return_to("__constructor_instructions", builder.use("__instructions")),
                ),
            )
        ),
    )


def constructor_descriptor(builder, descriptors):
    """`(descriptors...)V`."""
    return builder.module_builder.labeled(
        "__constructor_descriptor",
        builder.sequence(
            builder.let(
                "__descriptor_text",
                builder.record(entry("value", builder.module_builder.as_(builder.string("("), string_type(builder)))),
            ),
            builder.foreach(
                descriptors,
                "__descriptor",
                builder.module_builder.set(
                    builder.field(builder.use("__descriptor_text"), "value"),
                    builder.concatenate(
                        builder.field(builder.use("__descriptor_text"), "value"), builder.use("__descriptor")
                    ),
                ),
            ),
            builder.module_builder.return_to(
                "__constructor_descriptor",
                builder.concatenate(builder.field(builder.use("__descriptor_text"), "value"), builder.string(")V")),
            ),
        ),
    )


def pool_constant(shorthands, tag, **fields):
    """A `java_pool_constant` value (in a body): a pool constant of an `invokedynamic` site."""
    return shorthands.library.union_value(
        "java_pool_constant",
        tag,
        shorthands.library.make("pool_constant_" + tag, *[entry(key, value) for key, value in fields.items()]),
    )


def is_throwable(builder, xx_, type_):
    """Whether `typ` may be an exception type: a class type (`host_class`: the verifier checks it is a Throwable) or
    a declared exception (a record class extending `java/lang/Exception`)."""
    return target_builder.or_bool(
        builder,
        has_aspect(builder, xx_, type_, "aspect_object"),
        target_builder.and_bool(
            builder,
            has_aspect(builder, xx_, type_, "aspect_record"),
            builder.equal(aspect_call(builder, xx_, type_, "aspect_record", "super_name"), builder.string(EXCEPTION)),
        ),
    )


def unit_of(builder, shorthands, symbol, kind, specification, needs, loc_):
    """A `java_unit` named `symbol` (a class name, a function's symbol, or a jar's symbol) whose spec is `spec`: a
    `java_class` value for the kind `class`, a `java_method` value (the function's static method) for the kind
    `function`, a `type_jar` object as an `eval.value` for the kind `jar`; `needs` its java_needs, its assembly errors
    reported at `loc_`."""
    field = {"class": "class", "function": "method", "jar": "jar"}[kind]
    return construct(
        builder,
        "java_unit",
        entry("symbol", symbol),
        entry(
            "spec",
            shorthands.library.union_value(
                "java_unit_spec", kind, shorthands.library.make("unit_spec_" + kind, entry(field, specification))
            ),
        ),
        entry("needs", target_builder.object_value(builder, "java_needs", needs)),
        entry("loc", loc_),
    )


def use_unit_option(builder, module, unit_option):
    """The statement recording the unit `unit_opt` (an option: a host type declared by hand has none, one imported
    from a jar carries the jar's) on the builder `mod`."""
    return builder.match_of(
        unit_option,
        "__unit",
        None,
        entry(
            "some",
            builder.sequence(builder.let("__used", builder.call_method(module, "use_unit", builder.use("__unit")))),
        ),
        entry("none", builder.sequence()),
    )


def staged_constant(builder, staged, fail=None):
    """The value of `staged` evaluated as a constant in the body's context; its errors leave by `fail` (the error
    result by default)."""
    return target_builder.unwrap_or(
        builder,
        target_builder.const_eval_in(builder, xx(builder), loc(builder), builder.stage(staged)),
        fail or target_builder.fail_return(builder),
    )


def return_type_object(builder, type_object):
    """The statement returning the type object `type_obj` as the body's constant result."""
    return return_method(
        builder,
        target_builder.ok_code_value(
            builder,
            staged_constant(builder, builder.lower(builder.module_builder.as_(type_object, eval_type(builder)))),
        ),
    )


def return_wrapper(builder, callable_):
    """The statement returning the lowering wrapper of the callable type object `callable_` as the body's constant
    result."""
    return return_method(
        builder,
        target_builder.ok_code_value(
            builder, staged_constant(builder, builder.lower(target_builder.lower_wrapper(builder, callable_)))
        ),
    )


def function_type_of(builder, xx_, parameters, return_type, throws):
    """A function type value (in a body: its descriptor is computed from the types' in the context `xx_`)."""
    return builder.module_builder.as_(
        construct(
            builder,
            "type_function",
            entry("parameters", parameters),
            entry("return_type", return_type),
            entry("throws", throws),
            entry(
                "method_descriptor",
                host_call_record(
                    builder,
                    "host_function_descriptor",
                    entry("xx", xx_),
                    entry("parameters", parameters),
                    entry("return_type", return_type),
                ),
            ),
        ),
        eval_type(builder),
    )


def empty_needs(builder):
    """A fresh `java_needs` with nothing in it (the module function `java_needs_empty`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_needs_empty",
            [],
            lambda: target_builder.object_type(builder, "java_needs"),
            lambda: body(
                builder,
                builder.return_(
                    needs_of(builder, builder.list_new(lowered_object_type(builder, "java_dependency_use")))
                ),
            ),
        ),
    )


def needs_of(builder, uses):
    """A `java_needs` with no units and the dependency uses `uses` (an implementation class: its methods)."""
    return construct(
        builder,
        "java_needs",
        entry("id", target_builder.fresh_unique(builder)),
        entry("funcs", builder.list_new(lowered_object_type(builder, "java_unit"))),
        entry("type_units", builder.list_new(lowered_object_type(builder, "java_unit"))),
        entry("uses", uses),
    )


def _needs_gather(builder, library, shorthands, statements):
    """`gather{seen, ns, units}` on `java_needs`: these needs and, transitively, every needs reachable through the
    units' needs and the used cells' units, once each (`seen` by id); the units met in `units`, each once (by symbol):
    the builder's own function units, the type classes it uses (with their needs: an implementation's methods), and the
    units of the dependencies it uses. Fails with every dependency used but never implemented, or with the errors of a
    body that failed to compile (kept on its cell)."""

    def push_errors(errors):
        return builder.foreach(errors, "__error", builder.push(builder.use("__gather_errors"), builder.use("__error")))

    def gather_into(needs):
        return builder.match_eresult(
            builder.call_method(needs, "gather", builder.use("arg")),
            "__gathered",
            builder.sequence(),
            push_errors(builder.use("__gathered")),
        )

    def take_unit(unit):
        """The unit `u` into `units` unless one of its symbol is there."""
        return builder.sequence(
            builder.let("__duplicate", builder.record(entry("value", target_builder.bool_false(builder)))),
            builder.foreach(
                argument(builder, "units"),
                "__unit",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("__unit"), "symbol", builder.tuple()),
                        builder.call_method(unit, "symbol", builder.tuple()),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__duplicate"), "value"), builder.boolean(True)
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__duplicate"), "value")),
                target_builder.push(builder, argument(builder, "units"), unit),
            ),
        )

    method(
        builder,
        statements,
        "java_needs",
        "gather",
        builder.record(
            entry("seen", builder.list_type(target_builder.unique_type(builder))),
            entry("needs_met", builder.list_type(object_type(builder, "java_needs"))),
            entry("units", builder.list_type(object_type(builder, "java_unit"))),
        ),
        target_builder.empty_eresult_type(builder),
        body(
            builder,
            builder.let("hit", builder.record(entry("value", target_builder.bool_false(builder)))),
            builder.foreach(
                argument(builder, "seen"),
                "seen_id",
                builder.if_only(
                    builder.equal(builder.use("seen_id"), inner_field(builder, "id")),
                    builder.module_builder.set(builder.field(builder.use("hit"), "value"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("hit"), "value"),
                return_method(builder, builder.eresult_ok(builder.tuple(), builder.tuple())),
            ),
            target_builder.push(builder, argument(builder, "seen"), inner_field(builder, "id")),
            target_builder.push(builder, argument(builder, "needs_met"), outer(builder)),
            target_builder.gather_let(builder, "__gather_errors"),
            builder.foreach(
                inner_field(builder, "funcs"),
                "needed_function_unit",
                builder.sequence(
                    builder.let(
                        "unit_needs",
                        target_builder.value_object(
                            builder,
                            "java_needs",
                            builder.call_method(builder.use("needed_function_unit"), "needs", builder.tuple()),
                        ),
                    ),
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("unit_needs"), "id", builder.tuple()),
                            inner_field(builder, "id"),
                        ),
                        take_unit(builder.use("needed_function_unit")),
                    ),
                    gather_into(builder.use("unit_needs")),
                ),
            ),
            builder.foreach(
                inner_field(builder, "type_units"),
                "needed_type_unit",
                builder.sequence(
                    take_unit(builder.use("needed_type_unit")),
                    gather_into(
                        target_builder.value_object(
                            builder,
                            "java_needs",
                            builder.call_method(builder.use("needed_type_unit"), "needs", builder.tuple()),
                        )
                    ),
                ),
            ),
            builder.foreach(
                inner_field(builder, "uses"),
                "dependency_use",
                builder.sequence(
                    builder.let("cell", builder.call_method(builder.use("dependency_use"), "cell", builder.tuple())),
                    builder.match_of(
                        builder.call_method(builder.use("cell"), "unit", builder.tuple()),
                        "unit_value",
                        None,
                        entry(
                            "none",
                            builder.if_else(
                                builder.equal(
                                    builder.field(
                                        builder.call_method(builder.use("cell"), "errs", builder.tuple()), "len"
                                    ),
                                    builder.int_of(0),
                                ),
                                target_builder._error_out(
                                    builder,
                                    builder.call_method(builder.use("dependency_use"), "loc", builder.tuple()),
                                    builder.concatenate(
                                        builder.string("java: function dependency "),
                                        builder.call_method(builder.use("cell"), "name", builder.tuple()),
                                        builder.string(" is used but never implemented"),
                                    ),
                                    push_errors,
                                ),
                                push_errors(builder.call_method(builder.use("cell"), "errs", builder.tuple())),
                            ),
                        ),
                        entry(
                            "some",
                            gather_into(
                                target_builder.value_object(
                                    builder,
                                    "java_needs",
                                    builder.call_method(
                                        target_builder.value_object(builder, "java_unit", builder.use("unit_value")),
                                        "needs",
                                        builder.tuple(),
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.fail_gathered(
                builder,
                "__gather_errors",
                target_builder.Fail(
                    None, lambda errors: return_method(builder, builder.eresult_errors(builder.tuple(), errors)), True
                ),
            ),
            builder.return_(builder.eresult_ok(builder.tuple(), builder.tuple())),
        ),
    )


__all__ = [
    "JavaShorthands",
    "TARGET",
    "MAJOR",
    "SORT_INT",
    "SORT_LONG",
    "SORT_FLOAT",
    "SORT_DOUBLE",
    "SORT_REFERENCE",
    "SORT_VOID",
    "OBJECT",
    "METHOD_HANDLE",
    "HANDLE_DESCRIPTOR",
    "ERROR",
    "POOL_PACK",
    "DEPENDENCY",
    "records",
    "objects",
    "host_functions",
    "module_new_statements",
    "instructions_new",
    "java_value",
    "java_value_of",
    "java_code_value",
    "java_value_operand",
    "append_code",
    "host_call",
    "host_call_record",
    "code_of",
    "load",
    "current_module",
    "current_module_in",
    "current_module_must",
    "sort_of",
    "descriptor_of",
    "method_descriptor_of",
    "class_of",
    "width_of",
    "fresh_local",
    "store_into",
    "is_java",
    "converted_to",
    "result_local",
    "value_type",
    "ensure_local",
    "exception_classes",
    "java_method_record",
    "java_class_record",
    "default_constructor",
    "unit_of",
    "use_unit_option",
    "staged_constant",
    "return_type_object",
    "return_wrapper",
    "function_type_of",
    "empty_needs",
    "needs_of",
    "assembler",
    "jar_module",
]
