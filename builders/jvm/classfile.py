"""jvm-classfile.atz: the JVM class file format (JVMS chapter 4) as a themodel.atz model and inarybay.atz schemas on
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

The codec `codec` (inarybay-dynamic.atz) has these top level scopes, by prefix, each read with `ibd.read((codec,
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

Text: constant pool strings are Modified UTF-8: `mutf8_encode(str)` -> bytes, `mutf8_decode(bytes)` -> str (a
malformed sequence, a lone surrogate among them, panics: the class file is corrupt). `utf8_at((pool, index))` -> the text of a `Utf8` entry
(indexes count slots from 1, as the file does; another kind of entry panics)."""

from ..eco_mb import p
from ..model import iby_mirror, inarybay, inarybay_dynamic, themodel, themodel_dynamic
from ..model.iby import Lib
from ..model.iby_fns import Fns
from ..model.iby_mirror import Mirror
from ..target_mb import body, int_const, ret_m, set_func, ubytes
from . import opcodes

FILE = "jvm-classfile.atz"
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
        m.connect(m.uint(el, "bootstrap_method_ref", 2), bo.field("method_ref"))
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


def functions(e, m):
    """The custom nodes' functions (`Fns`): the pool loop (over `cp_codec`, built before these bodies), the switch
    padding, the table switch length, the frame's stack presence and its reserved tags."""
    f = Fns(e, QUAL)
    L = Lib(e, QUAL, "jvm-classfile")
    ub, us = L.ubyte_t(), e.mb.builtin("types", "ushort")
    ubn = lambda x: int_const(e, x, L.ubyte_t)  # noqa: E731
    int_t = L.int_t()
    reader_t = e.fld(e.v("ibd"), "reader", "type")
    writer_t = e.fld(e.v("ibd"), "writer", "type")
    entry_t = e.call_m(e.v("g"), "type", m.h("CpEntry"))
    entries_t = e.list_type(entry_t)
    arg = lambda *fs: e.fld(e.v("arg"), *fs)  # noqa: E731
    cp_reader = e.lower(e.call_m(e.v("cp_codec"), "reader", e.s("cp_entry")))
    cp_writer = e.lower(e.call_m(e.v("cp_codec"), "writer", e.s("cp_entry")))
    weight = lambda entry: e.mb.match_of(  # noqa: E731
        entry, e.s("__w"), [(e.s("Long"), e.int_of(2)), (e.s("Double"), e.int_of(2))], e.int_of(1)
    )
    f.func(
        "cp_read",
        [p("reader", reader_t), p("inputs", us), p("context", e.tup())],
        entries_t,
        e.seq(
            e.let("__out", e.list_new(e.lower(entry_t))),
            e.let("__count", e.call_m(arg("inputs"), "wrap", int_t)),
            e.let("__i", e.int_of(1)),
            L.while_(
                "__cp",
                e.mb.operator_lt(e.v("__i"), e.v("__count")),
                e.let("__entry", e.call(cp_reader, arg("reader"))),
                e.push(e.v("__out"), e.v("__entry")),
                e.mb.set(e.v("__i"), e.mb.operator_add(e.v("__i"), weight(e.v("__entry")))),
            ),
            e.ret(e.v("__out")),
        ),
    )
    f.func(
        "cp_write",
        [p("writer", writer_t), p("value", entries_t), p("context", e.tup())],
        us,
        e.seq(
            e.let("__slots", e.int_of(1)),
            e.foreach(
                arg("value"),
                "__entry",
                e.seq(
                    e.call(cp_writer, e.tup(arg("writer"), e.v("__entry"))),
                    e.mb.set(e.v("__slots"), e.mb.operator_add(e.v("__slots"), weight(e.v("__entry")))),
                ),
            ),
            e.ret(e.call_m(e.v("__slots"), "wrap", us)),
        ),
    )
    pad_of = lambda pos: e.mb.operator_mod(  # noqa: E731
        e.mb.operator_sub(e.int_of(4), e.mb.operator_mod(pos, e.int_of(4))), e.int_of(4)
    )
    f.func(
        "pad_read",
        [p("reader", reader_t), p("inputs", e.tup()), p("context", e.tup())],
        ub,
        body(
            e,
            e.let("__pad", pad_of(e.call_m0(arg("reader"), "pos"))),
            e.match_of(
                e.call_m(arg("reader"), "read", e.v("__pad")),
                "__got",
                None,
                p("some", e.seq()),
                p("none", f.throw("the code ends inside a switch's padding")),
            ),
            ret_m(e, e.call_m(e.v("__pad"), "wrap", ub)),
        ),
    )
    f.func(
        "pad_write",
        [p("writer", writer_t), p("value", ub), p("context", e.tup())],
        None,
        e.seq(
            e.let("__zeros", e.list_new(ub)),
            L.for_range("__z", "__i", e.call_m(arg("value"), "wrap", int_t), e.push(e.v("__zeros"), ubn(0))),
            e.call_m(arg("writer"), "write", e.v("__zeros")),
        ),
    )
    f.func(
        "tableswitch_len",
        [p("context", e.tup(int_t, int_t))],
        int_t,
        e.seq(
            e.ret(
                e.mb.operator_add(
                    e.mb.operator_sub(e.mb.field(arg("context"), e.n(1)), e.mb.field(arg("context"), e.n(0))),
                    e.int_of(1),
                )
            )
        ),
    )
    f.func(
        "frame_has_stack",
        [p("context", ub)],
        L.bool_t(),
        e.seq(
            e.ret(
                L.and_(
                    e.mb.operator_ge(arg("context"), ubn(64)),
                    e.mb.operator_le(arg("context"), ubn(127)),
                )
            )
        ),
    )
    f.func(
        "frame_tag_check",
        [p("inputs", ub)],
        None,
        e.seq(
            e.if_only(
                L.and_(
                    e.mb.operator_ge(arg("inputs"), ubn(128)),
                    e.mb.operator_le(arg("inputs"), ubn(246)),
                ),
                f.throw("a StackMapTable frame has a reserved tag"),
            )
        ),
    )
    return f


