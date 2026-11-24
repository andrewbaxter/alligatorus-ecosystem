"""The JVM instruction set (JVMS chapter 6) as data: `OPCODES` lists (mnemonic, opcode, shape), the shape naming
the operands that follow the opcode byte (jvm-classfile.atz's `Insn` union has a variant per mnemonic, its payload
the shape's value or record); `WIDE` the opcodes `wide` modifies, each then taking a 16-bit index (`iinc` a 16-bit
constant too). Reserved opcodes (`breakpoint`, `impdep1`, `impdep2`) are not instructions of a class file."""

NONE = "none"  # no operands
I8 = "i8"  # a signed byte (`bipush`)
I16 = "i16"  # a signed 16-bit value (`sipush`)
U8_CP = "u8_cp"  # a constant pool index of one byte (`ldc`)
U16_CP = "u16_cp"  # a constant pool index of two bytes
U8_LOCAL = "u8_local"  # a local variable index
IINC = "iinc"  # a local variable index and a signed byte
BRANCH16 = "branch16"  # a signed 16-bit branch offset
BRANCH32 = "branch32"  # a signed 32-bit branch offset
TABLESWITCH = "tableswitch"
LOOKUPSWITCH = "lookupswitch"
INVOKEINTERFACE = "invokeinterface"  # an index, a count and a zero byte
INVOKEDYNAMIC = "invokedynamic"  # an index and two zero bytes
NEWARRAY = "newarray"  # an array type code
MULTIANEWARRAY = "multianewarray"  # an index and a dimension count
WIDE = "wide"  # a modified instruction

_NONE_OPS = [
    ("nop", 0),
    ("aconst_null", 1),
    ("iconst_m1", 2),
    *[(f"iconst_{i}", 3 + i) for i in range(6)],
    ("lconst_0", 9),
    ("lconst_1", 10),
    ("fconst_0", 11),
    ("fconst_1", 12),
    ("fconst_2", 13),
    ("dconst_0", 14),
    ("dconst_1", 15),
    *[
        (f"{k}load_{i}", base + i)
        for k, base in [("i", 26), ("l", 30), ("f", 34), ("d", 38), ("a", 42)]
        for i in range(4)
    ],
    *[(f"{k}aload", 46 + n) for n, k in enumerate("ilfdabcs")],
    *[
        (f"{k}store_{i}", base + i)
        for k, base in [("i", 59), ("l", 63), ("f", 67), ("d", 71), ("a", 75)]
        for i in range(4)
    ],
    *[(f"{k}astore", 79 + n) for n, k in enumerate("ilfdabcs")],
    ("pop", 87),
    ("pop2", 88),
    ("dup", 89),
    ("dup_x1", 90),
    ("dup_x2", 91),
    ("dup2", 92),
    ("dup2_x1", 93),
    ("dup2_x2", 94),
    ("swap", 95),
    *[
        (f"{k}{op}", base + n)
        for op, base in [("add", 96), ("sub", 100), ("mul", 104), ("div", 108), ("rem", 112), ("neg", 116)]
        for n, k in enumerate("ilfd")
    ],
    *[
        (f"{k}{op}", base + n)
        for op, base in [("shl", 120), ("shr", 122), ("ushr", 124), ("and", 126), ("or", 128), ("xor", 130)]
        for n, k in enumerate("il")
    ],
    ("i2l", 133),
    ("i2f", 134),
    ("i2d", 135),
    ("l2i", 136),
    ("l2f", 137),
    ("l2d", 138),
    ("f2i", 139),
    ("f2l", 140),
    ("f2d", 141),
    ("d2i", 142),
    ("d2l", 143),
    ("d2f", 144),
    ("i2b", 145),
    ("i2c", 146),
    ("i2s", 147),
    ("lcmp", 148),
    ("fcmpl", 149),
    ("fcmpg", 150),
    ("dcmpl", 151),
    ("dcmpg", 152),
    *[(f"{k}return", 172 + n) for n, k in enumerate("ilfda")],
    ("return", 177),
    ("arraylength", 190),
    ("athrow", 191),
    ("monitorenter", 194),
    ("monitorexit", 195),
]

_LOCAL_OPS = (
    [(f"{k}load", 21 + n) for n, k in enumerate("ilfda")]
    + [(f"{k}store", 54 + n) for n, k in enumerate("ilfda")]
    + [("ret", 169)]
)

OPCODES = (
    [(name, op, NONE) for name, op in _NONE_OPS]
    + [("bipush", 16, I8), ("sipush", 17, I16), ("ldc", 18, U8_CP)]
    + [
        (name, op, U16_CP)
        for name, op in [
            ("ldc_w", 19),
            ("ldc2_w", 20),
            ("getstatic", 178),
            ("putstatic", 179),
            ("getfield", 180),
            ("putfield", 181),
            ("invokevirtual", 182),
            ("invokespecial", 183),
            ("invokestatic", 184),
            ("new", 187),
            ("anewarray", 189),
            ("checkcast", 192),
            ("instanceof", 193),
        ]
    ]
    + [(name, op, U8_LOCAL) for name, op in _LOCAL_OPS]
    + [("iinc", 132, IINC)]
    + [
        (name, op, BRANCH16)
        for name, op in [
            ("ifeq", 153),
            ("ifne", 154),
            ("iflt", 155),
            ("ifge", 156),
            ("ifgt", 157),
            ("ifle", 158),
            ("if_icmpeq", 159),
            ("if_icmpne", 160),
            ("if_icmplt", 161),
            ("if_icmpge", 162),
            ("if_icmpgt", 163),
            ("if_icmple", 164),
            ("if_acmpeq", 165),
            ("if_acmpne", 166),
            ("goto", 167),
            ("jsr", 168),
            ("ifnull", 198),
            ("ifnonnull", 199),
        ]
    ]
    + [("goto_w", 200, BRANCH32), ("jsr_w", 201, BRANCH32)]
    + [
        ("tableswitch", 170, TABLESWITCH),
        ("lookupswitch", 171, LOOKUPSWITCH),
        ("invokeinterface", 185, INVOKEINTERFACE),
        ("invokedynamic", 186, INVOKEDYNAMIC),
        ("newarray", 188, NEWARRAY),
        ("multianewarray", 197, MULTIANEWARRAY),
        ("wide", 196, WIDE),
    ]
)

# The instructions `wide` modifies: (mnemonic, opcode); `iinc` is the one with a constant.
WIDE_OPS = _LOCAL_OPS + [("iinc", 132)]

BY_NAME = {name: (op, shape) for name, op, shape in OPCODES}
assert len(BY_NAME) == len(OPCODES)
assert len({op for _, op, _ in OPCODES}) == len(OPCODES)
