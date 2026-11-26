"""jvm_class_file.atz: the JVM class file format (JVMS chapter 4) as a themodel.atz model and inarybay.atz schemas on
the dynamic target, read and written byte for byte (docs/java-target.md).

The model (`model`, its dynamic graph `graph`, `types` the target type of each declared type by name, `variants` the
variant handles by `<Union>_<variant>`): `ClassFile {minor, major, constant_pool: list(ConstantPoolEntry), access_flags,
this_class, super_class, interfaces: list(ushort), fields: list(Member), methods: list(Member), attributes:
list(Attribute)}`, `Member {access_flags, name_index, descriptor_index, attributes}`, `Attribute {name_index, info:
bytes}`, `ConstantPoolEntry` a union by tag (`Utf8 (bytes)`, `Integer (int)`, `Float (bits: uint)`, `Long (long)`,
`Double (bits: ulong)`, `Class`, `String`, `MethodType`, `Module`, `Package` (an index), `Fieldref`, `Methodref`,
`InterfaceMethodref {class_index, name_and_type_index}`, `NameAndType {name_index, descriptor_index}`, `MethodHandle
{reference_kind, reference_index}`, `Dynamic`, `InvokeDynamic {bootstrap_method_attr_index, name_and_type_index}`); the
attribute bodies (`AttributeCode`, `StackMapTable` with `Frame` and `VerificationType`, `BootstrapMethods`,
`Exceptions`, `LineNumberTable`, `LocalVariableTable`, `LocalVariableTypeTable`, `SourceFile`, `ConstantValue`,
`Signature`, `InnerClasses`, `EnclosingMethod`, `NestHost`, `NestMembers`, `PermittedSubclasses`, `MethodParameters`,
`AttributeRecord`); and `Instruction`, a union with a variant per mnemonic (opcodes.py) whose payload is the operand
value (`bipush (byte)`, `iload (ubyte)`, `goto (short)`, `getstatic (ushort)`, `newarray (ubyte)`, the array type code,
`invokedynamic (ushort)` ...) or record (`InstructionIinc`, `InstructionInvokeInterface {index, count}`,
`InstructionMultiANewArray`, `InstructionTableSwitch {padding, default, low, high, offsets}`, `InstructionLookupSwitch
{padding, default, pairs: list(LookupPair)}`, `wide (InstructionWide)`, a union of the widened mnemonics, `iinc`
carrying `InstructionWideIinc`). The zero bytes of `invokeinterface` and `invokedynamic` are constants of the schema, as
the magic is. `StackMapTable`'s `Frame` has a variant per exact tag (247 to 255) and `same_frame (FrameSame {frame_type,
stack})` for 0 to 127 (the stack item present for 64 to 127); a reserved tag (128 to 246) is a codec error.

Not modeled (decoded as `Other`, their bytes kept): the annotation attributes (`RuntimeVisibleAnnotations`,
`RuntimeInvisibleAnnotations`, the `Parameter` and `Type` forms, `AnnotationDefault`), the module attributes (`Module`,
`ModulePackages`, `ModuleMainClass`), `Synthetic`, `Deprecated`, `SourceDebugExtension` and any attribute of another
name.

The codec `codec` (inarybay_dynamic.atz) has these top level scopes, by prefix, each read with
`inarybay_dynamic.read((codec, prefix, bytes))` and written with `inarybay_dynamic.write((codec, prefix, value))`:
- `class`: a whole class file (the constant pool count counts slots, a `Long` or `Double` two: the pool is a custom node
  looping over the entry scope of its own codec, `constant_pool_codec`, prefix `constant_pool_entry`);
- an attribute body per attribute name (`Code`, `StackMapTable`, `BootstrapMethods`, `Exceptions`, `LineNumberTable`,
  `LocalVariableTable`, `LocalVariableTypeTable`, `SourceFile`, `ConstantValue`, `Signature`, `InnerClasses`,
  `EnclosingMethod`, `NestHost`, `NestMembers`, `PermittedSubclasses`, `MethodParameters`, `Record`) over an
  `Attribute`'s `info` bytes, and `attribute_decode((pool, attribute))` -> `attribute_body` (a union of them, `Other
  {name_index, info}` for any other name) / `attribute_encode((pool, body))` -> `Attribute` converting by the name found
  in the pool (`attribute_name_index((pool, name))` finds a name's `Utf8` entry, which must exist); the two are inverses
  on every body;
- `instructions`: a `Code` attribute's bytecode as `list(Instruction)`; `tableswitch` and `lookupswitch` pad to 4 bytes
  from the start of the code: the code is decoded on its own, so the custom `padding` node reads the padding by the
  stream position and the `padding` field holds the count (0 to 3); writing emits that many zero bytes, so an assembler
  sets `padding` from the instruction's offset (`(4 - (offset + 1) % 4) % 4`), which it knows as it resolves branches.

Text: constant pool strings are Modified UTF-8: `mutf8_encode(str)` -> bytes, `mutf8_decode(bytes)` -> str (a malformed
sequence, a lone surrogate among them, panics: the class file is corrupt). `utf8_at((pool, index))` -> the text of a
`Utf8` entry (indexes count slots from 1, as the file does; another kind of entry panics)."""

from ..source_builder import entry
from ..model import inarybay_mirror, inarybay, inarybay_dynamic, themodel, themodel_dynamic
from ..model.inarybay_shorthands import Library
from ..model.inarybay_functions import Functions
from ..model.inarybay_mirror import Mirror
from ..target_builder import body, integer_constant, return_method, set_function, unsigned_bytes
from . import opcodes

FILE = "jvm_class_file.atz"
QUALIFIER = "jvm_class_file"

ATTRIBUTES = [
    "Code",
    "StackMapTable",
    "BootstrapMethods",
    "Exceptions",
    "LineNumberTable",
    "LocalVariableTable",
    "LocalVariableTypeTable",
    "SourceFile",
    "ConstantValue",
    "Signature",
    "InnerClasses",
    "EnclosingMethod",
    "NestHost",
    "NestMembers",
    "PermittedSubclasses",
    "MethodParameters",
    "Record",
]
# attribute name -> the model struct of its body
ATTRIBUTE_TYPES = {name: name for name in ATTRIBUTES}
ATTRIBUTE_TYPES["Code"] = "AttributeCode"
ATTRIBUTE_TYPES["Record"] = "AttributeRecord"

CONSTANT_POOL_TAGS = [
    ("Utf8", 1),
    ("Integer", 3),
    ("Float", 4),
    ("Long", 5),
    ("Double", 6),
    ("Class", 7),
    ("String", 8),
    ("Fieldref", 9),
    ("Methodref", 10),
    ("InterfaceMethodref", 11),
    ("NameAndType", 12),
    ("MethodHandle", 15),
    ("MethodType", 16),
    ("Dynamic", 17),
    ("InvokeDynamic", 18),
    ("Module", 19),
    ("Package", 20),
]
REFERENCE_TAGS = ["Fieldref", "Methodref", "InterfaceMethodref"]
INDEX_TAGS = ["Class", "String", "MethodType", "Module", "Package"]
VERIFICATION_TYPES = ["Top", "Integer", "Float", "Double", "Long", "Null", "UninitializedThis"]


def counted(mirror, scope, identifier, count_bytes):
    """A `dynamic_array` whose count is a big endian int of `count_bytes` bytes read first: (node, element scope)."""
    count = mirror.unsigned_integer(scope, f"{identifier}_count", count_bytes)
    array, element = scope.serial().dynamic_array(identifier)
    mirror.connect(count, array.len())
    return array, element


