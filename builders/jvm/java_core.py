"""java.atz, part one: the representation the java target compiles to, shared by its types (java_types.py), its
declarations (java_declarations.py), its hooks (java_hooks.py) and its module (java.py). See java.py.

Code is a list of symbolic JVM instructions (`vinsn`: opcodes with their operands, labels as ints, members by
name and descriptor, function symbols by name), replayed into a jvm_asm.atz method builder when the application
assembles its classes (`host_class_bytes`). Every value lives in a local: an operation loads its operands, runs, and
stores its result into a fresh local, so the operand stack is empty between statements and control flow never
crosses a non-empty stack; a `vval` names a value's type and where it is (`vsrc`: a local, a constant, a static
field, an instance field of an object in a local, an element of an array in a local, a function symbol or a JDK
static method: a `MethodHandle` constant when loaded). A function compiles in a `vmod`, a builder of its own
(locals, labels, the landings' locals and classes, the units and dependency cells it uses); a compiled function is
a `vunit` whose spec is a method (`fn`), a declared type's class a `vunit` whose spec is a class (`cls`); every
unit carries the builder's items as its needs (`vneeds`, gathered transitively when the application assembles) and
the location its assembly errors are reported at."""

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
from . import asm as assembler
from . import jar as jar_module
from .asm import A
from .asm_tables import ARRAY_TYPES, HANDLE_KINDS, OP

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
    "cls": [("name", "str")],
    "str": [("v", "str")],
    "handle": [("kind", "int"), ("owner", "str"), ("name", "str"), ("desc", "str"), ("itf", "bool")],
}
# the symbolic instructions
INSTRUCTION_KINDS = {
    "op": [("opcode", "int")],
    "local": [("opcode", "int"), ("index", "int")],
    "iinc": [("index", "int"), ("delta", "int")],
    "push_int": [("v", "int")],
    "push_long": [("v", "long")],
    "push_float": [("bits", "uint")],
    "push_double": [("bits", "ulong")],
    "push_str": [("v", "str")],
    "field": [("opcode", "int"), ("owner", "str"), ("name", "str"), ("desc", "str")],
    "invoke": [("opcode", "int"), ("owner", "str"), ("name", "str"), ("desc", "str"), ("itf", "bool")],
    # a function symbol's static method (relocated into its holder class at assembly): the call, the handle
    "call_fn": [("sym", "str"), ("desc", "str")],
    "push_fn": [("sym", "str"), ("desc", "str")],
    # a method handle constant of a JDK member
    "push_handle": [("kind", "int"), ("owner", "str"), ("name", "str"), ("desc", "str"), ("itf", "bool")],
    "indy": [("name", "str"), ("desc", "str"), ("handle", "vconst"), ("args", "list_vconst")],
    "type_op": [("opcode", "int"), ("name", "str")],
    "newarray": [("atype", "int")],
    "jump": [("opcode", "int"), ("label", "int")],
    "mark": [("label", "int")],
    # a guarded region whose catch class is the class of the landing `dest`, resolved at the end of the function
    "guard": [("start", "int"), ("end", "int"), ("handler", "int"), ("dest", "jump_key")],
    "try_catch": [("start", "int"), ("end", "int"), ("handler", "int"), ("catch", "opt_str")],
    "line": [("n", "int")],
}
# where a value is
OPERAND_KINDS = {
    "local": [("index", "int")],
    "cint": [("v", "int")],
    "clong": [("v", "long")],
    "cfloat": [("bits", "uint")],
    "cdouble": [("bits", "ulong")],
    "constant_string": [("v", "str")],
    "cnull": [],
    "sfield": [("owner", "str"), ("name", "str"), ("desc", "str")],
    "field": [("obj", "int"), ("owner", "str"), ("name", "str"), ("desc", "str")],
    # an element of the array in local `arr` at the index in local `index` (`desc`: the element's)
    "element": [("arr", "int"), ("index", "int"), ("desc", "str")],
    # a function value: a function's symbol, or a JDK static method (`itf`: declared on an interface)
    "sym": [("name", "str")],
    "smethod": [("owner", "str"), ("name", "str"), ("itf", "bool")],
}


class JavaShorthands(A):
    """Shorthands for the java target's builders: the assembler builder's (`A`: types, lists, arithmetic) plus the
    symbolic instructions and value sources."""

    def __init__(self, builder, library):
        super().__init__(builder, library)
        # map values are boxed
        self.int_box = builder.module_builder.types_int_box()

    def ty(self, name):
        builder = self.builder
        if name == "opt_str":
            return self.L.option_type(self.str)
        if name == "jump_key":
            return builder.types_jump_key()
        if name == "vconst":
            return self.L.union_type("vconst")
        if name == "list_vconst":
            return builder.list_type(self.L.union_type("vconst"))
        return super().ty(name)

    def symbolic_instruction(self, tag, **fields):
        """A symbolic instruction value (in a body)."""
        library = self.L
        return library.union_value(
            "vinsn", tag, library.make("vi_" + tag, *[entry(key, value) for key, value in fields.items()])
        )

    def operand(self, tag, **fields):
        library = self.L
        return library.union_value(
            "vsrc", tag, library.make("vs_" + tag, *[entry(key, value) for key, value in fields.items()])
        )

    def opcode(self, name):
        return self.symbolic_instruction("op", opcode=self.n(OP[name]))

    def local(self, name, index):
        return self.symbolic_instruction("local", opcode=self.n(OP[name]), index=index)

    def jump(self, name, label):
        return self.symbolic_instruction("jump", opcode=self.n(OP[name]), label=label)

    def mark(self, label):
        return self.symbolic_instruction("mark", label=label)

    def field(self, name, owner, field_name, descriptor):
        return self.symbolic_instruction(
            "field", opcode=self.n(OP[name]), owner=owner, name=field_name, desc=descriptor
        )

    def invoke(self, name, owner, method_name, descriptor, is_interface=None):
        interface_flag = self.L.false() if is_interface is None else is_interface
        return self.symbolic_instruction(
            "invoke", opcode=self.n(OP[name]), owner=owner, name=method_name, desc=descriptor, itf=interface_flag
        )

    def type_instruction(self, name, class_name):
        return self.symbolic_instruction("type_op", opcode=self.n(OP[name]), name=class_name)

    def string(self, text):
        return self.builder.string(text)


def instructions_new(builder):
    return builder.list_new(builder.lower(builder.use("vinsn_t")))


def java_value(builder, type_, operand, temporary=False, place=False):
    """A java value: its type and where it is (`src`). `temp`: a fresh local of its own (a binding reuses it);
    `place`: it can be assigned to (a local binding, a field, an array element)."""
    return target_builder.temp_place_value(builder, "vval", type_, "src", operand, temporary, place)


def java_value_of(builder, code_value):
    return reinterpret(builder, code_value_value(builder, code_value), "vval")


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
    """Appends the loads of the value `cv` to `out` (its code is appended by the caller)."""
    return builder.foreach(
        host_call_record(
            builder, "host_load", entry("xx", xx(builder)), entry("v", java_value_of(builder, code_value))
        ),
        "__li",
        target_builder.push(builder, out, builder.use("__li")),
    )


def current_module(builder):
    return current_module_in(builder, builder.module_builder.types_code_value())


def current_module_in(builder, result_inner):
    return builder.call_method(
        target_builder.unwrap_method(
            builder,
            builder.call(
                builder.module_builder.reinterpret(),
                builder.tuple(
                    loc(builder), builder.field(xx(builder), "target"), lowered_object_type(builder, "vtarget")
                ),
            ),
            result_inner,
        ),
        "module",
        builder.tuple(),
    )


def current_module_must(builder, xx_):
    return builder.call_method(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(builder.field(xx_, "target"), lowered_object_type(builder, "vtarget")),
        ),
        "module",
        builder.tuple(),
    )


def sort_of(builder, xx_, type_):
    return aspect_call(builder, xx_, type_, "vtype_m", "sort")


def descriptor_of(builder, xx_, type_):
    return aspect_call(builder, xx_, type_, "vtype_m", "desc")