def _mutf8(e, out, L):
    """`mutf8_encode(str)` -> list(ubyte) and `mutf8_decode(list(ubyte))` -> str. Modified UTF-8 differs from UTF-8
    in two ways: NUL is the two bytes C0 80, and a supplementary character (four UTF-8 bytes) is its UTF-16
    surrogate pair, each surrogate as three bytes. Both are written over the string's UTF-8 bytes."""
    ub, byte_t = L.ubyte_t(), e.mb.types_byte()
    int_t = L.int_t()
    n = lambda x: int_const(e, x, L.int_t)  # noqa: E731

    def at(list_, i):
        return e.call_m(e.call_m(list_, "get", i), "wrap", int_t)

    def push_u(list_, value):
        return e.push(list_, e.call_m(value, "wrap", ub))

    set_func(
        e,
        out,
        QUAL,
        "mutf8_encode",
        L.str_t(),
        L.ubytes_t(),
        e.seq(
            e.let("__u", ubytes(e, e.call(e.eval_builtin("bytes_to_list"), e.call(e.mb.eval_str_utf8(), e.v("arg"))))),
            e.let("__out", e.list_new(ub)),
            e.let("__i", n(0)),
            e.let("__n", e.fld(e.v("__u"), "len")),
            L.while_(
                "__enc",
                e.mb.operator_lt(e.v("__i"), e.v("__n")),
                e.let("__b", at(e.v("__u"), e.v("__i"))),
                e.if_else(
                    e.eq(e.v("__b"), n(0)),
                    e.seq(push_u(e.v("__out"), n(0xC0)), push_u(e.v("__out"), n(0x80)), e.incr(e.v("__i"))),
                    e.if_else(
                        e.mb.operator_ge(e.v("__b"), n(0xF0)),
                        e.seq(
                            # a code point above U+FFFF: its two surrogates
                            e.let(
                                "__cp",
                                e.mb.operator_or(
                                    e.mb.operator_or(
                                        e.mb.operator_shl(e.mb.operator_and(e.v("__b"), n(0x07)), n(18)),
                                        e.mb.operator_shl(
                                            e.mb.operator_and(
                                                at(e.v("__u"), e.mb.operator_add(e.v("__i"), n(1))), n(0x3F)
                                            ),
                                            n(12),
                                        ),
                                    ),
                                    e.mb.operator_or(
                                        e.mb.operator_shl(
                                            e.mb.operator_and(
                                                at(e.v("__u"), e.mb.operator_add(e.v("__i"), n(2))), n(0x3F)
                                            ),
                                            n(6),
                                        ),
                                        e.mb.operator_and(at(e.v("__u"), e.mb.operator_add(e.v("__i"), n(3))), n(0x3F)),
                                    ),
                                ),
                            ),
                            e.let("__v", e.mb.operator_sub(e.v("__cp"), n(0x10000))),
                            e.let("__hi", e.mb.operator_add(n(0xD800), e.mb.operator_shr(e.v("__v"), n(10)))),
                            e.let("__lo", e.mb.operator_add(n(0xDC00), e.mb.operator_and(e.v("__v"), n(0x3FF)))),
                            *[
                                stmt
                                for var in ["__hi", "__lo"]
                                for stmt in [
                                    push_u(e.v("__out"), e.mb.operator_or(n(0xE0), e.mb.operator_shr(e.v(var), n(12)))),
                                    push_u(
                                        e.v("__out"),
                                        e.mb.operator_or(
                                            n(0x80), e.mb.operator_and(e.mb.operator_shr(e.v(var), n(6)), n(0x3F))
                                        ),
                                    ),
                                    push_u(
                                        e.v("__out"), e.mb.operator_or(n(0x80), e.mb.operator_and(e.v(var), n(0x3F)))
                                    ),
                                ]
                            ],
                            e.mb.set(e.v("__i"), e.mb.operator_add(e.v("__i"), n(4))),
                        ),
                        e.seq(push_u(e.v("__out"), e.v("__b")), e.incr(e.v("__i"))),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    set_func(
        e,
        out,
        QUAL,
        "mutf8_decode",
        L.ubytes_t(),
        L.str_t(),
        e.seq(
            e.let("__out", e.list_new(byte_t)),
            e.let("__i", n(0)),
            e.let("__n", e.fld(e.v("arg"), "len")),
            L.while_(
                "__dec",
                e.mb.operator_lt(e.v("__i"), e.v("__n")),
                e.let("__b", at(e.v("arg"), e.v("__i"))),
                e.if_else(
                    L.and_(
                        e.eq(e.v("__b"), n(0xC0)),
                        L.and_(
                            e.mb.operator_lt(e.mb.operator_add(e.v("__i"), n(1)), e.v("__n")),
                            e.eq(at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(1))), n(0x80)),
                        ),
                    ),
                    e.seq(
                        e.push(e.v("__out"), e.call_m(n(0), "wrap", byte_t)),
                        e.mb.set(e.v("__i"), e.mb.operator_add(e.v("__i"), n(2))),
                    ),
                    e.if_else(
                        # ED A0..BF: the lead bytes of a surrogate (ED 80..9F is an ordinary U+D000..U+D7FF)
                        L.and_(
                            e.eq(e.v("__b"), n(0xED)),
                            L.and_(
                                e.mb.operator_lt(e.mb.operator_add(e.v("__i"), n(1)), e.v("__n")),
                                e.eq(
                                    e.mb.operator_and(at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(1))), n(0xE0)),
                                    n(0xA0),
                                ),
                            ),
                        ),
                        e.if_else(
                            # a high surrogate (ED A0..AF) followed by a low one (ED B0..BF)
                            L.and_(
                                e.mb.operator_lt(e.mb.operator_add(e.v("__i"), n(5)), e.v("__n")),
                                L.and_(
                                    e.eq(
                                        e.mb.operator_and(at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(1))), n(0xF0)),
                                        n(0xA0),
                                    ),
                                    L.and_(
                                        e.eq(at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(3))), n(0xED)),
                                        e.eq(
                                            e.mb.operator_and(
                                                at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(4))), n(0xF0)
                                            ),
                                            n(0xB0),
                                        ),
                                    ),
                                ),
                            ),
                            e.seq(
                                # the code point, as four UTF-8 bytes
                                e.let(
                                    "__hi",
                                    e.mb.operator_or(
                                        e.mb.operator_shl(
                                            e.mb.operator_and(
                                                at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(1))), n(0x0F)
                                            ),
                                            n(6),
                                        ),
                                        e.mb.operator_and(at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(2))), n(0x3F)),
                                    ),
                                ),
                                e.let(
                                    "__lo",
                                    e.mb.operator_or(
                                        e.mb.operator_shl(
                                            e.mb.operator_and(
                                                at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(4))), n(0x0F)
                                            ),
                                            n(6),
                                        ),
                                        e.mb.operator_and(at(e.v("arg"), e.mb.operator_add(e.v("__i"), n(5))), n(0x3F)),
                                    ),
                                ),
                                e.let(
                                    "__cp",
                                    e.mb.operator_add(
                                        n(0x10000),
                                        e.mb.operator_or(e.mb.operator_shl(e.v("__hi"), n(10)), e.v("__lo")),
                                    ),
                                ),
                                e.push(
                                    e.v("__out"),
                                    e.call_m(
                                        e.mb.operator_or(n(0xF0), e.mb.operator_shr(e.v("__cp"), n(18))), "wrap", byte_t
                                    ),
                                ),
                                e.push(
                                    e.v("__out"),
                                    e.call_m(
                                        e.mb.operator_or(
                                            n(0x80), e.mb.operator_and(e.mb.operator_shr(e.v("__cp"), n(12)), n(0x3F))
                                        ),
                                        "wrap",
                                        byte_t,
                                    ),
                                ),
                                e.push(
                                    e.v("__out"),
                                    e.call_m(
                                        e.mb.operator_or(
                                            n(0x80), e.mb.operator_and(e.mb.operator_shr(e.v("__cp"), n(6)), n(0x3F))
                                        ),
                                        "wrap",
                                        byte_t,
                                    ),
                                ),
                                e.push(
                                    e.v("__out"),
                                    e.call_m(
                                        e.mb.operator_or(n(0x80), e.mb.operator_and(e.v("__cp"), n(0x3F))),
                                        "wrap",
                                        byte_t,
                                    ),
                                ),
                                e.mb.set(e.v("__i"), e.mb.operator_add(e.v("__i"), n(6))),
                            ),
                            L.panic(e.s("a constant pool string has a lone surrogate")),
                        ),
                        e.seq(e.push(e.v("__out"), e.call_m(e.v("__b"), "wrap", byte_t)), e.incr(e.v("__i"))),
                    ),
                ),
            ),
            e.ret(
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("__out")),
                    "__s",
                    None,
                    p("some", e.v("__s")),
                    p("none", L.panic(e.s("a constant pool string is not Modified UTF-8"))),
                )
            ),
        ),
    )