def u16_list(mirror, scope, identifier):
    """A u16 count then that many u16 values: the port of the list."""
    array, element = counted(mirror, scope, identifier, 2)
    element.rust_root(mirror.unsigned_integer(element, f"{identifier}_item", 2))
    return array.output()


def attributes(mirror, scope, identifier):
    """A u16 count of `Attribute`s (name index, u32 length, the bytes): the port of the list."""
    array, element = counted(mirror, scope, identifier, 2)
    object_node = element.object(f"{identifier}_object", "Attribute")
    element.rust_root(object_node.output())
    mirror.connect(mirror.unsigned_integer(element, f"{identifier}_name", 2), object_node.field("name_index"))
    length = mirror.unsigned_integer(element, f"{identifier}_length", 4)
    info = element.serial().dynamic_bytes(f"{identifier}_info")
    mirror.connect(length, info.len())
    mirror.connect(info.output(), object_node.field("info"))
    return array.output()


def struct_list(mirror, scope, identifier, type_name, specs, count_bytes=2):
    """A counted list of structs of unsigned int fields: the port of the list."""
    array, element = counted(mirror, scope, identifier, count_bytes)
    object_node = element.object(f"{identifier}_object", type_name)
    element.rust_root(object_node.output())
    mirror.integer_fields(element, object_node, specs, identifier)
    return array.output()


# --- schema `constant_pool`: one constant pool entry ---


def constant_pool_entry(mirror):
    scope = mirror.scope("constant_pool_entry", prefix="constant_pool_entry")
    tag = mirror.unsigned_integer(scope, "tag", 1)
    enum_node = scope.serial().enum_("entry", "ConstantPoolEntry")
    mirror.connect(tag, enum_node.tag())
    scope.rust_root(enum_node.output())
    for name, value in CONSTANT_POOL_TAGS:
        variant = enum_node.variant("variant_" + name, name, value)
        if name == "Utf8":
            length = mirror.unsigned_integer(variant, "utf8_length", 2)
            bytes_node = variant.serial().dynamic_bytes("utf8_bytes")
            mirror.connect(length, bytes_node.len())
            variant.rust_root(bytes_node.output())
        elif name == "Integer":
            variant.rust_root(mirror.signed_integer(variant, "int_value", 4))
        elif name == "Float":
            variant.rust_root(mirror.unsigned_integer(variant, "float_bits", 4))
        elif name == "Long":
            variant.rust_root(mirror.signed_integer(variant, "long_value", 8))
        elif name == "Double":
            variant.rust_root(mirror.unsigned_integer(variant, "double_bits", 8))
        elif name in INDEX_TAGS:
            variant.rust_root(mirror.unsigned_integer(variant, name.lower() + "_index", 2))
        elif name in REFERENCE_TAGS:
            object_node = variant.object(name.lower() + "_object", "MemberReference")
            variant.rust_root(object_node.output())
            mirror.integer_fields(variant, object_node, [("class_index", 2), ("name_and_type_index", 2)], name.lower())
        elif name == "NameAndType":
            object_node = variant.object("name_and_type_object", "NameAndType")
            variant.rust_root(object_node.output())
            mirror.integer_fields(variant, object_node, [("name_index", 2), ("descriptor_index", 2)], "name_and_type")
        elif name == "MethodHandle":
            object_node = variant.object("method_handle_object", "MethodHandle")
            variant.rust_root(object_node.output())
            mirror.integer_fields(
                variant, object_node, [("reference_kind", 1), ("reference_index", 2)], "method_handle"
            )
        else:
            object_node = variant.object(name.lower() + "_object", "DynamicReference")
            variant.rust_root(object_node.output())
            mirror.integer_fields(
                variant, object_node, [("bootstrap_method_attr_index", 2), ("name_and_type_index", 2)], name.lower()
            )


# --- schema `file`: the class file, the attribute bodies, the instructions ---


def class_file(mirror):
    scope = mirror.scope("class", prefix="class")
    object_node_root = scope.object("object", "ClassFile")
    scope.rust_root(object_node_root.output())
    magic = mirror.unsigned_integer(scope, "magic", 4)
    scope.const_("magic_check", magic, 0xCAFEBABE)
    mirror.integer_fields(scope, object_node_root, [("minor", 2), ("major", 2)], "version")
    count = mirror.unsigned_integer(scope, "constant_pool_count", 2)
    pool = scope.serial().custom("constant_pool", "Vec<ConstantPoolEntry>", "constant_pool_read", "constant_pool_write")
    mirror.connect(count, pool.input("count"))
    mirror.connect(pool.output(), object_node_root.field("constant_pool"))
    mirror.integer_fields(
        scope, object_node_root, [("access_flags", 2), ("this_class", 2), ("super_class", 2)], "class"
    )
    mirror.connect(u16_list(mirror, scope, "interfaces"), object_node_root.field("interfaces"))
    for identifier in ["fields", "methods"]:
        array, element = counted(mirror, scope, identifier, 2)
        object_node = element.object(f"{identifier}_object", "Member")
        element.rust_root(object_node.output())
        mirror.integer_fields(
            element, object_node, [("access_flags", 2), ("name_index", 2), ("descriptor_index", 2)], identifier
        )
        mirror.connect(attributes(mirror, element, f"{identifier}_attributes"), object_node.field("attributes"))
        mirror.connect(array.output(), object_node_root.field(identifier))
    mirror.connect(attributes(mirror, scope, "attributes"), object_node_root.field("attributes"))


def _verification_type(mirror, scope, identifier):
    """A `VerificationType`: the port of the union."""
    tag = mirror.unsigned_integer(scope, f"{identifier}_tag", 1)
    enum_node = scope.serial().enum_(identifier, "VerificationType")
    mirror.connect(tag, enum_node.tag())
    for tag_value, name in enumerate(VERIFICATION_TYPES):
        enum_node.variant_unit(name, tag_value)
    variant = enum_node.variant(f"{identifier}_object", "Object", 7)
    variant.rust_root(mirror.unsigned_integer(variant, f"{identifier}_cpool_index", 2))
    variant = enum_node.variant(f"{identifier}_uninitialized", "Uninitialized", 8)
    variant.rust_root(mirror.unsigned_integer(variant, f"{identifier}_offset", 2))
    return enum_node.output()


def _verification_type_list(mirror, scope, identifier):
    array, element = counted(mirror, scope, identifier, 2)
    element.rust_root(_verification_type(mirror, element, f"{identifier}_item"))
    return array.output()


