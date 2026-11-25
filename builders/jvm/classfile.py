"""jvm_classfile.atz: the JVM class file format (JVMS chapter 4) as a themodel.atz model and inarybay.atz schemas on
the dynamic target, read and written byte for byte (docs/java-target.md).

The model (`model`, its dynamic graph `g`, `types` the target type of each declared type by name, `variants` the
variant handles by `<Union>_<variant>`): `ClassFile {minor, major, constant_pool: list(CpEntry), access_flags,
this_class, super_class, interfaces: list(ushort), fields: list(Member), methods: list(Member), attributes:
list(Attribute)}`, `Member {access_flags, name_index, descriptor_index, attributes}`, `Attribute {name_index,
info: bytes}`, `CpEntry` a union by tag (`Utf8 (bytes)`, `Integer (int)`, `Float (bits: uint)`, `Long (long)`,
`Double (bits: ulong)`, `Class`, `String`, `MethodType`, `Module`, `Package` (an index), `Fieldref`, `Methodref`,
`InterfaceMethodref {class_index, name_and_type_index}`, `NameAndType {name_index, descriptor_index}`,
`MethodHandle {reference_kind, reference_index}`, `Dynamic`, `InvokeDynamic {bootstrap_method_attr_index,
name_and_type_index}`); the attribute bodies (`AttrCode`, `StackMapTable` with `Frame` and `VerificationType`,
`BootstrapMethods`, `Exceptions`, `LineNumberTable`, `LocalVariableTable`, `LocalVariableTypeTable`, `SourceFile`,
`ConstantValue`, `Signature`, `InnerClasses`, `EnclosingMethod`, `NestHost`, `NestMembers`, `PermittedSubclasses`,
`MethodParameters`, `AttrRecord`); and `Insn`, a union with a variant per mnemonic (opcodes.py) whose payload is
the operand value (`bipush (byte)`, `iload (ubyte)`, `goto (short)`, `getstatic (ushort)`, `newarray (ubyte)`, the
array type code, `invokedynamic (ushort)` ...) or record (`InsnIinc`, `InsnInvokeInterface {index, count}`,
`InsnMultiANewArray`, `InsnTableSwitch {pad, default, low, high, offsets}`, `InsnLookupSwitch {pad, default, pairs:
list(LookupPair)}`, `wide (InsnWide)`, a union of the widened mnemonics, `iinc` carrying `InsnWideIinc`). The zero
bytes of `invokeinterface` and `invokedynamic` are constants of the schema, as the magic is. `StackMapTable`'s
`Frame` has a variant per exact tag (247 to 255) and `same_frame (FrameSame {frame_type, stack})` for 0 to 127 (the
stack item present for 64 to 127); a reserved tag (128 to 246) is a codec error.

Not modeled (decoded as `Other`, their bytes kept): the annotation attributes (`RuntimeVisibleAnnotations`,
`RuntimeInvisibleAnnotations`, the `Parameter` and `Type` forms, `AnnotationDefault`), the module attributes
(`Module`, `ModulePackages`, `ModuleMainClass`), `Synthetic`, `Deprecated`, `SourceDebugExtension` and any
attribute of another name.

The codec `codec` (inarybay_dynamic.atz) has these top level scopes, by prefix, each read with `ibd.read((codec,
prefix, bytes))` and written with `ibd.write((codec, prefix, value))`:
- `class`: a whole class file (the constant pool count counts slots, a `Long` or `Double` two: the pool is a custom
  node looping over the entry scope of its own codec, `cp_codec`, prefix `cp_entry`);
- an attribute body per attribute name (`Code`, `StackMapTable`, `BootstrapMethods`, `Exceptions`,
  `LineNumberTable`, `LocalVariableTable`, `LocalVariableTypeTable`, `SourceFile`, `ConstantValue`, `Signature`,
  `InnerClasses`, `EnclosingMethod`, `NestHost`, `NestMembers`, `PermittedSubclasses`, `MethodParameters`,
  `Record`) over an `Attribute`'s `info` bytes, and `attr_decode((pool, attribute))` -> `AttrBody` (a union of
  them, `Other {name_index, info}` for any other name) / `attr_encode((pool, body))` -> `Attribute` converting by
  the name found in the pool (`attr_name_index((pool, name))` finds a name's `Utf8` entry, which must exist); the
  two are inverses on every body;
- `insns`: a `Code` attribute's bytecode as `list(Insn)`; `tableswitch` and `lookupswitch` pad to 4 bytes from the
  start of the code: the code is decoded on its own, so the custom `pad` node reads the padding by the stream
  position and the `pad` field holds the count (0 to 3); writing emits that many zero bytes, so an assembler sets
  `pad` from the instruction's offset (`(4 - (offset + 1) % 4) % 4`), which it knows as it resolves branches.

Text: constant pool strings are Modified UTF-8: `mutf8_encode(str)` -> bytes, `mutf8_decode(bytes)` -> str (a malformed
sequence, a lone surrogate among them, panics: the class file is corrupt). `utf8_at((pool, index))` -> the text of a
`Utf8` entry
(indexes count slots from 1, as the file does; another kind of entry panics)."""

from ..source_builder import entry
from ..model import inarybay_mirror, inarybay, inarybay_dynamic, themodel, themodel_dynamic
from ..model.inarybay_shorthands import Library
from ..model.inarybay_functions import Functions
from ..model.inarybay_mirror import Mirror
from ..target_builder import body, integer_constant, return_method, set_function, unsigned_bytes
from . import opcodes

FILE = "jvm_classfile.atz"
QUAL = "jvm_classfile"