def _pool_fns(e, out, L, m):
    """`utf8_at((pool, index))` and `attr_name_index((pool, name))`."""
    entry_t = e.call_m(e.v("g"), "type", m.h("CpEntry"))
    entries_t = e.list_type(entry_t)
    int_t, us = L.int_t(), e.mb.builtin("types", "ushort")
    # the entry at a slot index: a Long or Double takes two slots
    set_func(
        e,
        out,
        QUAL,
        "entry_at",
        e.tup(entries_t, int_t),
        entry_t,
        body(
            e,
            e.let("__slot", e.int_of(1)),
            e.foreach(
                L.argn(0),
                "__entry",
                e.seq(
                    e.if_only(e.eq(e.v("__slot"), L.argn(1)), ret_m(e, e.v("__entry"))),
                    e.mb.set(
                        e.v("__slot"),
                        e.mb.operator_add(
                            e.v("__slot"),
                            e.mb.match_of(
                                e.v("__entry"),
                                e.s("__w"),
                                [(e.s("Long"), e.int_of(2)), (e.s("Double"), e.int_of(2))],
                                e.int_of(1),
                            ),
                        ),
                    ),
                ),
            ),
            L.panic(e.s("no constant pool entry at index "), e.to_str(L.argn(1))),
        ),
    )
    set_func(
        e,
        out,
        QUAL,
        "utf8_at",
        e.tup(entries_t, us),
        L.str_t(),
        e.seq(
            e.ret(
                e.mb.match_of(
                    L.call("entry_at", L.argn(0), e.call_m(L.argn(1), "wrap", int_t)),
                    e.s("__b"),
                    [(e.s("Utf8"), L.call("mutf8_decode", e.v("__b")))],
                    L.panic(e.s("the constant pool entry "), e.to_str(L.argn(1)), e.s(" is not a Utf8")),
                )
            )
        ),
    )
    set_func(
        e,
        out,
        QUAL,
        "attr_name_index",
        e.tup(entries_t, L.str_t()),
        us,
        body(
            e,
            e.let("__slot", e.int_of(1)),
            e.foreach(
                L.argn(0),
                "__entry",
                e.seq(
                    e.mb.match_of(
                        e.v("__entry"),
                        e.s("__b"),
                        [
                            (
                                e.s("Utf8"),
                                e.if_only(
                                    e.eq(L.call("mutf8_decode", e.v("__b")), L.argn(1)),
                                    ret_m(e, e.call_m(e.v("__slot"), "wrap", us)),
                                ),
                            ),
                            (e.s("Long"), e.incr(e.v("__slot"))),
                            (e.s("Double"), e.incr(e.v("__slot"))),
                        ],
                        e.seq(),
                    ),
                    e.incr(e.v("__slot")),
                ),
            ),
            L.panic(e.s("the constant pool has no Utf8 entry "), L.argn(1)),
        ),
    )