def stack_map_table(mirror):
    scope = mirror.scope("StackMapTable", prefix="StackMapTable")
    object_node_root = scope.object("stack_map_table_object", "StackMapTable")
    scope.rust_root(object_node_root.output())
    array, element = counted(mirror, scope, "entries", 2)
    tag = mirror.unsigned_integer(element, "frame_type", 1)
    enum_node = element.serial().enum_("frame", "Frame")
    mirror.connect(tag, enum_node.tag())
    element.rust_root(enum_node.output())
    variant = enum_node.variant("frame_same_one_stack_extended", "same_locals_1_stack_item_frame_extended", 247)
    object_node = variant.object("same_one_stack_extended_object", "FrameOneStack")
    variant.rust_root(object_node.output())
    mirror.integer_fields(variant, object_node, [("offset_delta", 2)], "same_one_stack_extended")
    mirror.connect(_verification_type(mirror, variant, "same_one_stack_extended_stack"), object_node.field("stack"))
    for count in [3, 2, 1]:
        variant = enum_node.variant(f"frame_chop_{count}", f"chop_frame_{count}", 251 - count)
        variant.rust_root(mirror.unsigned_integer(variant, f"chop_{count}_offset_delta", 2))
    variant = enum_node.variant("frame_same_extended", "same_frame_extended", 251)
    variant.rust_root(mirror.unsigned_integer(variant, "same_extended_offset_delta", 2))
    for count in [1, 2, 3]:
        variant = enum_node.variant(f"frame_append_{count}", f"append_frame_{count}", 251 + count)
        object_node = variant.object(f"append_{count}_object", "FrameAppend")
        variant.rust_root(object_node.output())
        mirror.integer_fields(variant, object_node, [("offset_delta", 2)], f"append_{count}")
        locals_array, local_element = variant.serial().fixed_array(f"append_{count}_locals", count)
        local_element.rust_root(_verification_type(mirror, local_element, f"append_{count}_local"))
        mirror.connect(locals_array.output(), object_node.field("locals"))
    variant = enum_node.variant("frame_full", "full_frame", 255)
    object_node = variant.object("full_object", "FrameFull")
    variant.rust_root(object_node.output())
    mirror.integer_fields(variant, object_node, [("offset_delta", 2)], "full")
    mirror.connect(_verification_type_list(mirror, variant, "full_locals"), object_node.field("locals"))
    mirror.connect(_verification_type_list(mirror, variant, "full_stack"), object_node.field("stack"))
    # 0 to 63: same_frame; 64 to 127: same_locals_1_stack_item_frame, one verification type follows; 128 to 246 are
    # reserved
    other, tag_port = enum_node.default("frame_same", "same_frame")
    object_node = other.object("same_object", "FrameSame")
    other.rust_root(object_node.output())
    mirror.connect(tag_port.output(), object_node.field("frame_type"))
    reserved = other.check("same_tag_check", "frame_tag_check")
    mirror.connect(tag_port.output(), reserved.context("frame_type"))
    has_stack = other.derive("same_has_stack", "bool", "frame_has_stack")
    mirror.connect(tag_port.output(), has_stack.context("frame_type"))
    option, option_element = other.serial().option("same_stack")
    mirror.connect(has_stack.output(), option.present())
    option_element.rust_root(_verification_type(mirror, option_element, "same_stack_item"))
    mirror.connect(option.output(), object_node.field("stack"))
    mirror.connect(array.output(), object_node_root.field("entries"))


def code_attribute(mirror):
    scope = mirror.scope("Code", prefix="Code")
    object_node_root = scope.object("code_object", "AttributeCode")
    scope.rust_root(object_node_root.output())
    mirror.integer_fields(scope, object_node_root, [("max_stack", 2), ("max_locals", 2)], "code")
    length = mirror.unsigned_integer(scope, "code_length", 4)
    code = scope.serial().dynamic_bytes("code")
    mirror.connect(length, code.len())
    mirror.connect(code.output(), object_node_root.field("code"))
    mirror.connect(
        struct_list(
            mirror,
            scope,
            "exception_table",
            "ExceptionEntry",
            [("start_pc", 2), ("end_pc", 2), ("handler_pc", 2), ("catch_type", 2)],
        ),
        object_node_root.field("exception_table"),
    )
    mirror.connect(attributes(mirror, scope, "code_attributes"), object_node_root.field("attributes"))


def simple_attributes(mirror):
    """The attribute bodies that are ints and lists of ints or of flat structs."""

    def one(name, type_name, build):
        scope = mirror.scope(name, prefix=name)
        object_node_root = scope.object(name.lower() + "_object", type_name)
        scope.rust_root(object_node_root.output())
        build(scope, object_node_root)

    one(
        "SourceFile",
        "SourceFile",
        lambda scope, object_node: mirror.integer_fields(scope, object_node, [("sourcefile_index", 2)], "source_file"),
    )
    one(
        "ConstantValue",
        "ConstantValue",
        lambda scope, object_node: mirror.integer_fields(
            scope, object_node, [("constantvalue_index", 2)], "constant_value"
        ),
    )
    one(
        "Signature",
        "Signature",
        lambda scope, object_node: mirror.integer_fields(scope, object_node, [("signature_index", 2)], "signature"),
    )
    one(
        "NestHost",
        "NestHost",
        lambda scope, object_node: mirror.integer_fields(scope, object_node, [("host_class_index", 2)], "nest_host"),
    )
    one(
        "NestMembers",
        "NestMembers",
        lambda scope, object_node: mirror.connect(
            u16_list(mirror, scope, "nest_classes"), object_node.field("classes")
        ),
    )
    one(
        "PermittedSubclasses",
        "PermittedSubclasses",
        lambda scope, object_node: mirror.connect(
            u16_list(mirror, scope, "permitted_classes"), object_node.field("classes")
        ),
    )
    one(
        "Exceptions",
        "Exceptions",
        lambda scope, object_node: mirror.connect(
            u16_list(mirror, scope, "exception_index_table"), object_node.field("exceptions")
        ),
    )
    one(
        "EnclosingMethod",
        "EnclosingMethod",
        lambda scope, object_node: mirror.integer_fields(
            scope, object_node, [("class_index", 2), ("method_index", 2)], "enclosing_method"
        ),
    )
    one(
        "LineNumberTable",
        "LineNumberTable",
        lambda scope, object_node: mirror.connect(
            struct_list(mirror, scope, "line_number_table", "LineNumber", [("start_pc", 2), ("line_number", 2)]),
            object_node.field("lines"),
        ),
    )
    local_variable_fields = [("start_pc", 2), ("length", 2), ("name_index", 2), ("descriptor_index", 2), ("index", 2)]
    one(
        "LocalVariableTable",
        "LocalVariableTable",
        lambda scope, object_node: mirror.connect(
            struct_list(mirror, scope, "local_variable_table", "LocalVariable", local_variable_fields),
            object_node.field("entries"),
        ),
    )
    local_variable_type_fields = [
        ("start_pc", 2),
        ("length", 2),
        ("name_index", 2),
        ("signature_index", 2),
        ("index", 2),
    ]
    one(
        "LocalVariableTypeTable",
        "LocalVariableTypeTable",
        lambda scope, object_node: mirror.connect(
            struct_list(mirror, scope, "local_variable_type_table", "LocalVariableType", local_variable_type_fields),
            object_node.field("entries"),
        ),
    )
    inner_class_fields = [
        ("inner_class_info_index", 2),
        ("outer_class_info_index", 2),
        ("inner_name_index", 2),
        ("inner_class_access_flags", 2),
    ]
    one(
        "InnerClasses",
        "InnerClasses",
        lambda scope, object_node: mirror.connect(
            struct_list(mirror, scope, "inner_classes", "InnerClass", inner_class_fields), object_node.field("classes")
        ),
    )
    one(
        "MethodParameters",
        "MethodParameters",
        lambda scope, object_node: mirror.connect(
            struct_list(mirror, scope, "parameters", "MethodParameter", [("name_index", 2), ("access_flags", 2)], 1),
            object_node.field("parameters"),
        ),
    )

    def bootstrap(scope, object_node):
        array, element = counted(mirror, scope, "bootstrap_methods", 2)
        bootstrap_object = element.object("bootstrap_object", "BootstrapMethod")
        element.rust_root(bootstrap_object.output())
        mirror.connect(
            mirror.unsigned_integer(element, "bootstrap_method_ref", 2), bootstrap_object.field("method_reference")
        )
        mirror.connect(u16_list(mirror, element, "bootstrap_arguments"), bootstrap_object.field("arguments"))
        mirror.connect(array.output(), object_node.field("methods"))

    one("BootstrapMethods", "BootstrapMethods", bootstrap)

    def record(scope, object_node):
        array, element = counted(mirror, scope, "components", 2)
        component_object = element.object("component_object", "RecordComponent")
        element.rust_root(component_object.output())
        mirror.integer_fields(element, component_object, [("name_index", 2), ("descriptor_index", 2)], "component")
        mirror.connect(attributes(mirror, element, "component_attributes"), component_object.field("attributes"))
        mirror.connect(array.output(), object_node.field("components"))

    one("Record", "AttributeRecord", record)