def method_descriptor_of(builder, xx_, type_):
    """The method descriptor of the function type `typ` (its values are method handles: `desc_of` is the handle's)."""
    return aspect_call(builder, xx_, type_, "vfn_m", "mdesc")


def class_of(builder, xx_, type_):
    """The internal class name of the reference type `typ`."""
    return host_call(builder, "host_class_of_descriptor", descriptor_of(builder, xx_, type_))


def width_of(builder, xx_, type_):
    return host_call(builder, "host_width", sort_of(builder, xx_, type_))


def fresh_local(builder, module, type_):
    """A fresh local of the module `mod` for a value of type `typ`."""
    return builder.call_method(module, "fresh_local", width_of(builder, xx(builder), type_))


def store_into(builder, out, index, type_):
    """Appends the store of the stack top into local `index` (a value of type `typ`)."""
    return target_builder.push(
        builder,
        out,
        host_call_record(
            builder, "host_store", entry("index", index), entry("sort", sort_of(builder, xx(builder), type_))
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
        builder.let("__rl", fresh_local(builder, module, type_)),
        *loads,
        store_into(builder, out, builder.use("__rl"), type_),
    )


def value_type(builder, xx_, type_):
    """The java type holding the values of `typ`: a declaration's stand-in (a dependency, a static) is the type it
    names; any other type is itself."""
    return builder.if_else(
        has_aspect(builder, xx_, type_, "java_function_dependency_interface"),
        aspect_call(builder, xx_, type_, "java_function_dependency_interface", "type"),
        builder.if_else(
            has_aspect(builder, xx_, type_, "vstatic_m"), aspect_call(builder, xx_, type_, "vstatic_m", "ty"), type_
        ),
    )


def ensure_local(builder, shorthands, out, module, code_value, type_, bind="__ol"):
    """Statements binding `bind` to a local holding the value `cv` (its own local, or a fresh one it is stored into);
    the value's code is appended by the caller."""
    return [
        builder.let(bind + "v", java_value_of(builder, code_value)),
        builder.let(
            bind,
            shorthands.match(
                builder.call_method(builder.use(bind + "v"), "src", builder.tuple()),
                bind + "s",
                [("local", builder.field(builder.use(bind + "s"), "index"))],
                builder.module_builder.labeled(
                    bind + "l",
                    builder.sequence(
                        builder.let(bind + "n", fresh_local(builder, module, type_)),
                        load(builder, out, code_value),
                        store_into(builder, out, builder.use(bind + "n"), type_),
                        builder.module_builder.return_to(bind + "l", builder.use(bind + "n")),
                    ),
                ),
            ),
        ),
    ]


def exception_classes(builder, xx_, throws_option):
    """The `Exceptions` entries of a function type's `throws` (an option of a class type): its class, or none."""
    return builder.match_of(
        throws_option,
        "__ex",
        None,
        entry("some", builder.list_new(string_type(builder), class_of(builder, xx_, builder.use("__ex")))),
        entry("none", builder.list_new(string_type(builder))),
    )


def java_method_record(builder, name, descriptor, flags, instructions, throws=None):
    """A `vmethod` value (in a body)."""
    return builder.module_builder.as_(
        builder.record(
            entry("name", name),
            entry("desc", descriptor),
            entry("flags", flags),
            entry("insns", instructions),
            entry("throws", builder.list_new(string_type(builder)) if throws is None else throws),
        ),
        builder.lower(builder.use("vmethod_r_t")),
    )


def java_class_record(builder, name, super_name, interfaces, flags, fields, methods, permitted=None):
    """A `vclass` value (in a body)."""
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
        builder.lower(builder.use("vclass_r_t")),
    )


# --- records, unions and objects ---


def records(builder, library, shorthands, statements):
    """The constant, instruction and source unions, the class specification records, the unit spec union, the
    builder's bookkeeping records."""
    for kind, fields in POOL_CONSTANT_KINDS.items():
        library.record(statements, "vc_" + kind)
        library.implement(
            statements, "vc_" + kind, *[entry(name, shorthands.ty(type_name)) for name, type_name in fields]
        )
    library.union(statements, "vconst")
    for kind in POOL_CONSTANT_KINDS:
        library.variant(statements, "vconst", kind, "vc_" + kind)
    statements.append(builder.let("vconst_t", library.union_type("vconst")))
    for kind, fields in INSTRUCTION_KINDS.items():
        library.record(statements, "vi_" + kind)
        library.implement(
            statements, "vi_" + kind, *[entry(name, shorthands.ty(type_name)) for name, type_name in fields]
        )
    library.union(statements, "vinsn")
    for kind in INSTRUCTION_KINDS:
        library.variant(statements, "vinsn", kind, "vi_" + kind)
    statements.append(builder.let("vinsn_t", library.union_type("vinsn")))
    for kind, fields in OPERAND_KINDS.items():
        library.record(statements, "vs_" + kind)
        library.implement(
            statements, "vs_" + kind, *[entry(name, shorthands.ty(type_name)) for name, type_name in fields]
        )
    library.union(statements, "vsrc")
    for kind in OPERAND_KINDS:
        library.variant(statements, "vsrc", kind, "vs_" + kind)
    statements.append(builder.let("vsrc_t", library.union_type("vsrc")))
    library.record(statements, "vfield")
    library.implement(
        statements,
        "vfield",
        entry("name", shorthands.str),
        entry("desc", shorthands.str),
        entry("flags", shorthands.int),
    )
    library.record(statements, "vmethod")
    library.implement(
        statements,
        "vmethod",
        entry("name", shorthands.str),
        entry("desc", shorthands.str),
        entry("flags", shorthands.int),
        entry("insns", builder.list_type(library.union_type("vinsn"))),
        entry("throws", builder.list_type(shorthands.str)),
    )
    library.record(statements, "vclass")
    library.implement(
        statements,
        "vclass",
        entry("name", shorthands.str),
        entry("super_name", shorthands.str),
        entry("interfaces", builder.list_type(shorthands.str)),
        entry("flags", shorthands.int),
        entry("fields", builder.list_type(library.record_type("vfield"))),
        entry("methods", builder.list_type(library.record_type("vmethod"))),
        entry("permitted", builder.list_type(shorthands.str)),
    )
    # a unit's spec: a class, or a function's static method (packed into a holder class by the application)
    library.record(statements, "vus_cls")
    library.implement(statements, "vus_cls", entry("cls", library.record_type("vclass")))
    library.record(statements, "vus_fn")
    library.implement(statements, "vus_fn", entry("method", library.record_type("vmethod")))
    # a jar dependency: the `vt_jar` object (java_jar.py) as an `eval.value` (the object type is defined after
    # the records)
    library.record(statements, "vus_jar")
    library.implement(statements, "vus_jar", entry("jar", builder.module_builder.eval_value()))
    library.union(statements, "vunitspec")
    library.variant(statements, "vunitspec", "cls", "vus_cls")
    library.variant(statements, "vunitspec", "fn", "vus_fn")
    library.variant(statements, "vunitspec", "jar", "vus_jar")
    library.record(statements, "vslot")
    library.implement(statements, "vslot", entry("key", builder.types_jump_key()), entry("index", shorthands.int))
    library.record(statements, "vlabel")
    library.implement(statements, "vlabel", entry("key", builder.types_jump_key()), entry("label", shorthands.int))
    library.record(statements, "vparam")
    library.implement(statements, "vparam", entry("name", shorthands.str), entry("ty", eval_type(builder)))
    # the landings' classes: a landing catching a class, a landing passing on to its parent (or out of the function)
    library.record(statements, "vland_cls")
    library.implement(statements, "vland_cls", entry("key", builder.types_jump_key()), entry("cls", shorthands.str))
    library.record(statements, "vland_parent")
    library.implement(
        statements,
        "vland_parent",
        entry("key", builder.types_jump_key()),
        entry("parent", library.option_type(builder.types_jump_key())),
    )