def _attr_fns(e, out, L, m):
    """`attr_decode((pool, attribute))` -> AttrBody and `attr_encode((pool, body))` -> Attribute, over the codec."""
    ty = lambda name: e.call_m(e.v("g"), "type", m.h(name))  # noqa: E731
    pool_t = e.list_type(ty("CpEntry"))
    attr_t = ty("Attribute")
    body_t = L.UT("attr_body")
    codec = e.lower(e.v("codec"))

    def read(prefix, bytes_):
        return e.call(e.lower(e.fld(e.v("ibd"), "read")), e.tup(codec, e.s(prefix), bytes_))

    def write(prefix, v):
        return e.call(e.lower(e.fld(e.v("ibd"), "write")), e.tup(codec, e.s(prefix), v))

    info = e.fld(L.argn(1), "info")
    err_t = e.fld(e.v("ibd"), "error", "type")
    decoded = L.uv(
        "attr_body",
        "Other",
        e.mb.as_(e.rec(p("name_index", e.fld(L.argn(1), "name_index")), p("info", info)), L.rt("body_Other")),
    )
    for name in reversed(ATTRS):
        decoded = e.if_else(
            e.eq(e.v("__name"), e.s(name)),
            L.uv("attr_body", name, e.mb.as_(e.rec(p("v", read(name, info))), L.rt("body_" + name))),
            decoded,
        )
    set_func(
        e,
        out,
        QUAL,
        "attr_decode",
        e.tup(pool_t, attr_t),
        body_t,
        e.seq(
            e.let("__name", L.call("utf8_at", L.argn(0), e.fld(L.argn(1), "name_index"))),
            e.ret(decoded),
        ),
        err_t,
    )
    enc_arms = [
        (
            e.s(name),
            e.mb.as_(
                e.rec(
                    p("name_index", L.call("attr_name_index", L.argn(0), e.s(name))),
                    p("info", write(name, e.fld(e.v("__b"), "v"))),
                ),
                e.lower(attr_t),
            ),
        )
        for name in ATTRS
    ]
    enc_arms.append(
        (
            e.s("Other"),
            e.mb.as_(
                e.rec(p("name_index", e.fld(e.v("__b"), "name_index")), p("info", e.fld(e.v("__b"), "info"))),
                e.lower(attr_t),
            ),
        )
    )
    set_func(
        e,
        out,
        QUAL,
        "attr_encode",
        e.tup(pool_t, body_t),
        attr_t,
        e.seq(e.ret(e.mb.match_of(L.argn(1), e.s("__b"), enc_arms, None))),
        err_t,
    )