def instructions(mirror):
    scope = mirror.scope("instructions", prefix="instructions")
    array, element = scope.serial().remaining_array("instruction_list")
    opcode = mirror.unsigned_integer(element, "opcode", 1)
    enum_node = element.serial().enum_("instruction", "Instruction")
    mirror.connect(opcode, enum_node.tag())
    element.rust_root(enum_node.output())
    for name, opcode_value, shape in opcodes.OPCODES:
        if shape == opcodes.NONE:
            enum_node.variant_unit(name, opcode_value)
            continue
        variant = enum_node.variant("variant_" + name, name, opcode_value)
        if shape == opcodes.I8:
            variant.rust_root(mirror.signed_integer(variant, name + "_value", 1))
        elif shape == opcodes.I16:
            variant.rust_root(mirror.signed_integer(variant, name + "_value", 2))
        elif shape in (opcodes.U8_POOL_INDEX, opcodes.U8_LOCAL):
            variant.rust_root(mirror.unsigned_integer(variant, name + "_index", 1))
        elif shape == opcodes.NEWARRAY:
            variant.rust_root(mirror.unsigned_integer(variant, name + "_type", 1))
        elif shape == opcodes.U16_POOL_INDEX:
            variant.rust_root(mirror.unsigned_integer(variant, name + "_index", 2))
        elif shape == opcodes.BRANCH16:
            variant.rust_root(mirror.signed_integer(variant, name + "_offset", 2))
        elif shape == opcodes.BRANCH32:
            variant.rust_root(mirror.signed_integer(variant, name + "_offset", 4))
        elif shape == opcodes.IINC:
            object_node = variant.object("iinc_object", "InstructionIinc")
            variant.rust_root(object_node.output())
            mirror.integer_fields(variant, object_node, [("index", 1), ("const", 1, True)], "iinc")
        elif shape == opcodes.INVOKEINTERFACE:
            object_node = variant.object("invokeinterface_object", "InstructionInvokeInterface")
            variant.rust_root(object_node.output())
            mirror.integer_fields(variant, object_node, [("index", 2), ("count", 1)], "invokeinterface")
            variant.const_("invokeinterface_zero_check", mirror.unsigned_integer(variant, "invokeinterface_zero", 1), 0)
        elif shape == opcodes.INVOKEDYNAMIC:
            variant.rust_root(mirror.unsigned_integer(variant, name + "_index", 2))
            variant.const_("invokedynamic_zero_check", mirror.unsigned_integer(variant, "invokedynamic_zero", 2), 0)
        elif shape == opcodes.MULTIANEWARRAY:
            object_node = variant.object("multianewarray_object", "InstructionMultiANewArray")
            variant.rust_root(object_node.output())
            mirror.integer_fields(variant, object_node, [("index", 2), ("dimensions", 1)], "multianewarray")
        elif shape == opcodes.TABLESWITCH:
            object_node = variant.object("tableswitch_object", "InstructionTableSwitch")
            variant.rust_root(object_node.output())
            padding = variant.serial().custom("tableswitch_padding", "u8", "padding_read", "padding_write")
            mirror.connect(padding.output(), object_node.field("padding"))
            mirror.connect(mirror.signed_integer(variant, "tableswitch_default", 4), object_node.field("default"))
            low = mirror.signed_integer(variant, "tableswitch_low", 4)
            high = mirror.signed_integer(variant, "tableswitch_high", 4)
            mirror.connect(low, object_node.field("low"))
            mirror.connect(high, object_node.field("high"))
            length_node = variant.derive("tableswitch_length", "i32", "tableswitch_offset_count")
            mirror.connect(low, length_node.context("low"))
            mirror.connect(high, length_node.context("high"))
            offsets, offset_element = variant.serial().dynamic_array("tableswitch_offsets")
            mirror.connect(length_node.output(), offsets.len())
            offset_element.rust_root(mirror.signed_integer(offset_element, "tableswitch_offset", 4))
            mirror.connect(offsets.output(), object_node.field("offsets"))
        elif shape == opcodes.LOOKUPSWITCH:
            object_node = variant.object("lookupswitch_object", "InstructionLookupSwitch")
            variant.rust_root(object_node.output())
            padding = variant.serial().custom("lookupswitch_padding", "u8", "padding_read", "padding_write")
            mirror.connect(padding.output(), object_node.field("padding"))
            mirror.connect(mirror.signed_integer(variant, "lookupswitch_default", 4), object_node.field("default"))
            npairs = mirror.signed_integer(variant, "lookupswitch_npairs", 4)
            pairs, pair_element = variant.serial().dynamic_array("lookupswitch_pairs")
            mirror.connect(npairs, pairs.len())
            pair_object = pair_element.object("lookupswitch_pair_object", "LookupPair")
            pair_element.rust_root(pair_object.output())
            mirror.integer_fields(
                pair_element, pair_object, [("match", 4, True), ("offset", 4, True)], "lookupswitch_pair"
            )
            mirror.connect(pairs.output(), object_node.field("pairs"))
        elif shape == opcodes.WIDE:
            wide_opcode = mirror.unsigned_integer(variant, "wide_opcode", 1)
            wide_enum = variant.serial().enum_("wide_instruction", "InstructionWide")
            mirror.connect(wide_opcode, wide_enum.tag())
            variant.rust_root(wide_enum.output())
            for wide_name, wide_opcode_value in opcodes.WIDE_OPCODES:
                wide_variant = wide_enum.variant("wide_" + wide_name, wide_name, wide_opcode_value)
                if wide_name == "iinc":
                    wide_object = wide_variant.object("wide_iinc_object", "InstructionWideIinc")
                    wide_variant.rust_root(wide_object.output())
                    mirror.integer_fields(wide_variant, wide_object, [("index", 2), ("const", 2, True)], "wide_iinc")
                else:
                    wide_variant.rust_root(mirror.unsigned_integer(wide_variant, "wide_" + wide_name + "_index", 2))
        else:
            raise AssertionError(shape)
    scope.rust_root(array.output())


def file_schema(mirror):
    class_file(mirror)
    code_attribute(mirror)
    stack_map_table(mirror)
    simple_attributes(mirror)
    instructions(mirror)


# --- the module ---