def objects(builder, library, shorthands, statements):
    """`vcode`, `vval`, `vbinding`, `vcell`, `vdepuse`, `vunit`, `vneeds`, `vmod`, `vtarget`, the type objects."""
    target_builder.define_interface(
        builder,
        statements,
        "vtype_m",
        entry("desc", string_type(builder)),
        entry("sort", int_type(builder)),
        entry("base", eval_type(builder)),
    )
    for marker in [
        "vint_m",
        "vlong_m",
        "vfloat_m",
        "vdouble_m",
        "vbool_m",
        "vbyte_m",
        "vshort_m",
        "vchar_m",
        "vstring_m",
        "vvoid_m",
        "vunitt_m",
    ]:
        target_builder.define_interface(builder, statements, marker)
    target_builder.define_interface(
        builder,
        statements,
        "vfn_m",
        entry("parameters", builder.list_type(eval_type(builder))),
        entry("ret", eval_type(builder)),
        entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
        entry("mdesc", string_type(builder)),
    )
    target_builder.define_interface(builder, statements, "varray_m", entry("element", eval_type(builder)))
    target_builder.define_interface(builder, statements, "varraynew_m", entry("element", eval_type(builder)))
    target_builder.define_interface(builder, statements, "vis_m", entry("ty", eval_type(builder)))
    target_builder.define_interface(builder, statements, "vcast_m", entry("ty", eval_type(builder)))
    target_builder.define_interface(builder, statements, "vmod_m")
    target_builder.define_interface(builder, statements, "vbinding_m")
    target_builder.define_interface(builder, statements, "java_throw_interface")
    target_builder.define_interface(builder, statements, "java_panic_interface")
    define_object(
        builder,
        statements,
        "vcode",
        "java code",
        builder.record(entry("insns", builder.list_type(builder.use("vinsn_t")))),
    )
    statements.append(
        builder.implement_interface(builder.use("vcode"), builder.module_builder.builtin("eval", "code_dyn"))
    )
    method(
        builder,
        statements,
        "vcode",
        "insns",
        builder.tuple(),
        builder.list_type(builder.use("vinsn_t")),
        inner_field(builder, "insns"),
    )
    define_object(
        builder,
        statements,
        "vval",
        "java value",
        builder.record(
            entry("type", eval_type(builder)),
            entry("src", builder.use("vsrc_t")),
            entry("temp", shorthands.bool),
            entry("place", shorthands.bool),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("vval"),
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
    accessor(builder, statements, "vval", "type", eval_type(builder))
    accessor(builder, statements, "vval", "src", builder.use("vsrc_t"))
    accessor(builder, statements, "vval", "temp", shorthands.bool)
    accessor(builder, statements, "vval", "place", shorthands.bool)
    statements.append(
        builder.implement_interface(
            builder.use("vval"),
            builder.module_builder.eval_value(),
            entry("type", inner_field(builder, "type")),
            entry("artifact_exporter", target_builder.artifact_exporter_implementation(builder, "vval")),
        )
    )
    # a binding: a local of the type
    define_object(
        builder,
        statements,
        "vbinding",
        "java binding",
        builder.record(entry("index", shorthands.int), entry("ty", eval_type(builder))),
    )
    accessor(builder, statements, "vbinding", "index", shorthands.int)
    accessor(builder, statements, "vbinding", "ty", eval_type(builder))
    statements.append(builder.implement_interface(builder.use("vbinding"), builder.module_builder.eval_binding_slot()))
    statements.append(
        builder.implement_interface(
            builder.use("vbinding"),
            builder.field(builder.use("values"), "retag_slot"),
            entry(
                "retag_slot",
                construct(
                    builder, "vbinding", entry("index", inner_field(builder, "index")), entry("ty", builder.use("arg"))
                ),
            ),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("vbinding"),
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
                            inner_field(builder, "ty"),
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
    target_builder.define_empty_binding(builder, statements, "vebinding", "java empty value binding")
    target_builder.dependency_cell(builder, statements, "vcell", "java dependency cell")
    target_builder.define_record(
        builder,
        statements,
        "vdepuse",
        "java dependency use",
        [("cell", object_type(builder, "vcell")), ("loc", loc_type(builder))],
    )
    target_builder.define_interface(
        builder,
        statements,
        "java_function_dependency_interface",
        entry("id", target_builder.unique_type(builder)),
        entry("name", string_type(builder)),
        entry("parameters", builder.list_type(string_type(builder))),
        entry("type", eval_type(builder)),
        entry("cell", object_type(builder, "vcell")),
    )
    target_builder.define_interface(
        builder,
        statements,
        "vstatic_m",
        entry("owner", string_type(builder)),
        entry("name", string_type(builder)),
        entry("ty", eval_type(builder)),
        entry("is_field", shorthands.bool),
        entry("is_iface", shorthands.bool),
    )
    # a unit: its symbol (a class name, or a function's symbol), its spec, what it needs (a `vneeds`, as an
    # `eval.value`) and where its assembly errors are reported
    target_builder.define_record(
        builder,
        statements,
        "vunit",
        "java unit",
        [
            ("sym", string_type(builder)),
            ("spec", library.union_type("vunitspec")),
            ("needs", builder.module_builder.eval_value()),
            ("loc", loc_type(builder)),
        ],
    )
    define_object(
        builder,
        statements,
        "vneeds",
        "java needs",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("funcs", builder.list_type(object_type(builder, "vunit"))),
            entry("tunits", builder.list_type(object_type(builder, "vunit"))),
            entry("uses", builder.list_type(object_type(builder, "vdepuse"))),
        ),
    )
    for field, field_type in [
        ("id", target_builder.unique_type(builder)),
        ("funcs", builder.list_type(object_type(builder, "vunit"))),
        ("tunits", builder.list_type(object_type(builder, "vunit"))),
        ("uses", builder.list_type(object_type(builder, "vdepuse"))),
    ]:
        accessor(builder, statements, "vneeds", field, field_type)
    _needs_gather(builder, library, shorthands, statements)
    # the function builder: counters, locals, labels, the landings' slots and classes, the exception destinations
    # transferred to, the function's exception class, the units and cells it uses
    define_object(
        builder,
        statements,
        "vmod",
        "java module",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("n", shorthands.int),
            entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            entry("locals", shorthands.int),
            entry("funcs", builder.list_type(object_type(builder, "vunit"))),
            entry("tunits", builder.list_type(object_type(builder, "vunit"))),
            entry("uses", builder.list_type(object_type(builder, "vdepuse"))),
            entry("labels", builder.list_type(library.record_type("vlabel"))),
            entry("exits", builder.list_type(library.record_type("vslot"))),
            entry("excs", builder.list_type(library.record_type("vslot"))),
            entry("land_cls", builder.list_type(library.record_type("vland_cls"))),
            entry("land_parent", builder.list_type(library.record_type("vland_parent"))),
            entry("dests", builder.list_type(builder.types_jump_key())),
            entry("exc_cls", builder.call(builder.module_builder.types_option(), string_type(builder))),
        ),
    )
    define_object(
        builder, statements, "vtarget", "java target", builder.record(entry("module", object_type(builder, "vmod")))
    )
    accessor(builder, statements, "vtarget", "module", object_type(builder, "vmod"))
    accessor(builder, statements, "vmod", "id", target_builder.unique_type(builder))
    accessor(builder, statements, "vmod", "funcs", builder.list_type(object_type(builder, "vunit")))
    accessor(builder, statements, "vmod", "uses", builder.list_type(object_type(builder, "vdepuse")))
    for marker_object in ["vmod"]:
        target_builder.marker_type(
            builder,
            statements,
            marker_object,
            marker_object,
            marker_object + "_m",
            builder.aspect_dispatch(target_builder.lower_use(builder, marker_object + "_m_id")),
        )
        statements.append(
            builder.implement_interface(builder.use(marker_object), object_type(builder, marker_object + "_m"))
        )
    # the type objects (implemented by java_types.py and java_declarations.py) and their identity markers
    for object_name, descriptor in [
        ("vt_int", "java int type"),
        ("vt_long", "java long type"),
        ("vt_float", "java float type"),
        ("vt_double", "java double type"),
        ("vt_byte", "java byte type"),
        ("vt_short", "java short type"),
        ("vt_char", "java char type"),
        ("vt_bool", "java bool type"),
        ("vt_string", "java string type"),
        ("vt_void", "java void type"),
        ("vt_unit", "java unit type"),
        ("java_throw", "java throw"),
        ("java_panic", "java panic"),
    ]:
        define_object(builder, statements, object_name, descriptor, builder.tuple())
    define_object(
        builder,
        statements,
        "vt_fn",
        "java function type",
        builder.record(
            entry("parameters", builder.list_type(eval_type(builder))),
            entry("ret", eval_type(builder)),
            entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            entry("mdesc", string_type(builder)),
        ),
    )
    # an array type and its constructor carry the element's descriptor (a type answers its descriptor without a
    # context)
    define_object(
        builder,
        statements,
        "vt_array",
        "java array type",
        builder.record(entry("element", eval_type(builder)), entry("desc", string_type(builder))),
    )
    define_object(
        builder,
        statements,
        "vt_array_new",
        "java array constructor",
        builder.record(entry("element", eval_type(builder)), entry("desc", string_type(builder))),
    )
    define_object(builder, statements, "vt_is", "java instanceof", builder.record(entry("ty", eval_type(builder))))
    define_object(builder, statements, "vt_cast", "java checkcast", builder.record(entry("ty", eval_type(builder))))
    keys_type = builder.list_type(builder.module_builder.types_constkey())
    unit_option_type = builder.call(builder.module_builder.types_option(), object_type(builder, "vunit"))
    members_type = builder.list_type(
        builder.record(
            entry("key", builder.module_builder.types_constkey()),
            entry("name", string_type(builder)),
            entry("ty", eval_type(builder)),
        )
    )
    variants_type = builder.list_type(
        builder.record(entry("key", builder.module_builder.types_constkey()), entry("ty", eval_type(builder)))
    )
    define_object(
        builder,
        statements,
        "vt_rec",
        "java record type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("sym", string_type(builder)),
            entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            entry("impl", shorthands.bool),
            entry("keys", keys_type),
            entry("elems", builder.list_type(eval_type(builder))),
            entry("names", builder.list_type(string_type(builder))),
            entry("super_name", string_type(builder)),
            entry("ctor", string_type(builder)),
            entry("unit", unit_option_type),
        ),
    )
    define_object(
        builder,
        statements,
        "vt_tagged",
        "java tagged union type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("sym", string_type(builder)),
            entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            entry("impl", shorthands.bool),
            entry("variants", variants_type),
            entry("unit", unit_option_type),
            entry("vunits", builder.list_type(object_type(builder, "vunit"))),
        ),
    )
    define_object(
        builder,
        statements,
        "vt_variant",
        "java variant constructor",
        builder.record(
            entry("ty", eval_type(builder)),
            entry("key", builder.module_builder.types_constkey()),
            entry("index", shorthands.int),
            entry("payload", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        statements,
        "vt_obj",
        "java object type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("name", string_type(builder)),
            entry("host", shorthands.bool),
            entry("itf", shorthands.bool),
            entry("methods", members_type),
            entry("fields", members_type),
            entry("unit", unit_option_type),
        ),
    )
    define_object(
        builder,
        statements,
        "vt_hnew",
        "java host constructor",
        builder.record(entry("cls", eval_type(builder)), entry("parameters", builder.list_type(eval_type(builder)))),
    )
    define_object(
        builder,
        statements,
        "vt_mref",
        "java method reference",
        builder.record(
            entry("object", eval_type(builder)), entry("name", string_type(builder)), entry("sig", eval_type(builder))
        ),
    )
    define_object(
        builder,
        statements,
        "vt_impl",
        "java implementation type",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("sym", string_type(builder)),
            entry("name", string_type(builder)),
            entry("object", eval_type(builder)),
            entry("inner", eval_type(builder)),
            entry("methods", members_type),
            entry("unit", object_type(builder, "vunit")),
        ),
    )
    define_object(
        builder,
        statements,
        "vt_inew",
        "java implementation constructor",
        builder.record(entry("ty", eval_type(builder))),
    )
    target_builder.define_interface(
        builder,
        statements,
        "vrec_m",
        entry("keys", keys_type),
        entry("elems", builder.list_type(eval_type(builder))),
        entry("id", target_builder.unique_type(builder)),
        entry("sym", string_type(builder)),
        entry("super_name", string_type(builder)),
    )
    target_builder.define_interface(
        builder,
        statements,
        "vtagged_m",
        entry("variants", variants_type),
        entry("id", target_builder.unique_type(builder)),
        entry("sym", string_type(builder)),
    )
    target_builder.define_interface(
        builder,
        statements,
        "vvariant_m",
        entry("ty", eval_type(builder)),
        entry("key", builder.module_builder.types_constkey()),
    )
    target_builder.define_interface(
        builder,
        statements,
        "vobj_m",
        entry("id", target_builder.unique_type(builder)),
        entry("name", string_type(builder)),
        entry("host", shorthands.bool),
        entry("itf", shorthands.bool),
    )
    target_builder.define_interface(
        builder, statements, "vmref_m", entry("object", eval_type(builder)), entry("name", string_type(builder))
    )
    target_builder.define_interface(
        builder,
        statements,
        "vimpl_m",
        entry("id", target_builder.unique_type(builder)),
        entry("object", eval_type(builder)),
        entry("inner", eval_type(builder)),
        entry("methods", members_type),
    )
    target_builder.define_interface(builder, statements, "vinew_m", entry("ty", eval_type(builder)))
    target_builder.define_interface(
        builder,
        statements,
        "vhnew_m",
        entry("cls", eval_type(builder)),
        entry("parameters", builder.list_type(eval_type(builder))),
    )