def _codec_fns(e, out, L, m):
    """`read_class(bytes)` -> ClassFile, `write_class(class_file)` -> bytes, `read_insns(bytes)` -> list(Insn),
    `write_insns(insns)` -> bytes; each throws the codec's error type."""
    ty = lambda name: e.call_m(e.v("g"), "type", m.h(name))  # noqa: E731
    err_t = e.fld(e.v("ibd"), "error", "type")
    codec = e.lower(e.v("codec"))

    def read(prefix):
        return e.call(e.lower(e.fld(e.v("ibd"), "read")), e.tup(codec, e.s(prefix), e.v("arg")))

    def write(prefix):
        return e.call(e.lower(e.fld(e.v("ibd"), "write")), e.tup(codec, e.s(prefix), e.v("arg")))

    bytes_t = L.ubytes_t()
    for name, arg_t, ret_t, body_ in [
        ("read_class", bytes_t, ty("ClassFile"), read("class")),
        ("write_class", ty("ClassFile"), bytes_t, write("class")),
        ("read_insns", bytes_t, e.list_type(ty("Insn")), read("insns")),
        ("write_insns", e.list_type(ty("Insn")), bytes_t, write("insns")),
    ]:
        set_func(e, out, QUAL, name, arg_t, ret_t, e.seq(e.ret(body_)), err_t)