def functions(builder, mirror):
    """The custom nodes' functions (`Functions`): the pool loop (over `constant_pool_codec`, built before these
    bodies), the switch padding, the table switch length, the frame's stack presence and its reserved tags."""
    functions_ = Functions(builder, QUALIFIER)
    library = Library(builder, QUALIFIER, "jvm_class_file")
    ubyte, ushort = library.ubyte_type(), builder.module_builder.builtin("types", "ushort")
    ubyte_constant = lambda value: integer_constant(builder, value, library.ubyte_type)  # noqa: E731
    int_type = library.int_type()
    reader_type = builder.field(builder.use("inarybay_dynamic"), "reader", "type")
    writer_type = builder.field(builder.use("inarybay_dynamic"), "writer", "type")
    entry_type = builder.call_method(builder.use("graph"), "type", mirror.handle("ConstantPoolEntry"))
    entries_type = builder.list_type(entry_type)
    argument = lambda *path: builder.field(builder.use("arg"), *path)  # noqa: E731
    pool_entry_reader = builder.lower(
        builder.call_method(builder.use("constant_pool_codec"), "reader", builder.string("constant_pool_entry"))
    )
    pool_entry_writer = builder.lower(
        builder.call_method(builder.use("constant_pool_codec"), "writer", builder.string("constant_pool_entry"))
    )
    weight = lambda entry: builder.module_builder.match_of(  # noqa: E731
        entry,
        builder.string("__payload"),
        [(builder.string("Long"), builder.int_of(2)), (builder.string("Double"), builder.int_of(2))],
        builder.int_of(1),
    )
    functions_.function(
        "constant_pool_read",
        [entry("reader", reader_type), entry("inputs", ushort), entry("context", builder.tuple())],
        entries_type,
        builder.sequence(
            builder.let("__entries", builder.list_new(builder.lower(entry_type))),
            builder.let("__count", builder.call_method(argument("inputs"), "wrap", int_type)),
            builder.let("__i", builder.int_of(1)),
            library.while_(
                "__pool_loop",
                builder.module_builder.operator_lt(builder.use("__i"), builder.use("__count")),
                builder.let("__entry", builder.call(pool_entry_reader, argument("reader"))),
                builder.push(builder.use("__entries"), builder.use("__entry")),
                builder.module_builder.set(
                    builder.use("__i"),
                    builder.module_builder.operator_add(builder.use("__i"), weight(builder.use("__entry"))),
                ),
            ),
            builder.return_(builder.use("__entries")),
        ),
    )
    functions_.function(
        "constant_pool_write",
        [entry("writer", writer_type), entry("value", entries_type), entry("context", builder.tuple())],
        ushort,
        builder.sequence(
            builder.let("__slots", builder.int_of(1)),
            builder.foreach(
                argument("value"),
                "__entry",
                builder.sequence(
                    builder.call(pool_entry_writer, builder.tuple(argument("writer"), builder.use("__entry"))),
                    builder.module_builder.set(
                        builder.use("__slots"),
                        builder.module_builder.operator_add(builder.use("__slots"), weight(builder.use("__entry"))),
                    ),
                ),
            ),
            builder.return_(builder.call_method(builder.use("__slots"), "wrap", ushort)),
        ),
    )
    padding_of = lambda pos: builder.module_builder.operator_mod(  # noqa: E731
        builder.module_builder.operator_sub(
            builder.int_of(4), builder.module_builder.operator_mod(pos, builder.int_of(4))
        ),
        builder.int_of(4),
    )
    functions_.function(
        "padding_read",
        [entry("reader", reader_type), entry("inputs", builder.tuple()), entry("context", builder.tuple())],
        ubyte,
        body(
            builder,
            builder.let("__padding", padding_of(builder.call_method_no_argument(argument("reader"), "position"))),
            builder.match_of(
                builder.call_method(argument("reader"), "read", builder.use("__padding")),
                "__got",
                None,
                entry("some", builder.sequence()),
                entry("none", functions_.throw("the code ends inside a switch's padding")),
            ),
            return_method(builder, builder.call_method(builder.use("__padding"), "wrap", ubyte)),
        ),
    )
    functions_.function(
        "padding_write",
        [entry("writer", writer_type), entry("value", ubyte), entry("context", builder.tuple())],
        None,
        builder.sequence(
            builder.let("__zeros", builder.list_new(ubyte)),
            library.for_range(
                "__zero_loop",
                "__i",
                builder.call_method(argument("value"), "wrap", int_type),
                builder.push(builder.use("__zeros"), ubyte_constant(0)),
            ),
            builder.call_method(argument("writer"), "write", builder.use("__zeros")),
        ),
    )
    functions_.function(
        "tableswitch_offset_count",
        [entry("context", builder.tuple(int_type, int_type))],
        int_type,
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_add(
                    builder.module_builder.operator_sub(
                        builder.module_builder.field(argument("context"), builder.number(1)),
                        builder.module_builder.field(argument("context"), builder.number(0)),
                    ),
                    builder.int_of(1),
                )
            )
        ),
    )
    functions_.function(
        "frame_has_stack",
        [entry("context", ubyte)],
        library.bool_type(),
        builder.sequence(
            builder.return_(
                library.and_(
                    builder.module_builder.operator_ge(argument("context"), ubyte_constant(64)),
                    builder.module_builder.operator_le(argument("context"), ubyte_constant(127)),
                )
            )
        ),
    )
    functions_.function(
        "frame_tag_check",
        [entry("inputs", ubyte)],
        None,
        builder.sequence(
            builder.if_only(
                library.and_(
                    builder.module_builder.operator_ge(argument("inputs"), ubyte_constant(128)),
                    builder.module_builder.operator_le(argument("inputs"), ubyte_constant(246)),
                ),
                functions_.throw("a StackMapTable frame has a reserved tag"),
            )
        ),
    )
    return functions_


