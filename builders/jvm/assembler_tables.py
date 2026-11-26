"""Tables and generators the assembler builder (asm.py) uses: the stack effect of every no-operand instruction, the
JVM constants an assembler's users name (access flags, method handle kinds, array type codes), and a balanced
if-tree over an int (`int_switch`), the form a `match` over opcodes takes in the language, where `match` is for
unions."""

from . import opcodes

OP = {name: opcode for name, opcode, _ in opcodes.OPCODES}

ACCESS = {
    "public": 0x0001,
    "private": 0x0002,
    "protected": 0x0004,
    "static": 0x0008,
    "final": 0x0010,
    "super": 0x0020,
    "synchronized": 0x0020,
    "volatile": 0x0040,
    "bridge": 0x0040,
    "transient": 0x0080,
    "varargs": 0x0080,
    "native": 0x0100,
    "interface": 0x0200,
    "abstract": 0x0400,
    "strict": 0x0800,
    "synthetic": 0x1000,
    "annotation": 0x2000,
    "enum": 0x4000,
}

HANDLE_KINDS = {
    "get_field": 1,
    "get_static": 2,
    "put_field": 3,
    "put_static": 4,
    "invoke_virtual": 5,
    "invoke_static": 6,
    "invoke_special": 7,
    "new_invoke_special": 8,
    "invoke_interface": 9,
}

# `newarray` type codes and the array descriptors they make
ARRAY_TYPES = {"boolean": 4, "char": 5, "float": 6, "double": 7, "byte": 8, "short": 9, "int": 10, "long": 11}
ARRAY_DESCRIPTORS = {4: "[Z", 5: "[C", 6: "[F", 7: "[D", 8: "[B", 9: "[S", 10: "[I", 11: "[J"}

# The verification types the four letters of an arithmetic family stand for.
LETTER = {"i": "int", "l": "long", "f": "float", "d": "double"}

RETURNS = {OP[name] for name in ["ireturn", "lreturn", "freturn", "dreturn", "areturn", "return"]}
TERMINAL = RETURNS | {OP["athrow"]}
CONDITIONAL_JUMPS = {
    OP[name]
    for name in [
        "ifeq",
        "ifne",
        "iflt",
        "ifge",
        "ifgt",
        "ifle",
        "if_icmpeq",
        "if_icmpne",
        "if_icmplt",
        "if_icmpge",
        "if_icmpgt",
        "if_icmple",
        "if_acmpeq",
        "if_acmpne",
        "ifnull",
        "ifnonnull",
    ]
}
# the condition's inverse, for a conditional jump widened to a goto_w
INVERSE = {}
for _condition, _inverse in [
    ("ifeq", "ifne"),
    ("iflt", "ifge"),
    ("ifgt", "ifle"),
    ("if_icmpeq", "if_icmpne"),
    ("if_icmplt", "if_icmpge"),
    ("if_icmpgt", "if_icmple"),
    ("if_acmpeq", "if_acmpne"),
    ("ifnull", "ifnonnull"),
]:
    INVERSE[OP[_condition]] = OP[_inverse]
    INVERSE[OP[_inverse]] = OP[_condition]