def module_new_statements(builder, id_expr):
    """Statements binding `m` to a fresh builder of identity `id_expr` with its own context."""
    return [
        builder.let(
            "m",
            construct(
                builder,
                "vmod",
                entry("id", id_expr),
                entry("n", builder.int_of(0)),
                entry("xx", builder.option_none(builder.types_expr_context())),
                entry("locals", builder.int_of(0)),
                entry("funcs", builder.list_new(lowered_object_type(builder, "vunit"))),
                entry("tunits", builder.list_new(lowered_object_type(builder, "vunit"))),
                entry("uses", builder.list_new(lowered_object_type(builder, "vdepuse"))),
                entry("labels", builder.list_new(builder.lower(builder.use("vlabel_r_t")))),
                entry("exits", builder.list_new(builder.lower(builder.use("vslot_r_t")))),
                entry("excs", builder.list_new(builder.lower(builder.use("vslot_r_t")))),
                entry("land_cls", builder.list_new(builder.lower(builder.use("vland_cls_r_t")))),
                entry("land_parent", builder.list_new(builder.lower(builder.use("vland_parent_r_t")))),
                entry("dests", builder.list_new(builder.types_jump_key())),
                entry("exc_cls", builder.option_none(string_type(builder))),
            ),
        ),
        builder.let("tgt", construct(builder, "vtarget", entry("module", builder.use("m")))),
        builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
        builder.let(
            "sc",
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
            "ctx",
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    entry("scope", builder.use("sc")),
                    entry(
                        "target", builder.module_builder.as_(builder.use("tgt"), builder.module_builder.eval_target())
                    ),
                    entry("vx", builder.use("vx")),
                    entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        ),
        builder.call_method(builder.use("m"), "set_xx", builder.use("ctx")),
    ]


DEPENDENCY = target_builder.DependencyCompile(
    "vunit", "$", lambda builder, field_of: module_new_statements(builder, field_of("id")), lambda builder, field: ()
)


# --- host functions ---