def _modified_utf8(builder, out, library):
    """`mutf8_encode(str)` -> list(ubyte) and `mutf8_decode(list(ubyte))` -> str. Modified UTF-8 differs from UTF-8
    in two ways: NUL is the two bytes C0 80, and a supplementary character (four UTF-8 bytes) is its UTF-16
    surrogate pair, each surrogate as three bytes. Both are written over the string's UTF-8 bytes."""
    ubyte, byte_type = library.ubyte_type(), builder.module_builder.types_byte()
    int_type = library.int_type()
    int_constant = lambda value: integer_constant(builder, value, library.int_type)  # noqa: E731

    def byte_at(list_, index):
        return builder.call_method(builder.call_method(list_, "get", index), "wrap", int_type)

    def push_ubyte(list_, value):
        return builder.push(list_, builder.call_method(value, "wrap", ubyte))

    set_function(
        builder,
        out,
        QUALIFIER,
        "mutf8_encode",
        library.string_type(),
        library.ubytes_type(),
        builder.sequence(
            builder.let(
                "__utf8",
                unsigned_bytes(
                    builder,
                    builder.call(
                        builder.eval_builtin("bytes_to_list"),
                        builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                    ),
                ),
            ),
            builder.let("__bytes", builder.list_new(ubyte)),
            builder.let("__i", int_constant(0)),
            builder.let("__length", builder.field(builder.use("__utf8"), "len")),
            library.while_(
                "__encode_loop",
                builder.module_builder.operator_lt(builder.use("__i"), builder.use("__length")),
                builder.let("__byte", byte_at(builder.use("__utf8"), builder.use("__i"))),
                builder.if_else(
                    builder.equal(builder.use("__byte"), int_constant(0)),
                    builder.sequence(
                        push_ubyte(builder.use("__bytes"), int_constant(0xC0)),
                        push_ubyte(builder.use("__bytes"), int_constant(0x80)),
                        builder.increment(builder.use("__i")),
                    ),
                    builder.if_else(
                        builder.module_builder.operator_ge(builder.use("__byte"), int_constant(0xF0)),
                        builder.sequence(
                            # a code point above U+FFFF: its two surrogates
                            builder.let(
                                "__code_point",
                                builder.module_builder.operator_or(
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                builder.use("__byte"), int_constant(0x07)
                                            ),
                                            int_constant(18),
                                        ),
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                byte_at(
                                                    builder.use("__utf8"),
                                                    builder.module_builder.operator_add(
                                                        builder.use("__i"), int_constant(1)
                                                    ),
                                                ),
                                                int_constant(0x3F),
                                            ),
                                            int_constant(12),
                                        ),
                                    ),
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                byte_at(
                                                    builder.use("__utf8"),
                                                    builder.module_builder.operator_add(
                                                        builder.use("__i"), int_constant(2)
                                                    ),
                                                ),
                                                int_constant(0x3F),
                                            ),
                                            int_constant(6),
                                        ),
                                        builder.module_builder.operator_and(
                                            byte_at(
                                                builder.use("__utf8"),
                                                builder.module_builder.operator_add(
                                                    builder.use("__i"), int_constant(3)
                                                ),
                                            ),
                                            int_constant(0x3F),
                                        ),
                                    ),
                                ),
                            ),
                            builder.let(
                                "__supplementary",
                                builder.module_builder.operator_sub(builder.use("__code_point"), int_constant(0x10000)),
                            ),
                            builder.let(
                                "__high",
                                builder.module_builder.operator_add(
                                    int_constant(0xD800),
                                    builder.module_builder.operator_shr(
                                        builder.use("__supplementary"), int_constant(10)
                                    ),
                                ),
                            ),
                            builder.let(
                                "__low",
                                builder.module_builder.operator_add(
                                    int_constant(0xDC00),
                                    builder.module_builder.operator_and(
                                        builder.use("__supplementary"), int_constant(0x3FF)
                                    ),
                                ),
                            ),
                            *[
                                statement
                                for variable in ["__high", "__low"]
                                for statement in [
                                    push_ubyte(
                                        builder.use("__bytes"),
                                        builder.module_builder.operator_or(
                                            int_constant(0xE0),
                                            builder.module_builder.operator_shr(
                                                builder.use(variable), int_constant(12)
                                            ),
                                        ),
                                    ),
                                    push_ubyte(
                                        builder.use("__bytes"),
                                        builder.module_builder.operator_or(
                                            int_constant(0x80),
                                            builder.module_builder.operator_and(
                                                builder.module_builder.operator_shr(
                                                    builder.use(variable), int_constant(6)
                                                ),
                                                int_constant(0x3F),
                                            ),
                                        ),
                                    ),
                                    push_ubyte(
                                        builder.use("__bytes"),
                                        builder.module_builder.operator_or(
                                            int_constant(0x80),
                                            builder.module_builder.operator_and(
                                                builder.use(variable), int_constant(0x3F)
                                            ),
                                        ),
                                    ),
                                ]
                            ],
                            builder.module_builder.set(
                                builder.use("__i"),
                                builder.module_builder.operator_add(builder.use("__i"), int_constant(4)),
                            ),
                        ),
                        builder.sequence(
                            push_ubyte(builder.use("__bytes"), builder.use("__byte")),
                            builder.increment(builder.use("__i")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__bytes")),
        ),
    )
    set_function(
        builder,
        out,
        QUALIFIER,
        "mutf8_decode",
        library.ubytes_type(),
        library.string_type(),
        builder.sequence(
            builder.let("__bytes", builder.list_new(byte_type)),
            builder.let("__i", int_constant(0)),
            builder.let("__length", builder.field(builder.use("arg"), "len")),
            library.while_(
                "__decode_loop",
                builder.module_builder.operator_lt(builder.use("__i"), builder.use("__length")),
                builder.let("__byte", byte_at(builder.use("arg"), builder.use("__i"))),
                builder.if_else(
                    library.and_(
                        builder.equal(builder.use("__byte"), int_constant(0xC0)),
                        library.and_(
                            builder.module_builder.operator_lt(
                                builder.module_builder.operator_add(builder.use("__i"), int_constant(1)),
                                builder.use("__length"),
                            ),
                            builder.equal(
                                byte_at(
                                    builder.use("arg"),
                                    builder.module_builder.operator_add(builder.use("__i"), int_constant(1)),
                                ),
                                int_constant(0x80),
                            ),
                        ),
                    ),
                    builder.sequence(
                        builder.push(builder.use("__bytes"), builder.call_method(int_constant(0), "wrap", byte_type)),
                        builder.module_builder.set(
                            builder.use("__i"), builder.module_builder.operator_add(builder.use("__i"), int_constant(2))
                        ),
                    ),
                    builder.if_else(
                        # ED A0..BF: the lead bytes of a surrogate (ED 80..9F is an ordinary U+D000..U+D7FF)
                        library.and_(
                            builder.equal(builder.use("__byte"), int_constant(0xED)),
                            library.and_(
                                builder.module_builder.operator_lt(
                                    builder.module_builder.operator_add(builder.use("__i"), int_constant(1)),
                                    builder.use("__length"),
                                ),
                                builder.equal(
                                    builder.module_builder.operator_and(
                                        byte_at(
                                            builder.use("arg"),
                                            builder.module_builder.operator_add(builder.use("__i"), int_constant(1)),
                                        ),
                                        int_constant(0xE0),
                                    ),
                                    int_constant(0xA0),
                                ),
                            ),
                        ),
                        builder.if_else(
                            # a high surrogate (ED A0..AF) followed by a low one (ED B0..BF)
                            library.and_(
                                builder.module_builder.operator_lt(
                                    builder.module_builder.operator_add(builder.use("__i"), int_constant(5)),
                                    builder.use("__length"),
                                ),
                                library.and_(
                                    builder.equal(
                                        builder.module_builder.operator_and(
                                            byte_at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(
                                                    builder.use("__i"), int_constant(1)
                                                ),
                                            ),
                                            int_constant(0xF0),
                                        ),
                                        int_constant(0xA0),
                                    ),
                                    library.and_(
                                        builder.equal(
                                            byte_at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(
                                                    builder.use("__i"), int_constant(3)
                                                ),
                                            ),
                                            int_constant(0xED),
                                        ),
                                        builder.equal(
                                            builder.module_builder.operator_and(
                                                byte_at(
                                                    builder.use("arg"),
                                                    builder.module_builder.operator_add(
                                                        builder.use("__i"), int_constant(4)
                                                    ),
                                                ),
                                                int_constant(0xF0),
                                            ),
                                            int_constant(0xB0),
                                        ),
                                    ),
                                ),
                            ),
                            builder.sequence(
                                # the code point, as four UTF-8 bytes
                                builder.let(
                                    "__high",
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                byte_at(
                                                    builder.use("arg"),
                                                    builder.module_builder.operator_add(
                                                        builder.use("__i"), int_constant(1)
                                                    ),
                                                ),
                                                int_constant(0x0F),
                                            ),
                                            int_constant(6),
                                        ),
                                        builder.module_builder.operator_and(
                                            byte_at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(
                                                    builder.use("__i"), int_constant(2)
                                                ),
                                            ),
                                            int_constant(0x3F),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "__low",
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                byte_at(
                                                    builder.use("arg"),
                                                    builder.module_builder.operator_add(
                                                        builder.use("__i"), int_constant(4)
                                                    ),
                                                ),
                                                int_constant(0x0F),
                                            ),
                                            int_constant(6),
                                        ),
                                        builder.module_builder.operator_and(
                                            byte_at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(
                                                    builder.use("__i"), int_constant(5)
                                                ),
                                            ),
                                            int_constant(0x3F),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "__code_point",
                                    builder.module_builder.operator_add(
                                        int_constant(0x10000),
                                        builder.module_builder.operator_or(
                                            builder.module_builder.operator_shl(
                                                builder.use("__high"), int_constant(10)
                                            ),
                                            builder.use("__low"),
                                        ),
                                    ),
                                ),
                                builder.push(
                                    builder.use("__bytes"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            int_constant(0xF0),
                                            builder.module_builder.operator_shr(
                                                builder.use("__code_point"), int_constant(18)
                                            ),
                                        ),
                                        "wrap",
                                        byte_type,
                                    ),
                                ),
                                builder.push(
                                    builder.use("__bytes"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            int_constant(0x80),
                                            builder.module_builder.operator_and(
                                                builder.module_builder.operator_shr(
                                                    builder.use("__code_point"), int_constant(12)
                                                ),
                                                int_constant(0x3F),
                                            ),
                                        ),
                                        "wrap",
                                        byte_type,
                                    ),
                                ),
                                builder.push(
                                    builder.use("__bytes"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            int_constant(0x80),
                                            builder.module_builder.operator_and(
                                                builder.module_builder.operator_shr(
                                                    builder.use("__code_point"), int_constant(6)
                                                ),
                                                int_constant(0x3F),
                                            ),
                                        ),
                                        "wrap",
                                        byte_type,
                                    ),
                                ),
                                builder.push(
                                    builder.use("__bytes"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            int_constant(0x80),
                                            builder.module_builder.operator_and(
                                                builder.use("__code_point"), int_constant(0x3F)
                                            ),
                                        ),
                                        "wrap",
                                        byte_type,
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.use("__i"),
                                    builder.module_builder.operator_add(builder.use("__i"), int_constant(6)),
                                ),
                            ),
                            library.panic(builder.string("a constant pool string has a lone surrogate")),
                        ),
                        builder.sequence(
                            builder.push(
                                builder.use("__bytes"), builder.call_method(builder.use("__byte"), "wrap", byte_type)
                            ),
                            builder.increment(builder.use("__i")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__bytes")),
                    "__string",
                    None,
                    entry("some", builder.use("__string")),
                    entry("none", library.panic(builder.string("a constant pool string is not Modified UTF-8"))),
                )
            ),
        ),
    )