ATTRS = [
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
ATTR_TYPES = {name: name for name in ATTRS}
ATTR_TYPES["Code"] = "AttrCode"
ATTR_TYPES["Record"] = "AttrRecord"

CP_TAGS = [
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
REF_TAGS = ["Fieldref", "Methodref", "InterfaceMethodref"]
INDEX_TAGS = ["Class", "String", "MethodType", "Module", "Package"]
VTYPES = ["Top", "Integer", "Float", "Double", "Long", "Null", "UninitializedThis"]


def counted(m, scope, id_, count_bytes):
    """A `dynamic_array` whose count is a big endian int of `count_bytes` bytes read first: (node, element scope)."""
    n = m.uint(scope, f"{id_}_count", count_bytes)
    arr, el = scope.serial().dynamic_array(id_)
    m.connect(n, arr.len())
    return arr, el


def u16_list(m, scope, id_):
    """A u16 count then that many u16 values: the port of the list."""
    arr, el = counted(m, scope, id_, 2)
    el.rust_root(m.uint(el, f"{id_}_item", 2))
    return arr.output()


def attributes(m, scope, id_):
    """A u16 count of `Attribute`s (name index, u32 length, the bytes): the port of the list."""
    arr, el = counted(m, scope, id_, 2)
    o = el.object(f"{id_}_obj", "Attribute")
    el.rust_root(o.output())
    m.connect(m.uint(el, f"{id_}_name", 2), o.field("name_index"))
    ln = m.uint(el, f"{id_}_len", 4)
    info = el.serial().dynamic_bytes(f"{id_}_info")
    m.connect(ln, info.len())
    m.connect(info.output(), o.field("info"))
    return arr.output()


def struct_list(m, scope, id_, type_name, specs, count_bytes=2):
    """A counted list of structs of unsigned int fields: the port of the list."""
    arr, el = counted(m, scope, id_, count_bytes)
    o = el.object(f"{id_}_obj", type_name)
    el.rust_root(o.output())
    m.int_fields(el, o, specs, id_)
    return arr.output()


# --- schema `cp`: one constant pool entry ---


def cp_entry(m):
    scope = m.scope("cp_entry", prefix="cp_entry")
    tag = m.uint(scope, "tag", 1)
    en = scope.serial().enum_("entry", "CpEntry")
    m.connect(tag, en.tag())
    scope.rust_root(en.output())
    for name, value in CP_TAGS:
        v = en.variant("v_" + name, name, value)
        if name == "Utf8":
            ln = m.uint(v, "utf8_len", 2)
            b = v.serial().dynamic_bytes("utf8_bytes")
            m.connect(ln, b.len())
            v.rust_root(b.output())
        elif name == "Integer":
            v.rust_root(m.sint(v, "int_value", 4))
        elif name == "Float":
            v.rust_root(m.uint(v, "float_bits", 4))
        elif name == "Long":
            v.rust_root(m.sint(v, "long_value", 8))
        elif name == "Double":
            v.rust_root(m.uint(v, "double_bits", 8))
        elif name in INDEX_TAGS:
            v.rust_root(m.uint(v, name.lower() + "_index", 2))
        elif name in REF_TAGS:
            o = v.object(name.lower() + "_obj", "MemberRef")
            v.rust_root(o.output())
            m.int_fields(v, o, [("class_index", 2), ("name_and_type_index", 2)], name.lower())
        elif name == "NameAndType":
            o = v.object("nat_obj", "NameAndType")
            v.rust_root(o.output())
            m.int_fields(v, o, [("name_index", 2), ("descriptor_index", 2)], "nat")
        elif name == "MethodHandle":
            o = v.object("mh_obj", "MethodHandle")
            v.rust_root(o.output())
            m.int_fields(v, o, [("reference_kind", 1), ("reference_index", 2)], "mh")
        else:
            o = v.object(name.lower() + "_obj", "DynamicRef")
            v.rust_root(o.output())
            m.int_fields(v, o, [("bootstrap_method_attr_index", 2), ("name_and_type_index", 2)], name.lower())


# --- schema `file`: the class file, the attribute bodies, the instructions ---


def class_file(m):
    scope = m.scope("class", prefix="class")
    obj = scope.object("obj", "ClassFile")
    scope.rust_root(obj.output())
    magic = m.uint(scope, "magic", 4)
    scope.const_("magic_check", magic, 0xCAFEBABE)
    m.int_fields(scope, obj, [("minor", 2), ("major", 2)], "version")
    count = m.uint(scope, "cp_count", 2)
    pool = scope.serial().custom("constant_pool", "Vec<CpEntry>", "cp_read", "cp_write")
    m.connect(count, pool.input("count"))
    m.connect(pool.output(), obj.field("constant_pool"))
    m.int_fields(scope, obj, [("access_flags", 2), ("this_class", 2), ("super_class", 2)], "class")
    m.connect(u16_list(m, scope, "interfaces"), obj.field("interfaces"))
    for id_ in ["fields", "methods"]:
        arr, el = counted(m, scope, id_, 2)
        o = el.object(f"{id_}_obj", "Member")
        el.rust_root(o.output())
        m.int_fields(el, o, [("access_flags", 2), ("name_index", 2), ("descriptor_index", 2)], id_)
        m.connect(attributes(m, el, f"{id_}_attributes"), o.field("attributes"))
        m.connect(arr.output(), obj.field(id_))
    m.connect(attributes(m, scope, "attributes"), obj.field("attributes"))


def _vtype(m, scope, id_):
    """A `VerificationType`: the port of the union."""
    tag = m.uint(scope, f"{id_}_tag", 1)
    en = scope.serial().enum_(id_, "VerificationType")
    m.connect(tag, en.tag())
    for n, name in enumerate(VTYPES):
        en.variant_unit(name, n)
    v = en.variant(f"{id_}_object", "Object", 7)
    v.rust_root(m.uint(v, f"{id_}_cpool_index", 2))
    v = en.variant(f"{id_}_uninit", "Uninitialized", 8)
    v.rust_root(m.uint(v, f"{id_}_offset", 2))
    return en.output()


def _vtype_list(m, scope, id_):
    arr, el = counted(m, scope, id_, 2)
    el.rust_root(_vtype(m, el, f"{id_}_item"))
    return arr.output()


def stack_map_table(m):
    scope = m.scope("StackMapTable", prefix="StackMapTable")
    obj = scope.object("smt_obj", "StackMapTable")
    scope.rust_root(obj.output())
    arr, el = counted(m, scope, "entries", 2)
    tag = m.uint(el, "frame_type", 1)
    en = el.serial().enum_("frame", "Frame")
    m.connect(tag, en.tag())
    el.rust_root(en.output())
    v = en.variant("f_same1_ext", "same_locals_1_stack_item_frame_extended", 247)
    o = v.object("same1_ext_obj", "FrameOneStack")
    v.rust_root(o.output())
    m.int_fields(v, o, [("offset_delta", 2)], "same1_ext")
    m.connect(_vtype(m, v, "same1_ext_stack"), o.field("stack"))
    for k in [3, 2, 1]:
        v = en.variant(f"f_chop_{k}", f"chop_frame_{k}", 251 - k)
        v.rust_root(m.uint(v, f"chop_{k}_offset_delta", 2))
    v = en.variant("f_same_ext", "same_frame_extended", 251)
    v.rust_root(m.uint(v, "same_ext_offset_delta", 2))
    for k in [1, 2, 3]:
        v = en.variant(f"f_append_{k}", f"append_frame_{k}", 251 + k)
        o = v.object(f"append_{k}_obj", "FrameAppend")
        v.rust_root(o.output())
        m.int_fields(v, o, [("offset_delta", 2)], f"append_{k}")
        locals_, lel = v.serial().fixed_array(f"append_{k}_locals", k)
        lel.rust_root(_vtype(m, lel, f"append_{k}_local"))
        m.connect(locals_.output(), o.field("locals"))
    v = en.variant("f_full", "full_frame", 255)
    o = v.object("full_obj", "FrameFull")
    v.rust_root(o.output())
    m.int_fields(v, o, [("offset_delta", 2)], "full")
    m.connect(_vtype_list(m, v, "full_locals"), o.field("locals"))
    m.connect(_vtype_list(m, v, "full_stack"), o.field("stack"))
    # 0 to 63: same_frame; 64 to 127: same_locals_1_stack_item_frame, one verification type follows; 128 to 246 are
    # reserved
    other, tagp = en.default("f_same", "same_frame")
    o = other.object("same_obj", "FrameSame")
    other.rust_root(o.output())
    m.connect(tagp.output(), o.field("frame_type"))
    reserved = other.check("same_tag_check", "frame_tag_check")
    m.connect(tagp.output(), reserved.context("frame_type"))
    has_stack = other.derive("same_has_stack", "bool", "frame_has_stack")
    m.connect(tagp.output(), has_stack.context("frame_type"))
    opt, oel = other.serial().option("same_stack")
    m.connect(has_stack.output(), opt.present())
    oel.rust_root(_vtype(m, oel, "same_stack_item"))
    m.connect(opt.output(), o.field("stack"))
    m.connect(arr.output(), obj.field("entries"))


def code_attr(m):
    scope = m.scope("Code", prefix="Code")
    obj = scope.object("code_obj", "AttrCode")
    scope.rust_root(obj.output())
    m.int_fields(scope, obj, [("max_stack", 2), ("max_locals", 2)], "code")
    ln = m.uint(scope, "code_length", 4)
    code = scope.serial().dynamic_bytes("code")
    m.connect(ln, code.len())
    m.connect(code.output(), obj.field("code"))
    m.connect(
        struct_list(
            m,
            scope,
            "exception_table",
            "ExceptionEntry",
            [("start_pc", 2), ("end_pc", 2), ("handler_pc", 2), ("catch_type", 2)],
        ),
        obj.field("exception_table"),
    )
    m.connect(attributes(m, scope, "code_attributes"), obj.field("attributes"))


def simple_attrs(m):
    """The attribute bodies that are ints and lists of ints or of flat structs."""

    def one(name, type_name, build):
        scope = m.scope(name, prefix=name)
        obj = scope.object(name.lower() + "_obj", type_name)
        scope.rust_root(obj.output())
        build(scope, obj)

    one("SourceFile", "SourceFile", lambda sc, o: m.int_fields(sc, o, [("sourcefile_index", 2)], "sf"))
    one("ConstantValue", "ConstantValue", lambda sc, o: m.int_fields(sc, o, [("constantvalue_index", 2)], "cv"))
    one("Signature", "Signature", lambda sc, o: m.int_fields(sc, o, [("signature_index", 2)], "sig"))
    one("NestHost", "NestHost", lambda sc, o: m.int_fields(sc, o, [("host_class_index", 2)], "nh"))
    one("NestMembers", "NestMembers", lambda sc, o: m.connect(u16_list(m, sc, "nest_classes"), o.field("classes")))
    one(
        "PermittedSubclasses",
        "PermittedSubclasses",
        lambda sc, o: m.connect(u16_list(m, sc, "permitted_classes"), o.field("classes")),
    )
    one(
        "Exceptions",
        "Exceptions",
        lambda sc, o: m.connect(u16_list(m, sc, "exception_index_table"), o.field("exceptions")),
    )
    one(
        "EnclosingMethod",
        "EnclosingMethod",
        lambda sc, o: m.int_fields(sc, o, [("class_index", 2), ("method_index", 2)], "em"),
    )
    one(
        "LineNumberTable",
        "LineNumberTable",
        lambda sc, o: m.connect(
            struct_list(m, sc, "line_number_table", "LineNumber", [("start_pc", 2), ("line_number", 2)]),
            o.field("lines"),
        ),
    )
    lv = [("start_pc", 2), ("length", 2), ("name_index", 2), ("descriptor_index", 2), ("index", 2)]
    one(
        "LocalVariableTable",
        "LocalVariableTable",
        lambda sc, o: m.connect(struct_list(m, sc, "local_variable_table", "LocalVariable", lv), o.field("entries")),
    )
    lvt = [("start_pc", 2), ("length", 2), ("name_index", 2), ("signature_index", 2), ("index", 2)]
    one(
        "LocalVariableTypeTable",
        "LocalVariableTypeTable",
        lambda sc, o: m.connect(
            struct_list(m, sc, "local_variable_type_table", "LocalVariableType", lvt), o.field("entries")
        ),
    )
    ic = [
        ("inner_class_info_index", 2),
        ("outer_class_info_index", 2),
        ("inner_name_index", 2),
        ("inner_class_access_flags", 2),
    ]
    one(
        "InnerClasses",
        "InnerClasses",
        lambda sc, o: m.connect(struct_list(m, sc, "inner_classes", "InnerClass", ic), o.field("classes")),
    )
    one(
        "MethodParameters",
        "MethodParameters",
        lambda sc, o: m.connect(
            struct_list(m, sc, "parameters", "MethodParameter", [("name_index", 2), ("access_flags", 2)], 1),
            o.field("parameters"),
        ),
    )

    def bootstrap(sc, o):
        arr, el = counted(m, sc, "bootstrap_methods", 2)
        bo = el.object("bootstrap_obj", "BootstrapMethod")
        el.rust_root(bo.output())
        m.connect(m.uint(el, "bootstrap_method_ref", 2), bo.field("method_reference"))
        m.connect(u16_list(m, el, "bootstrap_arguments"), bo.field("arguments"))
        m.connect(arr.output(), o.field("methods"))

    one("BootstrapMethods", "BootstrapMethods", bootstrap)

    def record(sc, o):
        arr, el = counted(m, sc, "components", 2)
        co = el.object("component_obj", "RecordComponent")
        el.rust_root(co.output())
        m.int_fields(el, co, [("name_index", 2), ("descriptor_index", 2)], "component")
        m.connect(attributes(m, el, "component_attributes"), co.field("attributes"))
        m.connect(arr.output(), o.field("components"))

    one("Record", "AttrRecord", record)


def instructions(m):
    scope = m.scope("insns", prefix="insns")
    arr, el = scope.serial().remaining_array("insn_list")
    opcode = m.uint(el, "opcode", 1)
    en = el.serial().enum_("insn", "Insn")
    m.connect(opcode, en.tag())
    el.rust_root(en.output())
    for name, op, shape in opcodes.OPCODES:
        if shape == opcodes.NONE:
            en.variant_unit(name, op)
            continue
        v = en.variant("v_" + name, name, op)
        if shape == opcodes.I8:
            v.rust_root(m.sint(v, name + "_value", 1))
        elif shape == opcodes.I16:
            v.rust_root(m.sint(v, name + "_value", 2))
        elif shape in (opcodes.U8_CP, opcodes.U8_LOCAL):
            v.rust_root(m.uint(v, name + "_index", 1))
        elif shape == opcodes.NEWARRAY:
            v.rust_root(m.uint(v, name + "_type", 1))
        elif shape == opcodes.U16_CP:
            v.rust_root(m.uint(v, name + "_index", 2))
        elif shape == opcodes.BRANCH16:
            v.rust_root(m.sint(v, name + "_offset", 2))
        elif shape == opcodes.BRANCH32:
            v.rust_root(m.sint(v, name + "_offset", 4))
        elif shape == opcodes.IINC:
            o = v.object("iinc_obj", "InsnIinc")
            v.rust_root(o.output())
            m.int_fields(v, o, [("index", 1), ("const", 1, True)], "iinc")
        elif shape == opcodes.INVOKEINTERFACE:
            o = v.object("ii_obj", "InsnInvokeInterface")
            v.rust_root(o.output())
            m.int_fields(v, o, [("index", 2), ("count", 1)], "ii")
            v.const_("ii_zero_check", m.uint(v, "ii_zero", 1), 0)
        elif shape == opcodes.INVOKEDYNAMIC:
            v.rust_root(m.uint(v, name + "_index", 2))
            v.const_("indy_zero_check", m.uint(v, "indy_zero", 2), 0)
        elif shape == opcodes.MULTIANEWARRAY:
            o = v.object("mna_obj", "InsnMultiANewArray")
            v.rust_root(o.output())
            m.int_fields(v, o, [("index", 2), ("dimensions", 1)], "mna")
        elif shape == opcodes.TABLESWITCH:
            o = v.object("ts_obj", "InsnTableSwitch")
            v.rust_root(o.output())
            pad = v.serial().custom("ts_pad", "u8", "pad_read", "pad_write")
            m.connect(pad.output(), o.field("pad"))
            m.connect(m.sint(v, "ts_default", 4), o.field("default"))
            low = m.sint(v, "ts_low", 4)
            high = m.sint(v, "ts_high", 4)
            m.connect(low, o.field("low"))
            m.connect(high, o.field("high"))
            n = v.derive("ts_len", "i32", "tableswitch_len")
            m.connect(low, n.context("low"))
            m.connect(high, n.context("high"))
            offsets, oel = v.serial().dynamic_array("ts_offsets")
            m.connect(n.output(), offsets.len())
            oel.rust_root(m.sint(oel, "ts_offset", 4))
            m.connect(offsets.output(), o.field("offsets"))
        elif shape == opcodes.LOOKUPSWITCH:
            o = v.object("ls_obj", "InsnLookupSwitch")
            v.rust_root(o.output())
            pad = v.serial().custom("ls_pad", "u8", "pad_read", "pad_write")
            m.connect(pad.output(), o.field("pad"))
            m.connect(m.sint(v, "ls_default", 4), o.field("default"))
            npairs = m.sint(v, "ls_npairs", 4)
            pairs, pel = v.serial().dynamic_array("ls_pairs")
            m.connect(npairs, pairs.len())
            po = pel.object("ls_pair_obj", "LookupPair")
            pel.rust_root(po.output())
            m.int_fields(pel, po, [("match", 4, True), ("offset", 4, True)], "ls_pair")
            m.connect(pairs.output(), o.field("pairs"))
        elif shape == opcodes.WIDE:
            wop = m.uint(v, "wide_opcode", 1)
            wen = v.serial().enum_("wide_insn", "InsnWide")
            m.connect(wop, wen.tag())
            v.rust_root(wen.output())
            for wname, wopc in opcodes.WIDE_OPS:
                wv = wen.variant("w_" + wname, wname, wopc)
                if wname == "iinc":
                    wo = wv.object("wiinc_obj", "InsnWideIinc")
                    wv.rust_root(wo.output())
                    m.int_fields(wv, wo, [("index", 2), ("const", 2, True)], "wiinc")
                else:
                    wv.rust_root(m.uint(wv, "w_" + wname + "_index", 2))
        else:
            raise AssertionError(shape)
    scope.rust_root(arr.output())


def file_schema(m):
    class_file(m)
    code_attr(m)
    stack_map_table(m)
    simple_attrs(m)
    instructions(m)


# --- the module ---


def functions(builder, m):
    """The custom nodes' functions (`Fns`): the pool loop (over `cp_codec`, built before these bodies), the switch
    padding, the table switch length, the frame's stack presence and its reserved tags."""
    f = Functions(builder, QUAL)
    L = Library(builder, QUAL, "jvm_classfile")
    ub, us = L.ubyte_type(), builder.module_builder.builtin("types", "ushort")
    ubn = lambda x: integer_constant(builder, x, L.ubyte_type)  # noqa: E731
    int_t = L.int_type()
    reader_t = builder.field(builder.use("ibd"), "reader", "type")
    writer_t = builder.field(builder.use("ibd"), "writer", "type")
    entry_t = builder.call_method(builder.use("g"), "type", m.handle("CpEntry"))
    entries_t = builder.list_type(entry_t)
    arg = lambda *fs: builder.field(builder.use("arg"), *fs)  # noqa: E731
    cp_reader = builder.lower(builder.call_method(builder.use("cp_codec"), "reader", builder.string("cp_entry")))
    cp_writer = builder.lower(builder.call_method(builder.use("cp_codec"), "writer", builder.string("cp_entry")))
    weight = lambda entry: builder.module_builder.match_of(  # noqa: E731
        entry,
        builder.string("__w"),
        [(builder.string("Long"), builder.int_of(2)), (builder.string("Double"), builder.int_of(2))],
        builder.int_of(1),
    )
    f.function(
        "cp_read",
        [entry("reader", reader_t), entry("inputs", us), entry("context", builder.tuple())],
        entries_t,
        builder.sequence(
            builder.let("__out", builder.list_new(builder.lower(entry_t))),
            builder.let("__count", builder.call_method(arg("inputs"), "wrap", int_t)),
            builder.let("__i", builder.int_of(1)),
            L.while_(
                "__cp",
                builder.module_builder.operator_lt(builder.use("__i"), builder.use("__count")),
                builder.let("__entry", builder.call(cp_reader, arg("reader"))),
                builder.push(builder.use("__out"), builder.use("__entry")),
                builder.module_builder.set(
                    builder.use("__i"),
                    builder.module_builder.operator_add(builder.use("__i"), weight(builder.use("__entry"))),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    f.function(
        "cp_write",
        [entry("writer", writer_t), entry("value", entries_t), entry("context", builder.tuple())],
        us,
        builder.sequence(
            builder.let("__slots", builder.int_of(1)),
            builder.foreach(
                arg("value"),
                "__entry",
                builder.sequence(
                    builder.call(cp_writer, builder.tuple(arg("writer"), builder.use("__entry"))),
                    builder.module_builder.set(
                        builder.use("__slots"),
                        builder.module_builder.operator_add(builder.use("__slots"), weight(builder.use("__entry"))),
                    ),
                ),
            ),
            builder.return_(builder.call_method(builder.use("__slots"), "wrap", us)),
        ),
    )
    pad_of = lambda pos: builder.module_builder.operator_mod(  # noqa: E731
        builder.module_builder.operator_sub(
            builder.int_of(4), builder.module_builder.operator_mod(pos, builder.int_of(4))
        ),
        builder.int_of(4),
    )
    f.function(
        "pad_read",
        [entry("reader", reader_t), entry("inputs", builder.tuple()), entry("context", builder.tuple())],
        ub,
        body(
            builder,
            builder.let("__pad", pad_of(builder.call_method_no_argument(arg("reader"), "pos"))),
            builder.match_of(
                builder.call_method(arg("reader"), "read", builder.use("__pad")),
                "__got",
                None,
                entry("some", builder.sequence()),
                entry("none", f.throw("the code ends inside a switch's padding")),
            ),
            return_method(builder, builder.call_method(builder.use("__pad"), "wrap", ub)),
        ),
    )
    f.function(
        "pad_write",
        [entry("writer", writer_t), entry("value", ub), entry("context", builder.tuple())],
        None,
        builder.sequence(
            builder.let("__zeros", builder.list_new(ub)),
            L.for_range(
                "__z",
                "__i",
                builder.call_method(arg("value"), "wrap", int_t),
                builder.push(builder.use("__zeros"), ubn(0)),
            ),
            builder.call_method(arg("writer"), "write", builder.use("__zeros")),
        ),
    )
    f.function(
        "tableswitch_len",
        [entry("context", builder.tuple(int_t, int_t))],
        int_t,
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_add(
                    builder.module_builder.operator_sub(
                        builder.module_builder.field(arg("context"), builder.number(1)),
                        builder.module_builder.field(arg("context"), builder.number(0)),
                    ),
                    builder.int_of(1),
                )
            )
        ),
    )
    f.function(
        "frame_has_stack",
        [entry("context", ub)],
        L.bool_type(),
        builder.sequence(
            builder.return_(
                L.and_(
                    builder.module_builder.operator_ge(arg("context"), ubn(64)),
                    builder.module_builder.operator_le(arg("context"), ubn(127)),
                )
            )
        ),
    )
    f.function(
        "frame_tag_check",
        [entry("inputs", ub)],
        None,
        builder.sequence(
            builder.if_only(
                L.and_(
                    builder.module_builder.operator_ge(arg("inputs"), ubn(128)),
                    builder.module_builder.operator_le(arg("inputs"), ubn(246)),
                ),
                f.throw("a StackMapTable frame has a reserved tag"),
            )
        ),
    )
    return f


def _mutf8(builder, out, L):
    """`mutf8_encode(str)` -> list(ubyte) and `mutf8_decode(list(ubyte))` -> str. Modified UTF-8 differs from UTF-8
    in two ways: NUL is the two bytes C0 80, and a supplementary character (four UTF-8 bytes) is its UTF-16
    surrogate pair, each surrogate as three bytes. Both are written over the string's UTF-8 bytes."""
    ub, byte_t = L.ubyte_type(), builder.module_builder.types_byte()
    int_t = L.int_type()
    n = lambda x: integer_constant(builder, x, L.int_type)  # noqa: E731

    def at(list_, i):
        return builder.call_method(builder.call_method(list_, "get", i), "wrap", int_t)

    def push_u(list_, value):
        return builder.push(list_, builder.call_method(value, "wrap", ub))

    set_function(
        builder,
        out,
        QUAL,
        "mutf8_encode",
        L.string_type(),
        L.ubytes_type(),
        builder.sequence(
            builder.let(
                "__u",
                unsigned_bytes(
                    builder,
                    builder.call(
                        builder.eval_builtin("bytes_to_list"),
                        builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                    ),
                ),
            ),
            builder.let("__out", builder.list_new(ub)),
            builder.let("__i", n(0)),
            builder.let("__n", builder.field(builder.use("__u"), "len")),
            L.while_(
                "__enc",
                builder.module_builder.operator_lt(builder.use("__i"), builder.use("__n")),
                builder.let("__b", at(builder.use("__u"), builder.use("__i"))),
                builder.if_else(
                    builder.equal(builder.use("__b"), n(0)),
                    builder.sequence(
                        push_u(builder.use("__out"), n(0xC0)),
                        push_u(builder.use("__out"), n(0x80)),
                        builder.increment(builder.use("__i")),
                    ),
                    builder.if_else(
                        builder.module_builder.operator_ge(builder.use("__b"), n(0xF0)),
                        builder.sequence(
                            # a code point above U+FFFF: its two surrogates
                            builder.let(
                                "__cp",
                                builder.module_builder.operator_or(
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(builder.use("__b"), n(0x07)), n(18)
                                        ),
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                at(
                                                    builder.use("__u"),
                                                    builder.module_builder.operator_add(builder.use("__i"), n(1)),
                                                ),
                                                n(0x3F),
                                            ),
                                            n(12),
                                        ),
                                    ),
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                at(
                                                    builder.use("__u"),
                                                    builder.module_builder.operator_add(builder.use("__i"), n(2)),
                                                ),
                                                n(0x3F),
                                            ),
                                            n(6),
                                        ),
                                        builder.module_builder.operator_and(
                                            at(
                                                builder.use("__u"),
                                                builder.module_builder.operator_add(builder.use("__i"), n(3)),
                                            ),
                                            n(0x3F),
                                        ),
                                    ),
                                ),
                            ),
                            builder.let("__v", builder.module_builder.operator_sub(builder.use("__cp"), n(0x10000))),
                            builder.let(
                                "__hi",
                                builder.module_builder.operator_add(
                                    n(0xD800), builder.module_builder.operator_shr(builder.use("__v"), n(10))
                                ),
                            ),
                            builder.let(
                                "__lo",
                                builder.module_builder.operator_add(
                                    n(0xDC00), builder.module_builder.operator_and(builder.use("__v"), n(0x3FF))
                                ),
                            ),
                            *[
                                stmt
                                for var in ["__hi", "__lo"]
                                for stmt in [
                                    push_u(
                                        builder.use("__out"),
                                        builder.module_builder.operator_or(
                                            n(0xE0), builder.module_builder.operator_shr(builder.use(var), n(12))
                                        ),
                                    ),
                                    push_u(
                                        builder.use("__out"),
                                        builder.module_builder.operator_or(
                                            n(0x80),
                                            builder.module_builder.operator_and(
                                                builder.module_builder.operator_shr(builder.use(var), n(6)), n(0x3F)
                                            ),
                                        ),
                                    ),
                                    push_u(
                                        builder.use("__out"),
                                        builder.module_builder.operator_or(
                                            n(0x80), builder.module_builder.operator_and(builder.use(var), n(0x3F))
                                        ),
                                    ),
                                ]
                            ],
                            builder.module_builder.set(
                                builder.use("__i"), builder.module_builder.operator_add(builder.use("__i"), n(4))
                            ),
                        ),
                        builder.sequence(
                            push_u(builder.use("__out"), builder.use("__b")), builder.increment(builder.use("__i"))
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    set_function(
        builder,
        out,
        QUAL,
        "mutf8_decode",
        L.ubytes_type(),
        L.string_type(),
        builder.sequence(
            builder.let("__out", builder.list_new(byte_t)),
            builder.let("__i", n(0)),
            builder.let("__n", builder.field(builder.use("arg"), "len")),
            L.while_(
                "__dec",
                builder.module_builder.operator_lt(builder.use("__i"), builder.use("__n")),
                builder.let("__b", at(builder.use("arg"), builder.use("__i"))),
                builder.if_else(
                    L.and_(
                        builder.equal(builder.use("__b"), n(0xC0)),
                        L.and_(
                            builder.module_builder.operator_lt(
                                builder.module_builder.operator_add(builder.use("__i"), n(1)), builder.use("__n")
                            ),
                            builder.equal(
                                at(builder.use("arg"), builder.module_builder.operator_add(builder.use("__i"), n(1))),
                                n(0x80),
                            ),
                        ),
                    ),
                    builder.sequence(
                        builder.push(builder.use("__out"), builder.call_method(n(0), "wrap", byte_t)),
                        builder.module_builder.set(
                            builder.use("__i"), builder.module_builder.operator_add(builder.use("__i"), n(2))
                        ),
                    ),
                    builder.if_else(
                        # ED A0..BF: the lead bytes of a surrogate (ED 80..9F is an ordinary U+D000..U+D7FF)
                        L.and_(
                            builder.equal(builder.use("__b"), n(0xED)),
                            L.and_(
                                builder.module_builder.operator_lt(
                                    builder.module_builder.operator_add(builder.use("__i"), n(1)), builder.use("__n")
                                ),
                                builder.equal(
                                    builder.module_builder.operator_and(
                                        at(
                                            builder.use("arg"),
                                            builder.module_builder.operator_add(builder.use("__i"), n(1)),
                                        ),
                                        n(0xE0),
                                    ),
                                    n(0xA0),
                                ),
                            ),
                        ),
                        builder.if_else(
                            # a high surrogate (ED A0..AF) followed by a low one (ED B0..BF)
                            L.and_(
                                builder.module_builder.operator_lt(
                                    builder.module_builder.operator_add(builder.use("__i"), n(5)), builder.use("__n")
                                ),
                                L.and_(
                                    builder.equal(
                                        builder.module_builder.operator_and(
                                            at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(builder.use("__i"), n(1)),
                                            ),
                                            n(0xF0),
                                        ),
                                        n(0xA0),
                                    ),
                                    L.and_(
                                        builder.equal(
                                            at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(builder.use("__i"), n(3)),
                                            ),
                                            n(0xED),
                                        ),
                                        builder.equal(
                                            builder.module_builder.operator_and(
                                                at(
                                                    builder.use("arg"),
                                                    builder.module_builder.operator_add(builder.use("__i"), n(4)),
                                                ),
                                                n(0xF0),
                                            ),
                                            n(0xB0),
                                        ),
                                    ),
                                ),
                            ),
                            builder.sequence(
                                # the code point, as four UTF-8 bytes
                                builder.let(
                                    "__hi",
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                at(
                                                    builder.use("arg"),
                                                    builder.module_builder.operator_add(builder.use("__i"), n(1)),
                                                ),
                                                n(0x0F),
                                            ),
                                            n(6),
                                        ),
                                        builder.module_builder.operator_and(
                                            at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(builder.use("__i"), n(2)),
                                            ),
                                            n(0x3F),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "__lo",
                                    builder.module_builder.operator_or(
                                        builder.module_builder.operator_shl(
                                            builder.module_builder.operator_and(
                                                at(
                                                    builder.use("arg"),
                                                    builder.module_builder.operator_add(builder.use("__i"), n(4)),
                                                ),
                                                n(0x0F),
                                            ),
                                            n(6),
                                        ),
                                        builder.module_builder.operator_and(
                                            at(
                                                builder.use("arg"),
                                                builder.module_builder.operator_add(builder.use("__i"), n(5)),
                                            ),
                                            n(0x3F),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "__cp",
                                    builder.module_builder.operator_add(
                                        n(0x10000),
                                        builder.module_builder.operator_or(
                                            builder.module_builder.operator_shl(builder.use("__hi"), n(10)),
                                            builder.use("__lo"),
                                        ),
                                    ),
                                ),
                                builder.push(
                                    builder.use("__out"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            n(0xF0), builder.module_builder.operator_shr(builder.use("__cp"), n(18))
                                        ),
                                        "wrap",
                                        byte_t,
                                    ),
                                ),
                                builder.push(
                                    builder.use("__out"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            n(0x80),
                                            builder.module_builder.operator_and(
                                                builder.module_builder.operator_shr(builder.use("__cp"), n(12)), n(0x3F)
                                            ),
                                        ),
                                        "wrap",
                                        byte_t,
                                    ),
                                ),
                                builder.push(
                                    builder.use("__out"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            n(0x80),
                                            builder.module_builder.operator_and(
                                                builder.module_builder.operator_shr(builder.use("__cp"), n(6)), n(0x3F)
                                            ),
                                        ),
                                        "wrap",
                                        byte_t,
                                    ),
                                ),
                                builder.push(
                                    builder.use("__out"),
                                    builder.call_method(
                                        builder.module_builder.operator_or(
                                            n(0x80), builder.module_builder.operator_and(builder.use("__cp"), n(0x3F))
                                        ),
                                        "wrap",
                                        byte_t,
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.use("__i"), builder.module_builder.operator_add(builder.use("__i"), n(6))
                                ),
                            ),
                            L.panic(builder.string("a constant pool string has a lone surrogate")),
                        ),
                        builder.sequence(
                            builder.push(builder.use("__out"), builder.call_method(builder.use("__b"), "wrap", byte_t)),
                            builder.increment(builder.use("__i")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__out")),
                    "__s",
                    None,
                    entry("some", builder.use("__s")),
                    entry("none", L.panic(builder.string("a constant pool string is not Modified UTF-8"))),
                )
            ),
        ),
    )


def _pool_fns(builder, out, L, m):
    """`utf8_at((pool, index))` and `attr_name_index((pool, name))`."""
    entry_t = builder.call_method(builder.use("g"), "type", m.handle("CpEntry"))
    entries_t = builder.list_type(entry_t)
    int_t, us = L.int_type(), builder.module_builder.builtin("types", "ushort")
    # the entry at a slot index: a Long or Double takes two slots
    set_function(
        builder,
        out,
        QUAL,
        "entry_at",
        builder.tuple(entries_t, int_t),
        entry_t,
        body(
            builder,
            builder.let("__slot", builder.int_of(1)),
            builder.foreach(
                L.argument_element(0),
                "__entry",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("__slot"), L.argument_element(1)),
                        return_method(builder, builder.use("__entry")),
                    ),
                    builder.module_builder.set(
                        builder.use("__slot"),
                        builder.module_builder.operator_add(
                            builder.use("__slot"),
                            builder.module_builder.match_of(
                                builder.use("__entry"),
                                builder.string("__w"),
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
            L.panic(builder.string("no constant pool entry at index "), builder.to_string(L.argument_element(1))),
        ),
    )
    set_function(
        builder,
        out,
        QUAL,
        "utf8_at",
        builder.tuple(entries_t, us),
        L.string_type(),
        builder.sequence(
            builder.return_(
                builder.module_builder.match_of(
                    L.call(
                        "entry_at", L.argument_element(0), builder.call_method(L.argument_element(1), "wrap", int_t)
                    ),
                    builder.string("__b"),
                    [(builder.string("Utf8"), L.call("mutf8_decode", builder.use("__b")))],
                    L.panic(
                        builder.string("the constant pool entry "),
                        builder.to_string(L.argument_element(1)),
                        builder.string(" is not a Utf8"),
                    ),
                )
            )
        ),
    )
    set_function(
        builder,
        out,
        QUAL,
        "attr_name_index",
        builder.tuple(entries_t, L.string_type()),
        us,
        body(
            builder,
            builder.let("__slot", builder.int_of(1)),
            builder.foreach(
                L.argument_element(0),
                "__entry",
                builder.sequence(
                    builder.module_builder.match_of(
                        builder.use("__entry"),
                        builder.string("__b"),
                        [
                            (
                                builder.string("Utf8"),
                                builder.if_only(
                                    builder.equal(L.call("mutf8_decode", builder.use("__b")), L.argument_element(1)),
                                    return_method(builder, builder.call_method(builder.use("__slot"), "wrap", us)),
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
            L.panic(builder.string("the constant pool has no Utf8 entry "), L.argument_element(1)),
        ),
    )


def _attr_fns(builder, out, L, m):
    """`attr_decode((pool, attribute))` -> AttrBody and `attr_encode((pool, body))` -> Attribute, over the codec."""
    ty = lambda name: builder.call_method(builder.use("g"), "type", m.handle(name))  # noqa: E731
    pool_t = builder.list_type(ty("CpEntry"))
    attr_t = ty("Attribute")
    body_t = L.union_type("attr_body")
    codec = builder.lower(builder.use("codec"))

    def read(prefix, bytes_):
        return builder.call(
            builder.lower(builder.field(builder.use("ibd"), "read")),
            builder.tuple(codec, builder.string(prefix), bytes_),
        )

    def write(prefix, v):
        return builder.call(
            builder.lower(builder.field(builder.use("ibd"), "write")), builder.tuple(codec, builder.string(prefix), v)
        )

    info = builder.field(L.argument_element(1), "info")
    err_t = builder.field(builder.use("ibd"), "error", "type")
    decoded = L.union_value(
        "attr_body",
        "Other",
        builder.module_builder.as_(
            builder.record(
                entry("name_index", builder.field(L.argument_element(1), "name_index")), entry("info", info)
            ),
            L.body_record_type("body_Other"),
        ),
    )
    for name in reversed(ATTRS):
        decoded = builder.if_else(
            builder.equal(builder.use("__name"), builder.string(name)),
            L.union_value(
                "attr_body",
                name,
                builder.module_builder.as_(
                    builder.record(entry("v", read(name, info))), L.body_record_type("body_" + name)
                ),
            ),
            decoded,
        )
    set_function(
        builder,
        out,
        QUAL,
        "attr_decode",
        builder.tuple(pool_t, attr_t),
        body_t,
        builder.sequence(
            builder.let(
                "__name", L.call("utf8_at", L.argument_element(0), builder.field(L.argument_element(1), "name_index"))
            ),
            builder.return_(decoded),
        ),
        err_t,
    )
    enc_arms = [
        (
            builder.string(name),
            builder.module_builder.as_(
                builder.record(
                    entry("name_index", L.call("attr_name_index", L.argument_element(0), builder.string(name))),
                    entry("info", write(name, builder.field(builder.use("__b"), "v"))),
                ),
                builder.lower(attr_t),
            ),
        )
        for name in ATTRS
    ]
    enc_arms.append(
        (
            builder.string("Other"),
            builder.module_builder.as_(
                builder.record(
                    entry("name_index", builder.field(builder.use("__b"), "name_index")),
                    entry("info", builder.field(builder.use("__b"), "info")),
                ),
                builder.lower(attr_t),
            ),
        )
    )
    set_function(
        builder,
        out,
        QUAL,
        "attr_encode",
        builder.tuple(pool_t, body_t),
        attr_t,
        builder.sequence(
            builder.return_(
                builder.module_builder.match_of(L.argument_element(1), builder.string("__b"), enc_arms, None)
            )
        ),
        err_t,
    )


def _codec_fns(builder, out, L, m):
    """`read_class(bytes)` -> ClassFile, `write_class(class_file)` -> bytes, `read_insns(bytes)` -> list(Insn),
    `write_insns(insns)` -> bytes; each throws the codec's error type."""
    ty = lambda name: builder.call_method(builder.use("g"), "type", m.handle(name))  # noqa: E731
    err_t = builder.field(builder.use("ibd"), "error", "type")
    codec = builder.lower(builder.use("codec"))

    def read(prefix):
        return builder.call(
            builder.lower(builder.field(builder.use("ibd"), "read")),
            builder.tuple(codec, builder.string(prefix), builder.use("arg")),
        )

    def write(prefix):
        return builder.call(
            builder.lower(builder.field(builder.use("ibd"), "write")),
            builder.tuple(codec, builder.string(prefix), builder.use("arg")),
        )

    bytes_t = L.ubytes_type()
    for name, arg_t, ret_t, body_ in [
        ("read_class", bytes_t, ty("ClassFile"), read("class")),
        ("write_class", ty("ClassFile"), bytes_t, write("class")),
        ("read_insns", bytes_t, builder.list_type(ty("Insn")), read("insns")),
        ("write_insns", builder.list_type(ty("Insn")), bytes_t, write("insns")),
    ]:
        set_function(builder, out, QUAL, name, arg_t, ret_t, builder.sequence(builder.return_(body_)), err_t)


CODEC_FNS = ["read_class", "write_class", "read_insns", "write_insns"]
ATTR_BODY_FNS = ["entry_at", "utf8_at", "attr_name_index", "attr_decode", "attr_encode"]


def module(builder):
    top = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
        builder.let("d", builder.define()),
        builder.option_type_let(),
    ]
    L = Library(builder, QUAL, "jvm_classfile")
    fn_names = [
        "cp_read",
        "cp_write",
        "pad_read",
        "pad_write",
        "tableswitch_len",
        "frame_has_stack",
        "frame_tag_check",
    ]
    m = Mirror(builder, "cf", {name: builder.use("fn_" + name) for name in fn_names}, big=True)
    head, schemas = inarybay_mirror.run_multi(m, [("cp", cp_entry), ("file", file_schema)])
    top += head
    top.append(builder.let("g", builder.call(builder.field(builder.use("tmd"), "build"), builder.use("cf_m"))))
    top += schemas["cp"]
    top.append(
        builder.let(
            "cp_codec",
            builder.call(
                builder.field(builder.use("ibd"), "build"),
                builder.record(entry("schema", builder.use("cf_cp_s")), entry("graph", builder.use("g"))),
            ),
        )
    )
    # the custom nodes' functions and the helpers: all declared, then implemented (bodies lower the pool codec)
    f = functions(builder, m)
    top += f.statements
    _mutf8(builder, top, L)
    top.append(builder.finish(builder.use("d")))
    top += schemas["file"]
    top.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("ibd"), "build"),
                builder.record(entry("schema", builder.use("cf_file_s")), entry("graph", builder.use("g"))),
            ),
        )
    )
    # the attribute body union and the functions over the codec: a second set
    top.append(builder.let("d2", builder.define()))
    # Lib binds `d`: the second set is `d` to these statements, made in a block of their own
    blk = [builder.let("d", builder.use("d2"))]
    L.union(blk, "attr_body")
    for name in ATTRS:
        L.record(blk, "body_" + name)
        L.implement(
            blk, "body_" + name, entry("v", builder.call_method(builder.use("g"), "type", m.handle(ATTR_TYPES[name])))
        )
        L.variant(blk, "attr_body", name, "body_" + name)
    L.record(blk, "body_Other")
    L.implement(
        blk,
        "body_Other",
        entry("name_index", builder.module_builder.builtin("types", "ushort")),
        entry("info", L.ubytes_type()),
    )
    L.variant(blk, "attr_body", "Other", "body_Other")
    _pool_fns(builder, blk, L, m)
    _attr_fns(builder, blk, L, m)
    _codec_fns(builder, blk, L, m)
    blk.append(builder.finish(builder.use("d")))
    blk.append(
        builder.return_(
            builder.record(
                entry("attr_body_t", L.union_type("attr_body")),
                *[entry("body_" + name, builder.use("body_" + name + "_r")) for name in ATTRS + ["Other"]],
                *[entry("attr_bodyv_" + name, builder.use("attr_bodyv_" + name)) for name in ATTRS + ["Other"]],
                *[entry(name, builder.use(name)) for name in ATTR_BODY_FNS + CODEC_FNS],
            )
        )
    )
    top.append(builder.let("k2", builder.sequence(*blk)))
    types = [
        entry(name, builder.call_method(builder.use("g"), "type", m.handle(name)))
        for name in list(m.records) + list(m.unions)
    ]
    ctors = [
        entry(f"{union}_{vname}", builder.call_method(builder.use("g"), "ctor", builder.use(f"cf_v_{union}_{vname}")))
        for union, vs in m.unions.items()
        for vname, _ in vs
    ]
    top.append(
        builder.return_(
            builder.record(
                entry("types", builder.record(*types)),
                entry("constructors", builder.record(*ctors)),
                entry("error_type", builder.field(builder.use("ibd"), "error", "type")),
                entry("attr_names", builder.string_list(*[builder.string(name) for name in ATTRS])),
                entry("mutf8_encode", builder.use("mutf8_encode")),
                entry("mutf8_decode", builder.use("mutf8_decode")),
                *[entry(name, builder.field(builder.use("k2"), name)) for name in CODEC_FNS],
                entry(
                    "attr",
                    builder.record(
                        entry("body_type", builder.field(builder.use("k2"), "attr_body_t")),
                        *[entry(name, builder.field(builder.use("k2"), name)) for name in ATTR_BODY_FNS],
                        entry(
                            "bodies",
                            builder.record(
                                *[
                                    entry(
                                        name,
                                        builder.record(
                                            entry("type", builder.field(builder.use("k2"), "body_" + name, "type")),
                                            entry("variant", builder.field(builder.use("k2"), "attr_bodyv_" + name)),
                                        ),
                                    )
                                    for name in ATTRS + ["Other"]
                                ]
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    return top