CODEC_FNS = ["read_class", "write_class", "read_insns", "write_insns"]
ATTR_BODY_FNS = ["entry_at", "utf8_at", "attr_name_index", "attr_decode", "attr_encode"]


def module(e):
    top = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
        e.let("d", e.define()),
        e.option_type_let(),
    ]
    L = Lib(e, QUAL, "jvm-classfile")
    fn_names = [
        "cp_read",
        "cp_write",
        "pad_read",
        "pad_write",
        "tableswitch_len",
        "frame_has_stack",
        "frame_tag_check",
    ]
    m = Mirror(e, "cf", {name: e.v("fn_" + name) for name in fn_names}, big=True)
    head, schemas = iby_mirror.run_multi(m, [("cp", cp_entry), ("file", file_schema)])
    top += head
    top.append(e.let("g", e.call(e.fld(e.v("tmd"), "build"), e.v("cf_m"))))
    top += schemas["cp"]
    top.append(
        e.let(
            "cp_codec",
            e.call(e.fld(e.v("ibd"), "build"), e.rec(p("schema", e.v("cf_cp_s")), p("graph", e.v("g")))),
        )
    )
    # the custom nodes' functions and the helpers: all declared, then implemented (bodies lower the pool codec)
    f = functions(e, m)
    top += f.stmts
    _mutf8(e, top, L)
    top.append(e.finish(e.v("d")))
    top += schemas["file"]
    top.append(
        e.let("codec", e.call(e.fld(e.v("ibd"), "build"), e.rec(p("schema", e.v("cf_file_s")), p("graph", e.v("g")))))
    )
    # the attribute body union and the functions over the codec: a second set
    top.append(e.let("d2", e.define()))
    # Lib binds `d`: the second set is `d` to these statements, made in a block of their own
    blk = [e.let("d", e.v("d2"))]
    L.union(blk, "attr_body")
    for name in ATTRS:
        L.record(blk, "body_" + name)
        L.impl(blk, "body_" + name, p("v", e.call_m(e.v("g"), "type", m.h(ATTR_TYPES[name]))))
        L.variant(blk, "attr_body", name, "body_" + name)
    L.record(blk, "body_Other")
    L.impl(blk, "body_Other", p("name_index", e.mb.builtin("types", "ushort")), p("info", L.ubytes_t()))
    L.variant(blk, "attr_body", "Other", "body_Other")
    _pool_fns(e, blk, L, m)
    _attr_fns(e, blk, L, m)
    _codec_fns(e, blk, L, m)
    blk.append(e.finish(e.v("d")))
    blk.append(
        e.ret(
            e.rec(
                p("attr_body_t", L.UT("attr_body")),
                *[p("body_" + name, e.v("body_" + name + "_r")) for name in ATTRS + ["Other"]],
                *[p("attr_bodyv_" + name, e.v("attr_bodyv_" + name)) for name in ATTRS + ["Other"]],
                *[p(name, e.v(name)) for name in ATTR_BODY_FNS + CODEC_FNS],
            )
        )
    )
    top.append(e.let("k2", e.seq(*blk)))
    types = [p(name, e.call_m(e.v("g"), "type", m.h(name))) for name in list(m.records) + list(m.unions)]
    ctors = [
        p(f"{union}_{vname}", e.call_m(e.v("g"), "ctor", e.v(f"cf_v_{union}_{vname}")))
        for union, vs in m.unions.items()
        for vname, _ in vs
    ]
    top.append(
        e.ret(
            e.rec(
                p("types", e.rec(*types)),
                p("ctors", e.rec(*ctors)),
                p("error_type", e.fld(e.v("ibd"), "error", "type")),
                p("attr_names", e.str_list(*[e.s(name) for name in ATTRS])),
                p("mutf8_encode", e.v("mutf8_encode")),
                p("mutf8_decode", e.v("mutf8_decode")),
                *[p(name, e.fld(e.v("k2"), name)) for name in CODEC_FNS],
                p(
                    "attr",
                    e.rec(
                        p("body_type", e.fld(e.v("k2"), "attr_body_t")),
                        *[p(name, e.fld(e.v("k2"), name)) for name in ATTR_BODY_FNS],
                        p(
                            "bodies",
                            e.rec(
                                *[
                                    p(
                                        name,
                                        e.rec(
                                            p("type", e.fld(e.v("k2"), "body_" + name, "type")),
                                            p("variant", e.fld(e.v("k2"), "attr_bodyv_" + name)),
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