def _pool_functions(builder, out, library, mirror):
    """`utf8_at((pool, index))` and `attribute_name_index((pool, name))`."""
    entry_type = builder.call_method(builder.use("graph"), "type", mirror.handle("ConstantPoolEntry"))
    entries_type = builder.list_type(entry_type)
    int_type, ushort = library.int_type(), builder.module_builder.builtin("types", "ushort")
    # the entry at a slot index: a Long or Double takes two slots
    set_function(
        builder,
        out,
        QUALIFIER,
        "entry_at",
        builder.tuple(entries_type, int_type),
        entry_type,
        body(
            builder,
            builder.let("__slot", builder.int_of(1)),
            builder.foreach(
                library.argument_element(0),
                "__entry",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("__slot"), library.argument_element(1)),
                        return_method(builder, builder.use("__entry")),
                    ),
                    builder.module_builder.set(
                        builder.use("__slot"),
                        builder.module_builder.operator_add(
                            builder.use("__slot"),
                            builder.module_builder.match_of(
                                builder.use("__entry"),
                                builder.string("__payload"),
                                [
                                    (builder.string("Long"), builder.int_of(2)),
                                    (builder.string("Double"), builder.int_of(2)),
                                ],
                                builder.int_of(1),
                            ),
                        ),
                    ),
                ),
            ),
            library.panic(
                builder.string("no constant pool entry at index "), builder.to_string(library.argument_element(1))
            ),
        ),
    )
    set_function(
        builder,
        out,
        QUALIFIER,
        "utf8_at",
        builder.tuple(entries_type, ushort),
        library.string_type(),
        builder.sequence(
            builder.return_(
                builder.module_builder.match_of(
                    library.call(
                        "entry_at",
                        library.argument_element(0),
                        builder.call_method(library.argument_element(1), "wrap", int_type),
                    ),
                    builder.string("__utf8_bytes"),
                    [(builder.string("Utf8"), library.call("mutf8_decode", builder.use("__utf8_bytes")))],
                    library.panic(
                        builder.string("the constant pool entry "),
                        builder.to_string(library.argument_element(1)),
                        builder.string(" is not a Utf8"),
                    ),
                )
            )
        ),
    )
    set_function(
        builder,
        out,
        QUALIFIER,
        "attribute_name_index",
        builder.tuple(entries_type, library.string_type()),
        ushort,
        body(
            builder,
            builder.let("__slot", builder.int_of(1)),
            builder.foreach(
                library.argument_element(0),
                "__entry",
                builder.sequence(
                    builder.module_builder.match_of(
                        builder.use("__entry"),
                        builder.string("__utf8_bytes"),
                        [
                            (
                                builder.string("Utf8"),
                                builder.if_only(
                                    builder.equal(
                                        library.call("mutf8_decode", builder.use("__utf8_bytes")),
                                        library.argument_element(1),
                                    ),
                                    return_method(builder, builder.call_method(builder.use("__slot"), "wrap", ushort)),
                                ),
                            ),
                            (builder.string("Long"), builder.increment(builder.use("__slot"))),
                            (builder.string("Double"), builder.increment(builder.use("__slot"))),
                        ],
                        builder.sequence(),
                    ),
                    builder.increment(builder.use("__slot")),
                ),
            ),
            library.panic(builder.string("the constant pool has no Utf8 entry "), library.argument_element(1)),
        ),
    )


def _attribute_functions(builder, out, library, mirror):
    """`attribute_decode((pool, attribute))` -> the attribute body and `attribute_encode((pool, body))` -> Attribute,
    over the codec."""
    type_of = lambda name: builder.call_method(builder.use("graph"), "type", mirror.handle(name))  # noqa: E731
    pool_type = builder.list_type(type_of("ConstantPoolEntry"))
    attribute_type = type_of("Attribute")
    body_type = library.union_type("attribute_body")
    codec = builder.lower(builder.use("codec"))

    def read(prefix, bytes_):
        return builder.call(
            builder.lower(builder.field(builder.use("inarybay_dynamic"), "read")),
            builder.tuple(codec, builder.string(prefix), bytes_),
        )

    def write(prefix, value):
        return builder.call(
            builder.lower(builder.field(builder.use("inarybay_dynamic"), "write")),
            builder.tuple(codec, builder.string(prefix), value),
        )

    info = builder.field(library.argument_element(1), "info")
    error_type = builder.field(builder.use("inarybay_dynamic"), "error", "type")
    decoded = library.union_value(
        "attribute_body",
        "Other",
        builder.module_builder.as_(
            builder.record(
                entry("name_index", builder.field(library.argument_element(1), "name_index")), entry("info", info)
            ),
            library.body_record_type("body_Other"),
        ),
    )
    for name in reversed(ATTRIBUTES):
        decoded = builder.if_else(
            builder.equal(builder.use("__name"), builder.string(name)),
            library.union_value(
                "attribute_body",
                name,
                builder.module_builder.as_(
                    builder.record(entry("value", read(name, info))), library.body_record_type("body_" + name)
                ),
            ),
            decoded,
        )
    set_function(
        builder,
        out,
        QUALIFIER,
        "attribute_decode",
        builder.tuple(pool_type, attribute_type),
        body_type,
        builder.sequence(
            builder.let(
                "__name",
                library.call(
                    "utf8_at", library.argument_element(0), builder.field(library.argument_element(1), "name_index")
                ),
            ),
            builder.return_(decoded),
        ),
        error_type,
    )
    encode_arms = [
        (
            builder.string(name),
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "name_index",
                        library.call("attribute_name_index", library.argument_element(0), builder.string(name)),
                    ),
                    entry("info", write(name, builder.field(builder.use("__body"), "value"))),
                ),
                builder.lower(attribute_type),
            ),
        )
        for name in ATTRIBUTES
    ]
    encode_arms.append(
        (
            builder.string("Other"),
            builder.module_builder.as_(
                builder.record(
                    entry("name_index", builder.field(builder.use("__body"), "name_index")),
                    entry("info", builder.field(builder.use("__body"), "info")),
                ),
                builder.lower(attribute_type),
            ),
        )
    )
    set_function(
        builder,
        out,
        QUALIFIER,
        "attribute_encode",
        builder.tuple(pool_type, body_type),
        attribute_type,
        builder.sequence(
            builder.return_(
                builder.module_builder.match_of(
                    library.argument_element(1), builder.string("__body"), encode_arms, None
                )
            )
        ),
        error_type,
    )


