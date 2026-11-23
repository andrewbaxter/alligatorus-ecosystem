"""f80-test.atz: an llvm app exercising x87 80-bit floats (`f80`), strict functions and inline asm; it prints one
line per check. `f80` is the x86_64 extension's (llvm-x86_64.atz). f80 values print as their 10 value bytes, sign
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
`f80-test-err-plain.atz` adds two f80 in a plain function, which must fail to build; `f80-test-err-core.atz` takes
`f80` from the target instead of the extension, which must fail to build too."""

from ..core import values
from ..root_mode import APP, root_mode_finish
from .app import llvm_setup, main_func
from .. import target_mb as tm
from . import llvm_x86_64

ERR_PLAIN = "err_plain"
# the app taking `f80` from the target itself, which has none (it is the x86_64 extension's)
ERR_CORE = "err_core"

CW_NEAREST = 0x037F
CW_DOWN = 0x077F
CW_UP = 0x0B7F
CW_CHOP = 0x0F7F
CW_PC53 = 0x027F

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


def _lo(builder, name):
    return builder.lower(builder.use(name))


def _fn_t(builder, llvm, params, ret):
    return builder.call(
        builder.field(llvm, "fn"),
        builder.record(
            builder.entry("params", builder.tuple(*[builder.use(p) for p in params])),
            builder.entry("ret", builder.use(ret)),
        ),
    )


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    llvm = builder.use("llvm")
    for t in TYPES:
        top.append(builder.let("t_" + t, builder.field(llvm, t)))
    top.append(builder.let("x86", builder.import_local("x86", llvm_x86_64.FILE)))
    top.append(builder.let("t_f80", builder.field(llvm if mode == ERR_CORE else builder.use("x86"), "f80")))
    for t in ["u8", "u16", "u32", "f80"]:
        top.append(builder.let("t_p" + t, builder.call(builder.field(llvm, "ptr"), builder.use("t_" + t))))
    sigs = [
        ("main_fn_t", [], "t_i32"),
        ("p80_fn_t", ["t_pu8"], "t_void"),
        ("div_fn_t", ["t_u16", "t_f80", "t_f80"], "t_f80"),
        ("cw_fn_t", ["t_u16"], "t_void"),
        ("trunc_fn_t", ["t_u16", "t_f80"], "t_f32"),
        ("un_fn_t", ["t_f80"], "t_f80"),
        ("bin_fn_t", ["t_f80", "t_f80"], "t_f80"),
        ("cmp_fn_t", ["t_f80", "t_f80"], "t_i32"),
        ("i2f_fn_t", ["t_i64"], "t_f80"),
        ("f2i_fn_t", ["t_f80"], "t_i64"),
        ("d2f_fn_t", ["t_f64"], "t_f80"),
        ("dd_fn_t", ["t_f64", "t_f64"], "t_f64"),
        ("ff_fn_t", ["t_f32", "t_f32"], "t_f32"),
        ("asm_cw_fn_t", ["t_pu16"], "t_void"),
        ("plain_fn_t", ["t_f80", "t_f80"], "t_f80"),
        ("if_fn_t", ["t_i64", "t_f80"], "t_f80"),
    ]
    for name, params, ret in sigs:
        top.append(builder.let(name, _fn_t(builder, llvm, params, ret)))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("ptr_cast", builder.field(llvm, "ptr_cast")))
    printf = builder.lower(builder.field(builder.use("c"), "printf"))

    def pf(fmt, *args):
        return builder.call(printf, builder.tuple(_lo(builder, fmt), *args))

    def cstr(bind, text):
        top.append(builder.let(bind, builder.call_method(builder.use("ll"), "cstr", builder.string(text))))

    def decl(bind, kind, *fields):
        top.append(builder.let(bind, builder.call(builder.field(llvm, kind), builder.record(*fields))))

    def init(form, *args):
        return builder.call(builder.field(llvm, "init_" + form), args[0] if args else builder.tuple())

    def func(name, params, fn_t, body_, kind):
        decl(
            name,
            kind,
            *tm.function_definition_fields(builder, builder.use("ll"), name, params, builder.use(fn_t), body_),
        )

    def asm(bind, text, constraints, fn_t, indirect):
        decl(
            bind,
            "asm_fn",
            builder.entry("text", builder.string(text)),
            builder.entry("constraints", builder.string(constraints)),
            builder.entry("ty", builder.use(fn_t)),
            builder.entry(
                "indirect", builder.list_new(builder.module_builder.types_int(), *[builder.int_of(i) for i in indirect])
            ),
        )

    def glob(name, ty_name, init_):
        decl(
            name,
            "global_def",
            builder.entry("mod", builder.use("ll")),
            builder.entry("name", builder.string(name)),
            builder.entry("ty", builder.use(ty_name)),
            builder.entry("init", init_),
        )

    def ptr(value, to):
        return tm.convert(builder, _lo(builder, "ptr_cast"), value, _lo(builder, to))

    def f80(v):
        return builder.module_builder.as_(v, _lo(builder, "t_f80"))

    def u16(v):
        return builder.module_builder.as_(builder.number(v), _lo(builder, "t_u16"))

    def call(fn, *args):
        return builder.call(_lo(builder, fn), args[0] if len(args) == 1 else builder.tuple(*args))

    if mode == ERR_PLAIN:
        func(
            "plain",
            ["a", "b"],
            "plain_fn_t",
            builder.module_builder.operator_add(builder.use("a"), builder.use("b")),
            "func_fn",
        )
        top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
        return top

    # Scratch globals: the f80 being printed, an f32 result, the control word fldcw loads and the one fnstcw stores.
    glob("g_f", "t_f80", init("zero"))
    glob("g_s", "t_f32", init("zero"))
    glob("g_cw", "t_u16", init("zero"))
    glob("g_cwr", "t_u16", init("zero"))
    glob("g_init", "t_f80", init("float", builder.number(0.1)))
    # A constant f80 list (its literals encoded by the factory's host code): its declaration points to the data.
    decl(
        "tbl",
        "const_list",
        builder.entry("mod", builder.use("ll")),
        builder.entry("name", builder.string("tbl")),
        builder.entry("elem", builder.use("t_f80")),
        builder.entry(
            "values", init("floats", builder.list_new(builder.types_double(), *[builder.number(v) for v in LIST]))
        ),
    )
    top.append(
        builder.let("f80_size", builder.call(builder.field(builder.use("values"), "size"), builder.use("t_f80")))
    )
    top.append(
        builder.let("f80_align", builder.call(builder.field(builder.use("values"), "align"), builder.use("t_f80")))
    )

    asm("fldcw", "fldcw $0", "*m,~{fpcr},~{memory}", "asm_cw_fn_t", [0])
    asm("fnstcw", "fnstcw $0", "=*m,~{memory}", "asm_cw_fn_t", [0])
    asm("fsin", "fsin", "={st},0", "un_fn_t", [])
    asm("fyl2x", "fyl2x", "={st},0,{st(1)},~{st(1)}", "bin_fn_t", [])

    cstr("s_x2", "%02x")
    cstr("s_x8", "%08x\n")
    cstr("s_d", "%d\n")
    cstr("s_ld", "%lld\n")
    cstr("s_nl", "\n")

    # p80(label): prints the label and g_f's value bytes, most significant first.
    pb = ptr(_lo(builder, "g_f"), "t_pu8")
    func(
        "p80",
        ["label"],
        "p80_fn_t",
        builder.sequence(
            builder.call(printf, builder.tuple(builder.use("label"))),
            *[
                pf(
                    "s_x2",
                    builder.call(
                        builder.field(tm.pointer_at(builder, pb, builder.number(i)), "wrap"), _lo(builder, "t_i32")
                    ),
                )
                for i in range(9, -1, -1)
            ],
            pf("s_nl"),
        ),
        "func_fn",
    )

    def load_cw(cw):
        return [
            builder.module_builder.set(_lo(builder, "g_cw"), cw),
            call("fldcw", ptr(_lo(builder, "g_cw"), "t_pu16")),
        ]

    restore = load_cw(u16(CW_NEAREST))
    # Strict functions: each loads its control word, computes, and restores round-to-nearest/64-bit precision.
    func(
        "div_cw",
        ["cw", "a", "b"],
        "div_fn_t",
        builder.sequence(
            *load_cw(builder.use("cw")),
            builder.let("r", builder.module_builder.operator_div(builder.use("a"), builder.use("b"))),
            *restore,
            builder.return_(builder.use("r")),
        ),
        "func_strict_fn",
    )
    func(
        "cw_read",
        ["cw"],
        "cw_fn_t",
        builder.sequence(*load_cw(builder.use("cw")), call("fnstcw", ptr(_lo(builder, "g_cwr"), "t_pu16")), *restore),
        "func_strict_fn",
    )
    func(
        "trunc_cw",
        ["cw", "a"],
        "trunc_fn_t",
        builder.sequence(
            *load_cw(builder.use("cw")),
            builder.let("r", builder.call(builder.field(builder.use("a"), "to_float"), _lo(builder, "t_f32"))),
            *restore,
            builder.return_(builder.use("r")),
        ),
        "func_strict_fn",
    )
    func(
        "lt",
        ["a", "b"],
        "cmp_fn_t",
        builder.if_else(
            builder.module_builder.operator_lt(builder.use("a"), builder.use("b")),
            builder.module_builder.as_(builder.number(1), _lo(builder, "t_i32")),
            builder.module_builder.as_(builder.number(0), _lo(builder, "t_i32")),
        ),
        "func_strict_fn",
    )
    func(
        "i2f", ["v"], "i2f_fn_t", builder.module_builder.as_(builder.use("v"), _lo(builder, "t_f80")), "func_strict_fn"
    )
    func(
        "f2i",
        ["v"],
        "f2i_fn_t",
        builder.call(builder.field(builder.use("v"), "trunc"), _lo(builder, "t_i64")),
        "func_strict_fn",
    )
    func(
        "d2f", ["v"], "d2f_fn_t", builder.module_builder.as_(builder.use("v"), _lo(builder, "t_f80")), "func_strict_fn"
    )
    # -((a * b - a) / b + a % b): every f80 operator in one strict function.
    func(
        "mix",
        ["a", "b"],
        "bin_fn_t",
        builder.module_builder.operator_neg(
            builder.module_builder.operator_add(
                builder.module_builder.operator_div(
                    builder.module_builder.operator_sub(
                        builder.module_builder.operator_mul(builder.use("a"), builder.use("b")), builder.use("a")
                    ),
                    builder.use("b"),
                ),
                builder.module_builder.operator_mod(builder.use("a"), builder.use("b")),
            )
        ),
        "func_strict_fn",
    )
    # An i64 operand widens to the f80 (its 64-bit mantissa holds every i64).
    func(
        "imix",
        ["a", "b"],
        "if_fn_t",
        builder.module_builder.operator_add(builder.use("a"), builder.use("b")),
        "func_strict_fn",
    )
    func(
        "dd",
        ["a", "b"],
        "dd_fn_t",
        builder.module_builder.operator_div(builder.use("a"), builder.use("b")),
        "func_strict_fn",
    )
    func(
        "ff",
        ["a", "b"],
        "ff_fn_t",
        builder.module_builder.operator_div(builder.use("a"), builder.use("b")),
        "func_strict_fn",
    )

    labels = []

    def label(text):
        bind = "s_l" + str(len(labels))
        labels.append(bind)
        cstr(bind, text + " ")
        return bind

    body = []

    def show(text, value):
        body.append(builder.module_builder.set(_lo(builder, "g_f"), value))
        body.append(call("p80", _lo(builder, label(text))))

    def show_f32(text, value):
        body.append(builder.module_builder.set(_lo(builder, "g_s"), value))
        body.append(builder.call(printf, builder.tuple(_lo(builder, label(text)))))
        body.append(pf("s_x8", tm.pointer_at(builder, ptr(_lo(builder, "g_s"), "t_pu32"), builder.number(0))))

    for name, v in CONSTANTS:
        show("const " + name, f80(builder.number(v)))
    show("const inf", f80(builder.module_builder.operator_div(builder.number(1.0), builder.number(0.0))))
    show("const -inf", f80(builder.module_builder.operator_div(builder.number(-1.0), builder.number(0.0))))
    inf = builder.module_builder.operator_div(builder.number(1.0), builder.number(0.0))
    show(
        "const nan",
        f80(
            builder.module_builder.operator_sub(
                inf, builder.module_builder.operator_div(builder.number(1.0), builder.number(0.0))
            )
        ),
    )
    show("zero", builder.call(builder.lower(builder.field(builder.use("values"), "zero")), _lo(builder, "t_f80")))
    show("global", _lo(builder, "g_init"))
    for i in range(len(LIST)):
        show("list " + str(i), tm.pointer_at(builder, ptr(_lo(builder, "tbl"), "t_pf80"), builder.number(i)))
    body.append(builder.call(printf, builder.tuple(_lo(builder, label("size")))))
    body.append(pf("s_d", builder.module_builder.as_(_lo(builder, "f80_size"), _lo(builder, "t_i32"))))
    body.append(builder.call(printf, builder.tuple(_lo(builder, label("align")))))
    body.append(pf("s_d", builder.module_builder.as_(_lo(builder, "f80_align"), _lo(builder, "t_i32"))))
    cws = [("nearest", CW_NEAREST), ("down", CW_DOWN), ("up", CW_UP), ("chop", CW_CHOP), ("pc53", CW_PC53)]
    for cw_name, cw in cws:
        show("1/3 " + cw_name, call("div_cw", u16(cw), f80(builder.number(1)), f80(builder.number(3))))
        show("-2/3 " + cw_name, call("div_cw", u16(cw), f80(builder.number(-2)), f80(builder.number(3))))
    body.append(call("cw_read", u16(CW_CHOP)))
    body.append(builder.call(printf, builder.tuple(_lo(builder, label("fnstcw")))))
    body.append(pf("s_d", builder.call(builder.field(_lo(builder, "g_cwr"), "wrap"), _lo(builder, "t_i32"))))
    third_down = call("div_cw", u16(CW_DOWN), f80(builder.number(1)), f80(builder.number(3)))
    third_up = call("div_cw", u16(CW_UP), f80(builder.number(1)), f80(builder.number(3)))
    body.append(builder.call(printf, builder.tuple(_lo(builder, label("down<up")))))
    body.append(pf("s_d", call("lt", third_down, third_up)))
    body.append(builder.call(printf, builder.tuple(_lo(builder, label("up<down")))))
    body.append(pf("s_d", call("lt", third_up, third_down)))
    # 2^53 + 1 (made in target code: host numbers are doubles): no f64 holds it, an f80 does.
    big = builder.module_builder.operator_add(
        builder.module_builder.as_(builder.number(2.0**53), _lo(builder, "t_i64")), builder.number(1)
    )
    show("i2f", call("i2f", big))
    body.append(builder.call(printf, builder.tuple(_lo(builder, label("f2i")))))
    body.append(pf("s_ld", call("f2i", call("i2f", big))))
    show("d2f", call("d2f", builder.module_builder.as_(builder.number(0.1), _lo(builder, "t_f64"))))
    third = call("div_cw", u16(CW_NEAREST), f80(builder.number(1)), f80(builder.number(3)))
    for cw_name, cw in [("nearest", CW_NEAREST), ("down", CW_DOWN), ("up", CW_UP)]:
        show_f32("f32 " + cw_name, call("trunc_cw", u16(cw), third))
    show("fsin 1", call("fsin", f80(builder.number(1))))
    show("fsin 3", call("fsin", f80(builder.number(3))))
    show("fyl2x", call("fyl2x", f80(builder.number(10)), f80(builder.number(1))))
    show("mix", call("mix", f80(builder.number(7)), f80(builder.number(3))))
    body.append(
        builder.module_builder.set(
            _lo(builder, "g_s"),
            call(
                "ff",
                builder.module_builder.as_(builder.number(1), _lo(builder, "t_f32")),
                builder.module_builder.as_(builder.number(3), _lo(builder, "t_f32")),
            ),
        )
    )
    body.append(builder.call(printf, builder.tuple(_lo(builder, label("f32 div")))))
    body.append(pf("s_x8", tm.pointer_at(builder, ptr(_lo(builder, "g_s"), "t_pu32"), builder.number(0))))
    show(
        "f64 div",
        call(
            "d2f",
            call(
                "dd",
                builder.module_builder.as_(builder.number(1), _lo(builder, "t_f64")),
                builder.module_builder.as_(builder.number(3), _lo(builder, "t_f64")),
            ),
        ),
    )
    show("i64+f80", call("imix", big, f80(builder.number(0.5))))
    body.append(builder.return_(builder.number(0)))
    top.append(main_func(builder, "ll", "main_fn_t", builder.sequence(*body)))
    top.append(root_mode_finish(APP if mode == ERR_CORE else mode, builder, builder.use("platform"), builder.use("ll")))
    return top
