"""f80_test.atz: an llvm app exercising x87 80-bit floats (`f80`), strict functions and inline asm; it prints one
line per check. `f80` is the x86_64 extension's (llvm_x86_64.atz). f80 values print as their 10 value bytes, sign
and exponent first (the `0xK` digits), f32 values as their 4 bytes, ints in decimal.

- constants: the `0xK` encoding of host doubles (zero, -0, a subnormal, the extremes, infinities, NaN), an f80
  global initializer, an f80 constant list (encoded by the host at run time of the list factory) and the type's zero,
  size and alignment;
- a strict function dividing under a control word it loads with `fldcw` (round to nearest, down, up, toward zero;
  53-bit precision), the control word read back with `fnstcw`, and a constrained comparison;
- conversions in a strict function: i64 to f80 and back, f64 to f80, f80 to f32 under rounding down and up;
- x87 stack asm: `fsin` and `fyl2x` on f80 operands;
- f32/f64 arithmetic in a strict function (constrained at every width).

The expected output comes from a C reference using `long double` and the same inline asm (not from this app).
`f80_test_error_plain.atz` adds two f80 in a plain function, which must fail to build; `f80_test_error_core.atz` takes
`f80` from the target instead of the extension, which must fail to build too."""

from ..core import values
from ..root_mode import APP, root_mode_finish
from .app import llvm_setup, main_function
from .. import target_builder
from . import llvm_x86_64

ERROR_PLAIN = "error_plain"
# the app taking `f80` from the target itself, which has none (it is the x86_64 extension's)
ERROR_CORE = "error_core"

CONTROL_WORD_NEAREST = 0x037F
CONTROL_WORD_DOWN = 0x077F
CONTROL_WORD_UP = 0x0B7F
CONTROL_WORD_CHOP = 0x0F7F
CONTROL_WORD_PRECISION_53 = 0x027F