def no_operand_effects():
    """opcode -> the effect of a no-operand instruction on the frame, as a tuple:
    ("push", T): a constant of type T; ("load_n", T, n): local n (T None: its own type) pushed;
    ("store_n", n): the top stored in local n; ("aload", T): array element load (T None: the array's element type);
    ("astore",): array element store; ("binary", T): two operands to one of type T; ("unary", T): one to one;
    ("compare",): two operands to an int; ("pop", n): n stack slots; ("dup", name): a dup form;
    ("return",), ("athrow",): leaving; ("arraylength",); ("monitor",); ("nop",)."""
    out = {}
    out[OP["nop"]] = ("nop",)
    out[OP["aconst_null"]] = ("push", "null")
    for name in ["iconst_m1", *[f"iconst_{i}" for i in range(6)]]:
        out[OP[name]] = ("push", "int")
    for name in ["lconst_0", "lconst_1"]:
        out[OP[name]] = ("push", "long")
    for name in ["fconst_0", "fconst_1", "fconst_2"]:
        out[OP[name]] = ("push", "float")
    for name in ["dconst_0", "dconst_1"]:
        out[OP[name]] = ("push", "double")
    for letter, type_name in [("i", "int"), ("l", "long"), ("f", "float"), ("d", "double"), ("a", None)]:
        for i in range(4):
            out[OP[f"{letter}load_{i}"]] = ("load_n", type_name, i)
            out[OP[f"{letter}store_{i}"]] = ("store_n", i)
    for letter, type_name in [
        ("i", "int"),
        ("l", "long"),
        ("f", "float"),
        ("d", "double"),
        ("a", None),
        ("b", "int"),
        ("c", "int"),
        ("s", "int"),
    ]:
        out[OP[f"{letter}aload"]] = ("aload", type_name)
        out[OP[f"{letter}astore"]] = ("astore",)
    out[OP["pop"]] = ("pop", 1)
    out[OP["pop2"]] = ("pop", 2)
    for name in ["dup", "dup_x1", "dup_x2", "dup2", "dup2_x1", "dup2_x2", "swap"]:
        out[OP[name]] = ("dup", name)
    for operation in ["add", "sub", "mul", "div", "rem"]:
        for letter, type_name in LETTER.items():
            out[OP[f"{letter}{operation}"]] = ("binary", type_name)
    for letter, type_name in LETTER.items():
        out[OP[f"{letter}neg"]] = ("unary", type_name)
    for operation in ["shl", "shr", "ushr", "and", "or", "xor"]:
        for letter in "il":
            out[OP[f"{letter}{operation}"]] = ("binary", LETTER[letter])
    for name, type_name in [
        ("i2l", "long"),
        ("i2f", "float"),
        ("i2d", "double"),
        ("l2i", "int"),
        ("l2f", "float"),
        ("l2d", "double"),
        ("f2i", "int"),
        ("f2l", "long"),
        ("f2d", "double"),
        ("d2i", "int"),
        ("d2l", "long"),
        ("d2f", "float"),
        ("i2b", "int"),
        ("i2c", "int"),
        ("i2s", "int"),
    ]:
        out[OP[name]] = ("unary", type_name)
    for name in ["lcmp", "fcmpl", "fcmpg", "dcmpl", "dcmpg"]:
        out[OP[name]] = ("compare",)
    for name in ["ireturn", "lreturn", "freturn", "dreturn", "areturn", "return"]:
        out[OP[name]] = ("return",)
    out[OP["arraylength"]] = ("arraylength",)
    out[OP["athrow"]] = ("athrow",)
    for name in ["monitorenter", "monitorexit"]:
        out[OP[name]] = ("monitor",)
    assert set(out) == {opcode for _, opcode, shape in opcodes.OPCODES if shape == opcodes.NONE}, set(out) ^ {
        opcode for _, opcode, shape in opcodes.OPCODES if shape == opcodes.NONE
    }
    return out


def int_switch(builder, value, cases, default):
    """A balanced if-tree testing the int expression `value` (a variable: it is repeated) against the keys of `cases`
    (int -> expression), `default` for any other value. Depth is logarithmic in the number of cases."""
    keys = sorted(cases)

    def build(low, high):
        if low > high:
            return default
        middle = (low + high) // 2
        key = keys[middle]
        if low == high:
            return builder.if_else(builder.equal(value, builder.int_of(key)), cases[key], default)
        return builder.if_else(
            builder.equal(value, builder.int_of(key)),
            cases[key],
            builder.if_else(
                builder.module_builder.operator_lt(value, builder.int_of(key)),
                build(low, middle - 1),
                build(middle + 1, high),
            ),
        )

    return build(0, len(keys) - 1)