def host_functions(builder, library, shorthands, statements):
    """`host_instructions`, `host_code`, `host_append`, `host_is_java`, `host_width`, `host_load`, `host_store`,
    `host_store_to`, the array element opcodes, `host_class_of_descriptor`, `host_constant_string`,
    `host_function_descriptor`, `host_pool_bound`, `host_class_bytes`."""
    target_builder.function_definition(
        builder, statements, TARGET, "host_instructions", code_type(builder), builder.list_type(builder.use("vinsn_t"))
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_code", builder.list_type(builder.use("vinsn_t")), code_type(builder)
    )
    statements.append(
        builder.let("host_append_definition", builder.define_function(builder.use("definer"), TARGET + ".host_append"))
    )
    statements.append(builder.let("host_append", builder.field(builder.use("host_append_definition"), "func")))
    builder.function_signatures["host_append"] = [
        builder.record(entry("out", builder.list_type(builder.use("vinsn_t"))), entry("code", code_type(builder))),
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
            builder.record(entry("xx", xx_type(builder)), entry("ty", eval_type(builder))),
            shorthands.int,
        )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_load",
        builder.record(entry("xx", xx_type(builder)), entry("v", object_type(builder, "vval"))),
        builder.list_type(builder.use("vinsn_t")),
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_store",
        builder.record(entry("index", shorthands.int), entry("sort", shorthands.int)),
        builder.use("vinsn_t"),
    )
    for name in ["host_array_load_opcode", "host_array_store_opcode"]:
        target_builder.function_definition(builder, statements, TARGET, name, shorthands.str, shorthands.int)
    target_builder.function_definition(
        builder, statements, TARGET, "host_array_new", shorthands.str, builder.use("vinsn_t")
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_class_of_descriptor", shorthands.str, shorthands.str
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_field_name", builder.module_builder.types_constkey(), shorthands.str
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_local_index", builder.use("vsrc_t"), shorthands.int
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_store_to",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("place", object_type(builder, "vval")),
            entry("value", object_type(builder, "vval")),
        ),
        builder.list_type(builder.use("vinsn_t")),
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_constant_string",
        builder.record(entry("xx", xx_type(builder)), entry("cv", code_value_type(builder))),
        shorthands.str,
    )
    target_builder.function_definition(
        builder, statements, TARGET, "host_pool_bound", library.record_type("vmethod"), shorthands.int
    )
    target_builder.function_definition(
        builder,
        statements,
        TARGET,
        "host_class_bytes",
        builder.record(
            entry("spec", library.record_type("vclass")),
            entry("holders", builder.map_type(shorthands.str, shorthands.str)),
            entry("supers", builder.map_type(shorthands.str, shorthands.str)),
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
            entry("ret", eval_type(builder)),
        ),
        shorthands.str,
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_function_descriptor",
        body(
            builder,
            builder.let("__ds", builder.list_new(shorthands.str)),
            builder.foreach(
                argument(builder, "parameters"),
                "__p",
                target_builder.push(
                    builder,
                    builder.use("__ds"),
                    aspect_call(builder, argument(builder, "xx"), builder.use("__p"), "vtype_m", "desc"),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("("),
                    builder.join(builder.use("__ds"), ""),
                    builder.string(")"),
                    aspect_call(builder, argument(builder, "xx"), argument(builder, "ret"), "vtype_m", "desc"),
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
                    "c",
                    None,
                    entry("none", instructions_new(builder)),
                    entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("c"), "cast", lowered_object_type(builder, "vcode")),
                            "r",
                            builder.call_method(builder.use("r"), "insns", builder.tuple()),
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
                    target_builder.construct_with(builder, "vcode", builder.record(entry("insns", builder.use("arg")))),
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
                "i",
                target_builder.push(builder, argument(builder, "out"), builder.use("i")),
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
                        builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "vtype_m"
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
                        builder.equal(builder.use("arg"), shorthands.n(SORT_LONG)),
                        library.true(),
                        builder.equal(builder.use("arg"), shorthands.n(SORT_DOUBLE)),
                    ),
                    shorthands.n(2),
                    shorthands.n(1),
                )
            ),
        ),
    )

    def op_by_sort(sort_expression, table):
        out = library.panic(builder.string("java: a void value is loaded"))
        for sort, opcode in reversed(sorted(table.items())):
            out = builder.if_else(builder.equal(sort_expression, shorthands.n(sort)), shorthands.n(opcode), out)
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
                by_desc(builder.use("arg"), lambda opcodes: shorthands.n(OP[opcodes[0]]), shorthands.n(OP["aaload"]))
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
                by_desc(builder.use("arg"), lambda opcodes: shorthands.n(OP[opcodes[1]]), shorthands.n(OP["aastore"]))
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
                    lambda opcodes: shorthands.symbolic_instruction("newarray", atype=shorthands.n(opcodes[2])),
                    shorthands.type_instruction(
                        "anewarray", host_call(builder, "host_class_of_descriptor", builder.use("arg"))
                    ),
                )
            ),
        ),
    )

    operand = builder.use("__s")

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
            builder.let("__t", builder.call_method(argument(builder, "v"), "type", builder.tuple())),
            builder.return_(
                shorthands.match(
                    builder.call_method(argument(builder, "v"), "src", builder.tuple()),
                    "__s",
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
                                            entry("ty", builder.use("__t")),
                                        ),
                                        index=builder.field(operand, "index"),
                                    )
                                )
                            ),
                        ),
                        (
                            "cint",
                            ret_out(
                                out_push(shorthands.symbolic_instruction("push_int", v=builder.field(operand, "v")))
                            ),
                        ),
                        (
                            "clong",
                            ret_out(
                                out_push(shorthands.symbolic_instruction("push_long", v=builder.field(operand, "v")))
                            ),
                        ),
                        (
                            "cfloat",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction("push_float", bits=builder.field(operand, "bits"))
                                )
                            ),
                        ),
                        (
                            "cdouble",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction("push_double", bits=builder.field(operand, "bits"))
                                )
                            ),
                        ),
                        (
                            "constant_string",
                            ret_out(
                                out_push(shorthands.symbolic_instruction("push_str", v=builder.field(operand, "v")))
                            ),
                        ),
                        ("cnull", ret_out(out_push(shorthands.opcode("aconst_null")))),
                        (
                            "sfield",
                            ret_out(
                                out_push(
                                    shorthands.field(
                                        "getstatic",
                                        builder.field(operand, "owner"),
                                        builder.field(operand, "name"),
                                        builder.field(operand, "desc"),
                                    )
                                )
                            ),
                        ),
                        (
                            "field",
                            ret_out(
                                out_push(shorthands.local("aload", builder.field(operand, "obj"))),
                                out_push(
                                    shorthands.field(
                                        "getfield",
                                        builder.field(operand, "owner"),
                                        builder.field(operand, "name"),
                                        builder.field(operand, "desc"),
                                    )
                                ),
                            ),
                        ),
                        (
                            "element",
                            ret_out(
                                out_push(shorthands.local("aload", builder.field(operand, "arr"))),
                                out_push(shorthands.local("iload", builder.field(operand, "index"))),
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "op",
                                        opcode=host_call(
                                            builder, "host_array_load_opcode", builder.field(operand, "desc")
                                        ),
                                    )
                                ),
                            ),
                        ),
                        # a function value loads as a method handle constant
                        (
                            "sym",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "push_fn",
                                        sym=builder.field(operand, "name"),
                                        desc=method_descriptor_of(builder, argument(builder, "xx"), builder.use("__t")),
                                    )
                                )
                            ),
                        ),
                        (
                            "smethod",
                            ret_out(
                                out_push(
                                    shorthands.symbolic_instruction(
                                        "push_handle",
                                        kind=shorthands.n(HANDLE_KINDS["invoke_static"]),
                                        owner=builder.field(operand, "owner"),
                                        name=builder.field(operand, "name"),
                                        desc=method_descriptor_of(builder, argument(builder, "xx"), builder.use("__t")),
                                        itf=builder.field(operand, "itf"),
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
    # the load/store/return opcodes of a type, by its sort (read off the type's `vtype_m` in the caller's context)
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
                builder.let("__srt", sort_of(builder, argument(builder, "xx"), argument(builder, "ty"))),
                builder.return_(op_by_sort(builder.use("__srt"), table)),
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
                "__b", builder.call(builder.lower(builder.field(builder.use("cf"), "mutf8_encode")), builder.use("arg"))
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("__b"), "get", shorthands.n(0)), "wrap", shorthands.int
                        ),
                        shorthands.n(76),
                    )
                ),
                return_method(builder, builder.use("arg")),
            ),
            builder.let("__sub", builder.list_new(shorthands.ub)),
            builder.let("__k", shorthands.n(1)),
            library.while_(
                "__cd",
                shorthands.lt(
                    builder.use("__k"), shorthands.sub(shorthands.length(builder.use("__b")), shorthands.n(1))
                ),
                target_builder.push(
                    builder, builder.use("__sub"), builder.call_method(builder.use("__b"), "get", builder.use("__k"))
                ),
                builder.increment(builder.use("__k")),
            ),
            builder.return_(
                builder.call(builder.lower(builder.field(builder.use("cf"), "mutf8_decode")), builder.use("__sub"))
            ),
        ),
    )
    # the field name of a member key: a str key's text when it has none of `. ; [ /` and is not empty, else `k_` and
    # the identifier of the key's canonical text (a str key's canonical text is quoted, `\` and `"` escaped)
    character_byte = builder.use("__cb")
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
            builder.let("__can", builder.call(builder.eval_builtin("constkey_canonical"), builder.use("arg"))),
            builder.let("__cs", builder.call(builder.module_builder.eval_str_utf8(), builder.use("__can"))),
            builder.let(
                "__ok",
                builder.record(entry("v", shorthands.gt(shorthands.length(builder.use("__cs")), shorthands.n(2)))),
            ),
            builder.if_only(
                builder.field(builder.use("__ok"), "v"),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.module_builder.as_(
                                builder.call_method(builder.use("__cs"), "get", shorthands.n(0)), int_type(builder)
                            ),
                            target_builder.number(builder, ord('"')),
                        )
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__ok"), "v"), target_builder.bool_false(builder)
                    ),
                ),
            ),
            builder.let("__txt", builder.list_new(builder.module_builder.types_byte())),
            builder.if_only(
                builder.field(builder.use("__ok"), "v"),
                builder.sequence(
                    builder.let("__k", shorthands.n(1)),
                    library.while_(
                        "__fn",
                        shorthands.lt(
                            builder.use("__k"), shorthands.sub(shorthands.length(builder.use("__cs")), shorthands.n(1))
                        ),
                        builder.let("__cb", builder.call_method(builder.use("__cs"), "get", builder.use("__k"))),
                        builder.if_only(
                            builder.equal(character_number, target_builder.number(builder, ord("\\"))),
                            builder.sequence(
                                builder.increment(builder.use("__k")),
                                builder.module_builder.set(
                                    builder.use("__cb"),
                                    builder.call_method(builder.use("__cs"), "get", builder.use("__k")),
                                ),
                            ),
                        ),
                        builder.if_only(
                            forbidden_character,
                            builder.module_builder.set(
                                builder.field(builder.use("__ok"), "v"), target_builder.bool_false(builder)
                            ),
                        ),
                        target_builder.push(builder, builder.use("__txt"), character_byte),
                        builder.increment(builder.use("__k")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__ok"), "v")),
                return_method(
                    builder,
                    builder.concatenate(
                        builder.string("k_"), target_builder.identifier_of(builder, builder.use("__can"))
                    ),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__txt")),
                    "__s",
                    None,
                    entry("some", builder.use("__s")),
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
                    "__s",
                    [("local", builder.field(builder.use("__s"), "index"))],
                    library.panic(builder.string("java: a temp is not a local")),
                )
            ),
        ),
    )
    # a store to a place: the value's loads then the store by the place's kind
    loads = builder.foreach(
        builder.use("__loads"), "__l", target_builder.push(builder, builder.use("__out"), builder.use("__l"))
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_store_to",
        body(
            builder,
            builder.let("__out", instructions_new(builder)),
            builder.let("__ty", builder.call_method(argument(builder, "place"), "type", builder.tuple())),
            builder.let("__srt", sort_of(builder, argument(builder, "xx"), builder.use("__ty"))),
            builder.let(
                "__loads",
                host_call_record(
                    builder, "host_load", entry("xx", argument(builder, "xx")), entry("v", argument(builder, "value"))
                ),
            ),
            shorthands.match(
                builder.call_method(argument(builder, "place"), "src", builder.tuple()),
                "__s",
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
                                    entry("sort", builder.use("__srt")),
                                )
                            ),
                        ),
                    ),
                    (
                        "sfield",
                        builder.sequence(
                            loads,
                            out_push(
                                shorthands.field(
                                    "putstatic",
                                    builder.field(operand, "owner"),
                                    builder.field(operand, "name"),
                                    builder.field(operand, "desc"),
                                )
                            ),
                        ),
                    ),
                    (
                        "field",
                        builder.sequence(
                            out_push(shorthands.local("aload", builder.field(operand, "obj"))),
                            loads,
                            out_push(
                                shorthands.field(
                                    "putfield",
                                    builder.field(operand, "owner"),
                                    builder.field(operand, "name"),
                                    builder.field(operand, "desc"),
                                )
                            ),
                        ),
                    ),
                    (
                        "element",
                        builder.sequence(
                            out_push(shorthands.local("aload", builder.field(operand, "arr"))),
                            out_push(shorthands.local("iload", builder.field(operand, "index"))),
                            loads,
                            out_push(
                                shorthands.symbolic_instruction(
                                    "op",
                                    opcode=host_call(
                                        builder, "host_array_store_opcode", builder.field(operand, "desc")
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
                "sk",
                target_builder.aspect_lookup(
                    builder,
                    argument(builder, "xx"),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("sk"), "is_some")),
                builder.module_builder.panic(builder.string("java: expected a constant string")),
            ),
            builder.return_(
                target_builder.interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("sk"), "value"),
                    code_value_value(builder, argument(builder, "cv")),
                )
            ),
        ),
    )
    _pool_bound(builder, library, shorthands, statements)
    _class_bytes(builder, library, shorthands, statements)