CONSTANTS = [
    ("one", 1.0),
    ("negzero", -0.0),
    ("zero", 0.0),
    ("third", 1.0 / 3.0),
    ("neg", -2.5),
    ("max", 1.7976931348623157e308),
    ("minnorm", 2.2250738585072014e-308),
    ("minsub", 5e-324),
    ("sub", 1.5e-310),
]
LIST = [0.1, -3.0, 5e-324]
TYPES = ["i64", "u8", "u16", "u32", "f32", "f64", "void"]


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def _function_type(builder, llvm, parameter_types, result_type):
    return builder.call(
        builder.field(llvm, "function"),
        builder.record(
            builder.entry(
                "parameters", builder.tuple(*[builder.use(parameter_type) for parameter_type in parameter_types])
            ),
            builder.entry("return_type", builder.use(result_type)),
        ),
    )


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    llvm = builder.use("llvm")
    for type_name in TYPES:
        top.append(builder.let("type_" + type_name, builder.field(llvm, type_name)))
    top.append(builder.let("x86", builder.import_local("x86", llvm_x86_64.FILE)))
    top.append(builder.let("type_f80", builder.field(llvm if mode == ERROR_CORE else builder.use("x86"), "f80")))
    for type_name in ["u8", "u16", "u32", "f80"]:
        top.append(
            builder.let(
                "type_pointer_" + type_name,
                builder.call(builder.field(llvm, "pointer"), builder.use("type_" + type_name)),
            )
        )
    signatures = [
        ("main_function_type", [], "type_i32"),
        ("print_f80_function_type", ["type_pointer_u8"], "type_void"),
        ("divide_function_type", ["type_u16", "type_f80", "type_f80"], "type_f80"),
        ("control_word_function_type", ["type_u16"], "type_void"),
        ("truncate_function_type", ["type_u16", "type_f80"], "type_f32"),
        ("unary_function_type", ["type_f80"], "type_f80"),
        ("binary_function_type", ["type_f80", "type_f80"], "type_f80"),
        ("compare_function_type", ["type_f80", "type_f80"], "type_i32"),
        ("integer_to_f80_function_type", ["type_i64"], "type_f80"),
        ("f80_to_integer_function_type", ["type_f80"], "type_i64"),
        ("f64_to_f80_function_type", ["type_f64"], "type_f80"),
        ("divide_f64_function_type", ["type_f64", "type_f64"], "type_f64"),
        ("divide_f32_function_type", ["type_f32", "type_f32"], "type_f32"),
        ("asm_control_word_function_type", ["type_pointer_u16"], "type_void"),
        ("plain_function_type", ["type_f80", "type_f80"], "type_f80"),
        ("integer_f80_function_type", ["type_i64", "type_f80"], "type_f80"),
    ]
    for name, parameter_types, result_type in signatures:
        top.append(builder.let(name, _function_type(builder, llvm, parameter_types, result_type)))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("pointer_cast", builder.field(llvm, "pointer_cast")))
    printf = builder.lower(builder.field(builder.use("libc"), "printf"))

    def print_formatted(format_binding, *arguments):
        return builder.call(printf, builder.tuple(_lower_use(builder, format_binding), *arguments))

    def c_string(binding, text):
        top.append(
            builder.let(binding, builder.call_method(builder.use("llvm_module"), "c_string", builder.string(text)))
        )

    def declare(binding, kind, *fields):
        top.append(builder.let(binding, builder.call(builder.field(llvm, kind), builder.record(*fields))))

    def initializer(form, *args):
        return builder.call(builder.field(llvm, "initializer_" + form), args[0] if args else builder.tuple())

    def func(name, params, function_type, body_, kind):
        declare(
            name,
            kind,
            *target_builder.function_definition_fields(
                builder, builder.use("llvm_module"), name, params, builder.use(function_type), body_
            ),
        )

    def asm(binding, text, constraints, function_type, indirect):
        declare(
            binding,
            "asm_function",
            builder.entry("text", builder.string(text)),
            builder.entry("constraints", builder.string(constraints)),
            builder.entry("type", builder.use(function_type)),
            builder.entry(
                "indirect", builder.list_new(builder.module_builder.types_int(), *[builder.int_of(i) for i in indirect])
            ),
        )

    def global_definition(name, type_name, initializer_value):
        declare(
            name,
            "global_variable_definition",
            builder.entry("module", builder.use("llvm_module")),
            builder.entry("name", builder.string(name)),
            builder.entry("type", builder.use(type_name)),
            builder.entry("init", initializer_value),
        )

    def pointer(value, to):
        return target_builder.convert(builder, _lower_use(builder, "pointer_cast"), value, _lower_use(builder, to))

    def f80(value):
        return builder.module_builder.as_(value, _lower_use(builder, "type_f80"))

    def u16(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_u16"))

    def call(function_name, *args):
        return builder.call(_lower_use(builder, function_name), args[0] if len(args) == 1 else builder.tuple(*args))

    if mode == ERROR_PLAIN:
        func(
            "plain",
            ["left", "right"],
            "plain_function_type",
            builder.module_builder.operator_add(builder.use("left"), builder.use("right")),
            "internal_function",
        )
        top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
        return top

    # Scratch globals: the f80 being printed, an f32 result, the control word fldcw loads and the one fnstcw stores.
    global_definition("global_f80", "type_f80", initializer("zero"))
    global_definition("global_f32", "type_f32", initializer("zero"))
    global_definition("global_control_word", "type_u16", initializer("zero"))
    global_definition("global_control_word_read", "type_u16", initializer("zero"))
    global_definition("global_initialized", "type_f80", initializer("float", builder.number(0.1)))
    # A constant f80 list (its literals encoded by the factory's host code): its declaration points to the data.
    declare(
        "table",
        "const_list",
        builder.entry("module", builder.use("llvm_module")),
        builder.entry("name", builder.string("table")),
        builder.entry("element", builder.use("type_f80")),
        builder.entry(
            "values",
            initializer("floats", builder.list_new(builder.types_double(), *[builder.number(value) for value in LIST])),
        ),
    )
    top.append(
        builder.let("f80_size", builder.call(builder.field(builder.use("values"), "size"), builder.use("type_f80")))
    )
    top.append(
        builder.let(
            "f80_alignment", builder.call(builder.field(builder.use("values"), "alignment"), builder.use("type_f80"))
        )
    )

    asm("fldcw", "fldcw $0", "*m,~{fpcr},~{memory}", "asm_control_word_function_type", [0])
    asm("fnstcw", "fnstcw $0", "=*m,~{memory}", "asm_control_word_function_type", [0])
    asm("fsin", "fsin", "={st},0", "unary_function_type", [])
    asm("fyl2x", "fyl2x", "={st},0,{st(1)},~{st(1)}", "binary_function_type", [])

    c_string("string_hex_byte", "%02x")
    c_string("string_hex_word", "%08x\n")
    c_string("string_decimal", "%d\n")
    c_string("string_long_decimal", "%lld\n")
    c_string("string_newline", "\n")

    # print_f80(label): prints the label and global_f80's value bytes, most significant first.
    printed_bytes = pointer(_lower_use(builder, "global_f80"), "type_pointer_u8")
    func(
        "print_f80",
        ["label"],
        "print_f80_function_type",
        builder.sequence(
            builder.call(printf, builder.tuple(builder.use("label"))),
            *[
                print_formatted(
                    "string_hex_byte",
                    builder.call(
                        builder.field(target_builder.pointer_at(builder, printed_bytes, builder.number(i)), "wrap"),
                        _lower_use(builder, "type_i32"),
                    ),
                )
                for i in range(9, -1, -1)
            ],
            print_formatted("string_newline"),
        ),
        "internal_function",
    )

    def load_control_word(control_word):
        return [
            builder.module_builder.set(_lower_use(builder, "global_control_word"), control_word),
            call("fldcw", pointer(_lower_use(builder, "global_control_word"), "type_pointer_u16")),
        ]

    restore = load_control_word(u16(CONTROL_WORD_NEAREST))
    # Strict functions: each loads its control word, computes, and restores round-to-nearest/64-bit precision.
    func(
        "divide_control_word",
        ["control_word", "left", "right"],
        "divide_function_type",
        builder.sequence(
            *load_control_word(builder.use("control_word")),
            builder.let("result", builder.module_builder.operator_div(builder.use("left"), builder.use("right"))),
            *restore,
            builder.return_(builder.use("result")),
        ),
        "internal_strict_function",
    )
    func(
        "control_word_read",
        ["control_word"],
        "control_word_function_type",
        builder.sequence(
            *load_control_word(builder.use("control_word")),
            call("fnstcw", pointer(_lower_use(builder, "global_control_word_read"), "type_pointer_u16")),
            *restore,
        ),
        "internal_strict_function",
    )
    func(
        "truncate_control_word",
        ["control_word", "left"],
        "truncate_function_type",
        builder.sequence(
            *load_control_word(builder.use("control_word")),
            builder.let(
                "result", builder.call(builder.field(builder.use("left"), "to_float"), _lower_use(builder, "type_f32"))
            ),
            *restore,
            builder.return_(builder.use("result")),
        ),
        "internal_strict_function",
    )
    func(
        "less_than",
        ["left", "right"],
        "compare_function_type",
        builder.if_else(
            builder.module_builder.operator_lt(builder.use("left"), builder.use("right")),
            builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_i32")),
            builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32")),
        ),
        "internal_strict_function",
    )
    func(
        "i2f",
        ["value"],
        "integer_to_f80_function_type",
        builder.module_builder.as_(builder.use("value"), _lower_use(builder, "type_f80")),
        "internal_strict_function",
    )
    func(
        "f2i",
        ["value"],
        "f80_to_integer_function_type",
        builder.call(builder.field(builder.use("value"), "trunc"), _lower_use(builder, "type_i64")),
        "internal_strict_function",
    )
    func(
        "d2f",
        ["value"],
        "f64_to_f80_function_type",
        builder.module_builder.as_(builder.use("value"), _lower_use(builder, "type_f80")),
        "internal_strict_function",
    )
    # -((a * b - a) / b + a % b): every f80 operator in one strict function.
    func(
        "mix",
        ["left", "right"],
        "binary_function_type",
        builder.module_builder.operator_neg(
            builder.module_builder.operator_add(
                builder.module_builder.operator_div(
                    builder.module_builder.operator_sub(
                        builder.module_builder.operator_mul(builder.use("left"), builder.use("right")),
                        builder.use("left"),
                    ),
                    builder.use("right"),
                ),
                builder.module_builder.operator_mod(builder.use("left"), builder.use("right")),
            )
        ),
        "internal_strict_function",
    )
    # An i64 operand widens to the f80 (its 64-bit mantissa holds every i64).
    func(
        "integer_mix",
        ["left", "right"],
        "integer_f80_function_type",
        builder.module_builder.operator_add(builder.use("left"), builder.use("right")),
        "internal_strict_function",
    )
    func(
        "divide_f64",
        ["left", "right"],
        "divide_f64_function_type",
        builder.module_builder.operator_div(builder.use("left"), builder.use("right")),
        "internal_strict_function",
    )
    func(
        "divide_f32",
        ["left", "right"],
        "divide_f32_function_type",
        builder.module_builder.operator_div(builder.use("left"), builder.use("right")),
        "internal_strict_function",
    )

    labels = []

    def label(text):
        binding = "string_label_" + str(len(labels))
        labels.append(binding)
        c_string(binding, text + " ")
        return binding

    body = []

    def show(text, value):
        body.append(builder.module_builder.set(_lower_use(builder, "global_f80"), value))
        body.append(call("print_f80", _lower_use(builder, label(text))))

    def show_f32(text, value):
        body.append(builder.module_builder.set(_lower_use(builder, "global_f32"), value))
        body.append(builder.call(printf, builder.tuple(_lower_use(builder, label(text)))))
        body.append(
            print_formatted(
                "string_hex_word",
                target_builder.pointer_at(
                    builder, pointer(_lower_use(builder, "global_f32"), "type_pointer_u32"), builder.number(0)
                ),
            )
        )

    for name, value in CONSTANTS:
        show("const " + name, f80(builder.number(value)))
    show("const inf", f80(builder.module_builder.operator_div(builder.number(1.0), builder.number(0.0))))
    show("const -inf", f80(builder.module_builder.operator_div(builder.number(-1.0), builder.number(0.0))))
    infinity = builder.module_builder.operator_div(builder.number(1.0), builder.number(0.0))
    show(
        "const nan",
        f80(
            builder.module_builder.operator_sub(
                infinity, builder.module_builder.operator_div(builder.number(1.0), builder.number(0.0))
            )
        ),
    )
    show(
        "zero",
        builder.call(builder.lower(builder.field(builder.use("values"), "zero")), _lower_use(builder, "type_f80")),
    )
    show("global", _lower_use(builder, "global_initialized"))
    for i in range(len(LIST)):
        show(
            "list " + str(i),
            target_builder.pointer_at(
                builder, pointer(_lower_use(builder, "table"), "type_pointer_f80"), builder.number(i)
            ),
        )
    body.append(builder.call(printf, builder.tuple(_lower_use(builder, label("size")))))
    body.append(
        print_formatted(
            "string_decimal",
            builder.module_builder.as_(_lower_use(builder, "f80_size"), _lower_use(builder, "type_i32")),
        )
    )
    body.append(builder.call(printf, builder.tuple(_lower_use(builder, label("align")))))
    body.append(
        print_formatted(
            "string_decimal",
            builder.module_builder.as_(_lower_use(builder, "f80_alignment"), _lower_use(builder, "type_i32")),
        )
    )
    control_words = [
        ("nearest", CONTROL_WORD_NEAREST),
        ("down", CONTROL_WORD_DOWN),
        ("up", CONTROL_WORD_UP),
        ("chop", CONTROL_WORD_CHOP),
        ("pc53", CONTROL_WORD_PRECISION_53),
    ]
    for control_word_name, control_word in control_words:
        show(
            "1/3 " + control_word_name,
            call("divide_control_word", u16(control_word), f80(builder.number(1)), f80(builder.number(3))),
        )
        show(
            "-2/3 " + control_word_name,
            call("divide_control_word", u16(control_word), f80(builder.number(-2)), f80(builder.number(3))),
        )
    body.append(call("control_word_read", u16(CONTROL_WORD_CHOP)))
    body.append(builder.call(printf, builder.tuple(_lower_use(builder, label("fnstcw")))))
    body.append(
        print_formatted(
            "string_decimal",
            builder.call(
                builder.field(_lower_use(builder, "global_control_word_read"), "wrap"), _lower_use(builder, "type_i32")
            ),
        )
    )
    third_down = call("divide_control_word", u16(CONTROL_WORD_DOWN), f80(builder.number(1)), f80(builder.number(3)))
    third_up = call("divide_control_word", u16(CONTROL_WORD_UP), f80(builder.number(1)), f80(builder.number(3)))
    body.append(builder.call(printf, builder.tuple(_lower_use(builder, label("down<up")))))
    body.append(print_formatted("string_decimal", call("less_than", third_down, third_up)))
    body.append(builder.call(printf, builder.tuple(_lower_use(builder, label("up<down")))))
    body.append(print_formatted("string_decimal", call("less_than", third_up, third_down)))
    # 2^53 + 1 (made in target code: host numbers are doubles): no f64 holds it, an f80 does.
    big = builder.module_builder.operator_add(
        builder.module_builder.as_(builder.number(2.0**53), _lower_use(builder, "type_i64")), builder.number(1)
    )
    show("i2f", call("i2f", big))
    body.append(builder.call(printf, builder.tuple(_lower_use(builder, label("f2i")))))
    body.append(print_formatted("string_long_decimal", call("f2i", call("i2f", big))))
    show("d2f", call("d2f", builder.module_builder.as_(builder.number(0.1), _lower_use(builder, "type_f64"))))
    third = call("divide_control_word", u16(CONTROL_WORD_NEAREST), f80(builder.number(1)), f80(builder.number(3)))
    for control_word_name, control_word in [
        ("nearest", CONTROL_WORD_NEAREST),
        ("down", CONTROL_WORD_DOWN),
        ("up", CONTROL_WORD_UP),
    ]:
        show_f32("f32 " + control_word_name, call("truncate_control_word", u16(control_word), third))
    show("fsin 1", call("fsin", f80(builder.number(1))))
    show("fsin 3", call("fsin", f80(builder.number(3))))
    show("fyl2x", call("fyl2x", f80(builder.number(10)), f80(builder.number(1))))
    show("mix", call("mix", f80(builder.number(7)), f80(builder.number(3))))
    body.append(
        builder.module_builder.set(
            _lower_use(builder, "global_f32"),
            call(
                "divide_f32",
                builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_f32")),
                builder.module_builder.as_(builder.number(3), _lower_use(builder, "type_f32")),
            ),
        )
    )
    body.append(builder.call(printf, builder.tuple(_lower_use(builder, label("f32 div")))))
    body.append(
        print_formatted(
            "string_hex_word",
            target_builder.pointer_at(
                builder, pointer(_lower_use(builder, "global_f32"), "type_pointer_u32"), builder.number(0)
            ),
        )
    )
    show(
        "f64 div",
        call(
            "d2f",
            call(
                "divide_f64",
                builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_f64")),
                builder.module_builder.as_(builder.number(3), _lower_use(builder, "type_f64")),
            ),
        ),
    )
    show("i64+f80", call("integer_mix", big, f80(builder.number(0.5))))
    body.append(builder.return_(builder.number(0)))
    top.append(main_function(builder, "llvm_module", "main_function_type", builder.sequence(*body)))
    top.append(
        root_mode_finish(
            APP if mode == ERROR_CORE else mode, builder, builder.use("platform"), builder.use("llvm_module")
        )
    )
    return top