def _codec_functions(builder, out, library, mirror):
    """`read_class(bytes)` -> ClassFile, `write_class(class_file)` -> bytes, `read_instructions(bytes)` ->
    list(Instruction), `write_instructions(instructions)` -> bytes; each throws the codec's error type."""
    type_of = lambda name: builder.call_method(builder.use("graph"), "type", mirror.handle(name))  # noqa: E731
    error_type = builder.field(builder.use("inarybay_dynamic"), "error", "type")
    codec = builder.lower(builder.use("codec"))

    def read(prefix):
        return builder.call(
            builder.lower(builder.field(builder.use("inarybay_dynamic"), "read")),
            builder.tuple(codec, builder.string(prefix), builder.use("arg")),
        )

    def write(prefix):
        return builder.call(
            builder.lower(builder.field(builder.use("inarybay_dynamic"), "write")),
            builder.tuple(codec, builder.string(prefix), builder.use("arg")),
        )

    bytes_type = library.ubytes_type()
    for name, argument_type, return_type, body_ in [
        ("read_class", bytes_type, type_of("ClassFile"), read("class")),
        ("write_class", type_of("ClassFile"), bytes_type, write("class")),
        ("read_instructions", bytes_type, builder.list_type(type_of("Instruction")), read("instructions")),
        ("write_instructions", builder.list_type(type_of("Instruction")), bytes_type, write("instructions")),
    ]:
        set_function(
            builder,
            out,
            QUALIFIER,
            name,
            argument_type,
            return_type,
            builder.sequence(builder.return_(body_)),
            error_type,
        )


CODEC_FUNCTIONS = ["read_class", "write_class", "read_instructions", "write_instructions"]
ATTRIBUTE_BODY_FUNCTIONS = ["entry_at", "utf8_at", "attribute_name_index", "attribute_decode", "attribute_encode"]


def module(builder):
    top = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    library = Library(builder, QUALIFIER, "jvm_class_file")
    function_names = [
        "constant_pool_read",
        "constant_pool_write",
        "padding_read",
        "padding_write",
        "tableswitch_offset_count",
        "frame_has_stack",
        "frame_tag_check",
    ]
    mirror = Mirror(
        builder, "class_file", {name: builder.use("function_" + name) for name in function_names}, big_endian=True
    )
    head, schemas = inarybay_mirror.run_multi(mirror, [("constant_pool", constant_pool_entry), ("file", file_schema)])
    top += head
    top.append(
        builder.let(
            "graph",
            builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use("class_file_model")),
        )
    )
    top += schemas["constant_pool"]
    top.append(
        builder.let(
            "constant_pool_codec",
            builder.call(
                builder.field(builder.use("inarybay_dynamic"), "build"),
                builder.record(
                    entry("schema", builder.use("class_file_constant_pool_schema")),
                    entry("graph", builder.use("graph")),
                ),
            ),
        )
    )
    # the custom nodes' functions and the helpers: all declared, then implemented (bodies lower the pool codec)
    functions_ = functions(builder, mirror)
    top += functions_.statements
    _modified_utf8(builder, top, library)
    top.append(builder.finish(builder.use("definer")))
    top += schemas["file"]
    top.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("inarybay_dynamic"), "build"),
                builder.record(
                    entry("schema", builder.use("class_file_file_schema")), entry("graph", builder.use("graph"))
                ),
            ),
        )
    )
    # the attribute body union and the functions over the codec: a second set
    top.append(builder.let("second_definer", builder.define()))
    # Library binds `definer`: the second set is `definer` to these statements, made in a block of their own
    block = [builder.let("definer", builder.use("second_definer"))]
    library.union(block, "attribute_body")
    for name in ATTRIBUTES:
        library.record(block, "body_" + name)
        library.implement(
            block,
            "body_" + name,
            entry("value", builder.call_method(builder.use("graph"), "type", mirror.handle(ATTRIBUTE_TYPES[name]))),
        )
        library.variant(block, "attribute_body", name, "body_" + name)
    library.record(block, "body_Other")
    library.implement(
        block,
        "body_Other",
        entry("name_index", builder.module_builder.builtin("types", "ushort")),
        entry("info", library.ubytes_type()),
    )
    library.variant(block, "attribute_body", "Other", "body_Other")
    _pool_functions(builder, block, library, mirror)
    _attribute_functions(builder, block, library, mirror)
    _codec_functions(builder, block, library, mirror)
    block.append(builder.finish(builder.use("definer")))
    block.append(
        builder.return_(
            builder.record(
                entry("attribute_body_type", library.union_type("attribute_body")),
                *[entry("body_" + name, builder.use("body_" + name + "_record")) for name in ATTRIBUTES + ["Other"]],
                *[
                    entry("attribute_body_variant_" + name, builder.use("attribute_body_variant_" + name))
                    for name in ATTRIBUTES + ["Other"]
                ],
                *[entry(name, builder.use(name)) for name in ATTRIBUTE_BODY_FUNCTIONS + CODEC_FUNCTIONS],
            )
        )
    )
    top.append(builder.let("attribute_module", builder.sequence(*block)))
    types = [
        entry(name, builder.call_method(builder.use("graph"), "type", mirror.handle(name)))
        for name in list(mirror.records) + list(mirror.unions)
    ]
    constructors = [
        entry(
            f"{union}_{variant_name}",
            builder.call_method(
                builder.use("graph"), "constructor", builder.use(f"class_file_variant_{union}_{variant_name}")
            ),
        )
        for union, variants in mirror.unions.items()
        for variant_name, _ in variants
    ]
    top.append(
        builder.return_(
            builder.record(
                entry("types", builder.record(*types)),
                entry("constructors", builder.record(*constructors)),
                entry("error_type", builder.field(builder.use("inarybay_dynamic"), "error", "type")),
                entry("attribute_names", builder.string_list(*[builder.string(name) for name in ATTRIBUTES])),
                entry("mutf8_encode", builder.use("mutf8_encode")),
                entry("mutf8_decode", builder.use("mutf8_decode")),
                *[entry(name, builder.field(builder.use("attribute_module"), name)) for name in CODEC_FUNCTIONS],
                entry(
                    "attribute",
                    builder.record(
                        entry("body_type", builder.field(builder.use("attribute_module"), "attribute_body_type")),
                        *[
                            entry(name, builder.field(builder.use("attribute_module"), name))
                            for name in ATTRIBUTE_BODY_FUNCTIONS
                        ],
                        entry(
                            "bodies",
                            builder.record(
                                *[
                                    entry(
                                        name,
                                        builder.record(
                                            entry(
                                                "type",
                                                builder.field(builder.use("attribute_module"), "body_" + name, "type"),
                                            ),
                                            entry(
                                                "variant",
                                                builder.field(
                                                    builder.use("attribute_module"), "attribute_body_variant_" + name
                                                ),
                                            ),
                                        ),
                                    )
                                    for name in ATTRIBUTES + ["Other"]
                                ]
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    return top