def _pool_bound(builder, library, shorthands, statements):
    """`host_pool_bound(vmethod)`: an upper bound of the constant pool slots the method's instructions intern: 6 per
    instruction naming a member, class, string, function or handle, 2 per long or double constant, 1 per int constant
    outside the `sipush` range, 2 for the method's name and descriptor."""
    pool_kinds = ["field", "invoke", "call_fn", "push_fn", "push_handle", "type_op", "push_str"]
    instruction_index = builder.use("__x")
    target_builder.function_implementation(
        builder,
        statements,
        "host_pool_bound",
        body(
            builder,
            builder.let("__n", builder.record(entry("v", shorthands.n(2)))),
            builder.foreach(
                builder.field(builder.use("arg"), "insns"),
                "__in",
                shorthands.match(
                    builder.use("__in"),
                    "__x",
                    [
                        (
                            kind,
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                shorthands.add(builder.field(builder.use("__n"), "v"), shorthands.n(6)),
                            ),
                        )
                        for kind in pool_kinds
                    ]
                    + [
                        (
                            "indy",
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                shorthands.add(
                                    builder.field(builder.use("__n"), "v"),
                                    shorthands.add(
                                        shorthands.n(6),
                                        shorthands.mul(
                                            shorthands.n(6), shorthands.length(builder.field(instruction_index, "args"))
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "push_long",
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                shorthands.add(builder.field(builder.use("__n"), "v"), shorthands.n(2)),
                            ),
                        ),
                        (
                            "push_double",
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                shorthands.add(builder.field(builder.use("__n"), "v"), shorthands.n(2)),
                            ),
                        ),
                        (
                            "push_int",
                            builder.if_only(
                                builder.if_else(
                                    shorthands.lt(builder.field(instruction_index, "v"), shorthands.n(-32768)),
                                    library.true(),
                                    shorthands.gt(builder.field(instruction_index, "v"), shorthands.n(32767)),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__n"), "v"),
                                    shorthands.add(builder.field(builder.use("__n"), "v"), shorthands.n(1)),
                                ),
                            ),
                        ),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.return_(builder.field(builder.use("__n"), "v")),
        ),
    )


def _class_bytes(builder, library, shorthands, statements):
    """`host_class_bytes({spec, holders, supers, loc})`: the class assembled by jvm_asm with the hierarchy `supers`:
    each method's instructions replayed into a method builder, labels mapped as they are met, function symbols
    relocated into their holder classes (`holders`: symbol to class); a class file limit exceeded is a compile error
    at `loc`."""

    def assembler_field(*fields):
        return builder.lower(builder.field(builder.use("asm"), *fields))

    method_instructions = builder.use("__mi")
    instruction = builder.use("__in")
    bytes_type = shorthands.bytes

    def instruction_field(*fields):
        return builder.field(builder.use("__x"), *fields)

    def lbl(label):
        """The asm label of the symbolic label `label` (allocated when first met)."""
        return library.block(
            "__lb",
            library.while_(
                "__lbg",
                shorthands.le(shorthands.length(builder.use("__labels")), label),
                target_builder.push(builder, builder.use("__labels"), shorthands.n(-1)),
            ),
            builder.if_only(
                shorthands.lt(shorthands.get(builder.use("__labels"), label), shorthands.n(0)),
                shorthands.set_at(
                    builder.use("__labels"), label, builder.call_method(method_instructions, "label", builder.tuple())
                ),
            ),
            shorthands.get(builder.use("__labels"), label),
        )

    def handle(kind, owner, name, descriptor, is_interface):
        return builder.call(
            assembler_field("c_handle"),
            builder.module_builder.as_(
                builder.record(
                    entry("kind", kind),
                    entry("owner", owner),
                    entry("name", name),
                    entry("desc", descriptor),
                    entry("itf", is_interface),
                ),
                assembler_field("handle_args_type"),
            ),
        )

    def const_of(constant):
        """The asm constant of the `vconst` `c`."""
        constant_case = builder.use("__cc")
        return shorthands.match(
            constant,
            "__cc",
            [
                ("cls", builder.call(assembler_field("c_class"), builder.field(constant_case, "name"))),
                ("str", builder.call(assembler_field("c_string"), builder.field(constant_case, "v"))),
                (
                    "handle",
                    handle(
                        builder.field(constant_case, "kind"),
                        builder.field(constant_case, "owner"),
                        builder.field(constant_case, "name"),
                        builder.field(constant_case, "desc"),
                        builder.field(constant_case, "itf"),
                    ),
                ),
            ],
            None,
        )

    holder = builder.call_method(builder.field(builder.use("arg"), "holders"), "get", instruction_field("sym"))
    target_builder.function_implementation(
        builder,
        statements,
        "host_class_bytes",
        body(
            builder,
            builder.let("__spec", builder.field(builder.use("arg"), "spec")),
            builder.let(
                "__c",
                builder.call(
                    assembler_field("class_new"),
                    builder.record(
                        entry("name", builder.field(builder.use("__spec"), "name")),
                        entry("super_name", builder.field(builder.use("__spec"), "super_name")),
                        entry("interfaces", builder.field(builder.use("__spec"), "interfaces")),
                        entry("flags", builder.field(builder.use("__spec"), "flags")),
                        entry("major", shorthands.n(MAJOR)),
                        entry("supers", builder.field(builder.use("arg"), "supers")),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "permitted"),
                "__pm",
                builder.call_method(builder.use("__c"), "permitted", builder.use("__pm")),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "fields"),
                "__f",
                builder.call_method(
                    builder.use("__c"),
                    "field",
                    builder.record(
                        entry("name", builder.field(builder.use("__f"), "name")),
                        entry("desc", builder.field(builder.use("__f"), "desc")),
                        entry("flags", builder.field(builder.use("__f"), "flags")),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "methods"),
                "__m",
                builder.sequence(
                    builder.let(
                        "__mi",
                        builder.call_method(
                            builder.use("__c"),
                            "method",
                            builder.record(
                                entry("name", builder.field(builder.use("__m"), "name")),
                                entry("desc", builder.field(builder.use("__m"), "desc")),
                                entry("flags", builder.field(builder.use("__m"), "flags")),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("__m"), "throws"),
                        "__th",
                        builder.call_method(method_instructions, "throws", builder.use("__th")),
                    ),
                    builder.let("__labels", builder.list_new(shorthands.int)),
                    builder.foreach(
                        builder.field(builder.use("__m"), "insns"),
                        "__in",
                        shorthands.match(
                            instruction,
                            "__x",
                            [
                                ("op", builder.call_method(method_instructions, "op", instruction_field("opcode"))),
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
                                    builder.call_method(method_instructions, "push_int", instruction_field("v")),
                                ),
                                (
                                    "push_long",
                                    builder.call_method(method_instructions, "push_long", instruction_field("v")),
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
                                    "push_str",
                                    builder.call_method(method_instructions, "push_string", instruction_field("v")),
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
                                            instruction_field("desc"),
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
                                            instruction_field("desc"),
                                            instruction_field("itf"),
                                        ),
                                    ),
                                ),
                                (
                                    "call_fn",
                                    builder.call_method(
                                        method_instructions,
                                        "invoke",
                                        builder.tuple(
                                            shorthands.n(OP["invokestatic"]),
                                            holder,
                                            instruction_field("sym"),
                                            instruction_field("desc"),
                                            library.false(),
                                        ),
                                    ),
                                ),
                                (
                                    "push_fn",
                                    builder.call_method(
                                        method_instructions,
                                        "ldc",
                                        handle(
                                            shorthands.n(HANDLE_KINDS["invoke_static"]),
                                            holder,
                                            instruction_field("sym"),
                                            instruction_field("desc"),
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
                                            instruction_field("desc"),
                                            instruction_field("itf"),
                                        ),
                                    ),
                                ),
                                (
                                    "indy",
                                    builder.sequence(
                                        builder.let("__ia", builder.list_new(assembler_field("const_type"))),
                                        builder.foreach(
                                            instruction_field("args"),
                                            "__ic",
                                            target_builder.push(
                                                builder, builder.use("__ia"), const_of(builder.use("__ic"))
                                            ),
                                        ),
                                        builder.call_method(
                                            method_instructions,
                                            "indy",
                                            builder.module_builder.as_(
                                                builder.record(
                                                    entry("name", instruction_field("name")),
                                                    entry("desc", instruction_field("desc")),
                                                    entry("handle", const_of(instruction_field("handle"))),
                                                    entry("args", builder.use("__ia")),
                                                ),
                                                assembler_field("indy_args_type"),
                                            ),
                                        ),
                                    ),
                                ),
                                (
                                    "type_op",
                                    builder.call_method(
                                        method_instructions,
                                        "type_op",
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
                                ("line", builder.call_method(method_instructions, "line", instruction_field("n"))),
                            ],
                            None,
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.module_builder.try_catch_finally(
                    builder.eresult_ok(bytes_type, builder.call_method(builder.use("__c"), "bytes", builder.tuple())),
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
        builder.lower(builder.use("vinsn_t")),
        shorthands.local("aload", shorthands.n(0)),
        shorthands.invoke("invokespecial", super_name, builder.string("<init>"), builder.string("()V")),
        shorthands.opcode("return"),
    )


def constructor_instructions(builder, shorthands, xx_, symbol, super_name, names, types):
    """The instructions of a class's canonical constructor `<init>(tys...)V`: the superclass's `<init>()V`, then each
    parameter (the locals from 1, by width) stored into the field of its name."""
    return builder.module_builder.labeled(
        "__ci",
        builder.sequence(
            builder.let(
                "__cis",
                builder.list_new(
                    builder.lower(builder.use("vinsn_t")),
                    shorthands.local("aload", shorthands.n(0)),
                    shorthands.invoke("invokespecial", super_name, builder.string("<init>"), builder.string("()V")),
                ),
            ),
            builder.let("__cslot", builder.record(entry("v", shorthands.n(1)))),
            target_builder.zip_lists(
                builder,
                names,
                types,
                "__cn",
                "__ct",
                eval_type(builder),
                builder.sequence(
                    target_builder.push(builder, builder.use("__cis"), shorthands.local("aload", shorthands.n(0))),
                    target_builder.push(
                        builder,
                        builder.use("__cis"),
                        shorthands.symbolic_instruction(
                            "local",
                            opcode=host_call_record(
                                builder, "host_load_opcode", entry("xx", xx_), entry("ty", builder.use("__ct"))
                            ),
                            index=builder.field(builder.use("__cslot"), "v"),
                        ),
                    ),
                    target_builder.push(
                        builder,
                        builder.use("__cis"),
                        shorthands.field(
                            "putfield", symbol, builder.use("__cn"), descriptor_of(builder, xx_, builder.use("__ct"))
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__cslot"), "v"),
                        shorthands.add(
                            builder.field(builder.use("__cslot"), "v"), width_of(builder, xx_, builder.use("__ct"))
                        ),
                    ),
                ),
            ),
            target_builder.push(builder, builder.use("__cis"), shorthands.opcode("return")),
            builder.module_builder.return_to("__ci", builder.use("__cis")),
        ),
    )


def constructor_descriptor(builder, descriptors):
    """`(descs...)V`."""
    return builder.module_builder.labeled(
        "__cd",
        builder.sequence(
            builder.let(
                "__cds",
                builder.record(entry("v", builder.module_builder.as_(builder.string("("), string_type(builder)))),
            ),
            builder.foreach(
                descriptors,
                "__d",
                builder.module_builder.set(
                    builder.field(builder.use("__cds"), "v"),
                    builder.concatenate(builder.field(builder.use("__cds"), "v"), builder.use("__d")),
                ),
            ),
            builder.module_builder.return_to(
                "__cd", builder.concatenate(builder.field(builder.use("__cds"), "v"), builder.string(")V"))
            ),
        ),
    )


def pool_constant(shorthands, tag, **fields):
    """A `vconst` value (in a body): a pool constant of an `indy` site."""
    return shorthands.L.union_value(
        "vconst", tag, shorthands.L.make("vc_" + tag, *[entry(key, value) for key, value in fields.items()])
    )


def is_throwable(builder, xx_, type_):
    """Whether `typ` may be an exception type: a class type (`host_class`: the verifier checks it is a Throwable) or
    a declared exception (a record class extending `java/lang/Exception`)."""
    return target_builder.or_bool(
        builder,
        has_aspect(builder, xx_, type_, "vobj_m"),
        target_builder.and_bool(
            builder,
            has_aspect(builder, xx_, type_, "vrec_m"),
            builder.equal(aspect_call(builder, xx_, type_, "vrec_m", "super_name"), builder.string(EXCEPTION)),
        ),
    )


def unit_of(builder, shorthands, symbol, kind, specification, needs, loc_):
    """A `vunit` named `sym` (a class name, a function's symbol, or a jar's symbol) whose spec is `spec`: a `vclass`
    value for the kind `cls`, a `vmethod` value (the function's static method) for the kind `fn`, a `vt_jar` object as
    an `eval.value` for the kind `jar`; `needs` its vneeds, its assembly errors reported at `loc_`."""
    field = {"cls": "cls", "fn": "method", "jar": "jar"}[kind]
    return construct(
        builder,
        "vunit",
        entry("sym", symbol),
        entry(
            "spec",
            shorthands.L.union_value("vunitspec", kind, shorthands.L.make("vus_" + kind, entry(field, specification))),
        ),
        entry("needs", target_builder.object_value(builder, "vneeds", needs)),
        entry("loc", loc_),
    )


def use_unit_option(builder, module, unit_option):
    """The statement recording the unit `unit_opt` (an option: a host type declared by hand has none, one imported
    from a jar carries the jar's) on the builder `mod`."""
    return builder.match_of(
        unit_option,
        "__uo",
        None,
        entry(
            "some", builder.sequence(builder.let("__uou", builder.call_method(module, "use_unit", builder.use("__uo"))))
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
            "vt_fn",
            entry("parameters", parameters),
            entry("ret", return_type),
            entry("throws", throws),
            entry(
                "mdesc",
                host_call_record(
                    builder,
                    "host_function_descriptor",
                    entry("xx", xx_),
                    entry("parameters", parameters),
                    entry("ret", return_type),
                ),
            ),
        ),
        eval_type(builder),
    )


def empty_needs(builder):
    return needs_of(builder, builder.list_new(lowered_object_type(builder, "vdepuse")))


def needs_of(builder, uses):
    """A `vneeds` with no units and the dependency uses `uses` (an implementation class: its methods)."""
    return construct(
        builder,
        "vneeds",
        entry("id", target_builder.fresh_unique(builder)),
        entry("funcs", builder.list_new(lowered_object_type(builder, "vunit"))),
        entry("tunits", builder.list_new(lowered_object_type(builder, "vunit"))),
        entry("uses", uses),
    )


def _needs_gather(builder, library, shorthands, statements):
    """`gather{seen, ns, units}` on `vneeds`: these needs and, transitively, every needs reachable through the units'
    needs and the used cells' units, once each (`seen` by id); the units met in `units`, each once (by symbol): the
    builder's own function units, the type classes it uses (with their needs: an implementation's methods), and the
    units of the dependencies it uses. Fails with every dependency used but never implemented, or with the errors of
    a body that failed to compile (kept on its cell)."""

    def push_errors(errors):
        return builder.foreach(errors, "__error", builder.push(builder.use("__gc"), builder.use("__error")))

    def gather_into(needs):
        return builder.match_eresult(
            builder.call_method(needs, "gather", builder.use("arg")),
            "__g",
            builder.sequence(),
            push_errors(builder.use("__g")),
        )

    def take_unit(unit):
        """The unit `u` into `units` unless one of its symbol is there."""
        return builder.sequence(
            builder.let("__duplicate", builder.record(entry("v", target_builder.bool_false(builder)))),
            builder.foreach(
                argument(builder, "units"),
                "__u1",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("__u1"), "sym", builder.tuple()),
                        builder.call_method(unit, "sym", builder.tuple()),
                    ),
                    builder.module_builder.set(builder.field(builder.use("__duplicate"), "v"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__duplicate"), "v")),
                target_builder.push(builder, argument(builder, "units"), unit),
            ),
        )

    method(
        builder,
        statements,
        "vneeds",
        "gather",
        builder.record(
            entry("seen", builder.list_type(target_builder.unique_type(builder))),
            entry("needs_met", builder.list_type(object_type(builder, "vneeds"))),
            entry("units", builder.list_type(object_type(builder, "vunit"))),
        ),
        target_builder.empty_eresult_type(builder),
        body(
            builder,
            builder.let("hit", builder.record(entry("v", target_builder.bool_false(builder)))),
            builder.foreach(
                argument(builder, "seen"),
                "s0",
                builder.if_only(
                    builder.equal(builder.use("s0"), inner_field(builder, "id")),
                    builder.module_builder.set(builder.field(builder.use("hit"), "v"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("hit"), "v"),
                return_method(builder, builder.eresult_ok(builder.tuple(), builder.tuple())),
            ),
            target_builder.push(builder, argument(builder, "seen"), inner_field(builder, "id")),
            target_builder.push(builder, argument(builder, "needs_met"), outer(builder)),
            target_builder.gather_let(builder, "__gc"),
            builder.foreach(
                inner_field(builder, "funcs"),
                "u0",
                builder.sequence(
                    builder.let(
                        "un",
                        target_builder.value_object(
                            builder, "vneeds", builder.call_method(builder.use("u0"), "needs", builder.tuple())
                        ),
                    ),
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("un"), "id", builder.tuple()), inner_field(builder, "id")
                        ),
                        take_unit(builder.use("u0")),
                    ),
                    gather_into(builder.use("un")),
                ),
            ),
            builder.foreach(
                inner_field(builder, "tunits"),
                "t0",
                builder.sequence(
                    take_unit(builder.use("t0")),
                    gather_into(
                        target_builder.value_object(
                            builder, "vneeds", builder.call_method(builder.use("t0"), "needs", builder.tuple())
                        )
                    ),
                ),
            ),
            builder.foreach(
                inner_field(builder, "uses"),
                "c0",
                builder.sequence(
                    builder.let("cell", builder.call_method(builder.use("c0"), "cell", builder.tuple())),
                    builder.match_of(
                        builder.call_method(builder.use("cell"), "unit", builder.tuple()),
                        "uv",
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
                                    builder.call_method(builder.use("c0"), "loc", builder.tuple()),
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
                                    "vneeds",
                                    builder.call_method(
                                        target_builder.value_object(builder, "vunit", builder.use("uv")),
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
                "__gc",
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
