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
from ..apps import llvm_setup, main_func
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


def _lo(e, name):
    return e.lower(e.v(name))


def _fn_t(e, llvm, params, ret):
    return e.call(
        e.fld(llvm, "fn"),
        e.rec(e.p("params", e.tup(*[e.v(p) for p in params])), e.p("ret", e.v(ret))),
    )


def module(e, mode=APP):
    top = []
    llvm_setup(e, top)
    llvm = e.v("llvm")
    for t in TYPES:
        top.append(e.let("t_" + t, e.fld(llvm, t)))
    top.append(e.let("x86", e.import_local("x86", llvm_x86_64.FILE)))
    top.append(e.let("t_f80", e.fld(llvm if mode == ERR_CORE else e.v("x86"), "f80")))
    for t in ["u8", "u16", "u32", "f80"]:
        top.append(e.let("t_p" + t, e.call(e.fld(llvm, "ptr"), e.v("t_" + t))))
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
        top.append(e.let(name, _fn_t(e, llvm, params, ret)))
    top.append(e.let("values", e.import_local("values", values.FILE)))
    top.append(e.let("ptr_cast", e.fld(llvm, "ptr_cast")))
    printf = e.lower(e.fld(e.v("c"), "printf"))

    def pf(fmt, *args):
        return e.call(printf, e.tup(_lo(e, fmt), *args))

    def cstr(bind, text):
        top.append(e.let(bind, e.call_m(e.v("ll"), "cstr", e.s(text))))

    def decl(bind, kind, *fields):
        top.append(e.let(bind, e.call(e.fld(llvm, kind), e.rec(*fields))))

    def init(form, *args):
        return e.call(e.fld(llvm, "init_" + form), args[0] if args else e.tup())

    def func(name, params, fn_t, body_, kind):
        decl(name, kind, *tm.fn_def_fields(e, e.v("ll"), name, params, e.v(fn_t), body_))

    def asm(bind, text, constraints, fn_t, indirect):
        decl(
            bind,
            "asm_fn",
            e.p("text", e.s(text)),
            e.p("constraints", e.s(constraints)),
            e.p("ty", e.v(fn_t)),
            e.p("indirect", e.list_new(e.mb.types_int(), *[e.int_of(i) for i in indirect])),
        )

    def glob(name, ty_name, init_):
        decl(
            name,
            "global_def",
            e.p("mod", e.v("ll")),
            e.p("name", e.s(name)),
            e.p("ty", e.v(ty_name)),
            e.p("init", init_),
        )

    def ptr(value, to):
        return tm.conv(e, _lo(e, "ptr_cast"), value, _lo(e, to))

    def f80(v):
        return e.mb.as_(v, _lo(e, "t_f80"))

    def u16(v):
        return e.mb.as_(e.n(v), _lo(e, "t_u16"))

    def call(fn, *args):
        return e.call(_lo(e, fn), args[0] if len(args) == 1 else e.tup(*args))

    if mode == ERR_PLAIN:
        func("plain", ["a", "b"], "plain_fn_t", e.mb.operator_add(e.v("a"), e.v("b")), "func_fn")
        top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
        return top

    # Scratch globals: the f80 being printed, an f32 result, the control word fldcw loads and the one fnstcw stores.
    glob("g_f", "t_f80", init("zero"))
    glob("g_s", "t_f32", init("zero"))
    glob("g_cw", "t_u16", init("zero"))
    glob("g_cwr", "t_u16", init("zero"))
    glob("g_init", "t_f80", init("float", e.n(0.1)))
    # A constant f80 list (its literals encoded by the factory's host code): its declaration points to the data.
    decl(
        "tbl",
        "const_list",
        e.p("mod", e.v("ll")),
        e.p("name", e.s("tbl")),
        e.p("elem", e.v("t_f80")),
        e.p("values", init("floats", e.list_new(e.types_double(), *[e.n(v) for v in LIST]))),
    )
    top.append(e.let("f80_size", e.call(e.fld(e.v("values"), "size"), e.v("t_f80"))))
    top.append(e.let("f80_align", e.call(e.fld(e.v("values"), "align"), e.v("t_f80"))))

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
    pb = ptr(_lo(e, "g_f"), "t_pu8")
    func(
        "p80",
        ["label"],
        "p80_fn_t",
        e.seq(
            e.call(printf, e.tup(e.v("label"))),
            *[pf("s_x2", e.call(e.fld(tm.ptr_at(e, pb, e.n(i)), "wrap"), _lo(e, "t_i32"))) for i in range(9, -1, -1)],
            pf("s_nl"),
        ),
        "func_fn",
    )

    def load_cw(cw):
        return [e.mb.set(_lo(e, "g_cw"), cw), call("fldcw", ptr(_lo(e, "g_cw"), "t_pu16"))]

    restore = load_cw(u16(CW_NEAREST))
    # Strict functions: each loads its control word, computes, and restores round-to-nearest/64-bit precision.
    func(
        "div_cw",
        ["cw", "a", "b"],
        "div_fn_t",
        e.seq(
            *load_cw(e.v("cw")),
            e.let("r", e.mb.operator_div(e.v("a"), e.v("b"))),
            *restore,
            e.ret(e.v("r")),
        ),
        "func_strict_fn",
    )
    func(
        "cw_read",
        ["cw"],
        "cw_fn_t",
        e.seq(*load_cw(e.v("cw")), call("fnstcw", ptr(_lo(e, "g_cwr"), "t_pu16")), *restore),
        "func_strict_fn",
    )
    func(
        "trunc_cw",
        ["cw", "a"],
        "trunc_fn_t",
        e.seq(
            *load_cw(e.v("cw")),
            e.let("r", e.call(e.fld(e.v("a"), "to_float"), _lo(e, "t_f32"))),
            *restore,
            e.ret(e.v("r")),
        ),
        "func_strict_fn",
    )
    func(
        "lt",
        ["a", "b"],
        "cmp_fn_t",
        e.if_else(
            e.mb.operator_lt(e.v("a"), e.v("b")), e.mb.as_(e.n(1), _lo(e, "t_i32")), e.mb.as_(e.n(0), _lo(e, "t_i32"))
        ),
        "func_strict_fn",
    )
    func("i2f", ["v"], "i2f_fn_t", e.mb.as_(e.v("v"), _lo(e, "t_f80")), "func_strict_fn")
    func("f2i", ["v"], "f2i_fn_t", e.call(e.fld(e.v("v"), "trunc"), _lo(e, "t_i64")), "func_strict_fn")
    func("d2f", ["v"], "d2f_fn_t", e.mb.as_(e.v("v"), _lo(e, "t_f80")), "func_strict_fn")
    # -((a * b - a) / b + a % b): every f80 operator in one strict function.
    func(
        "mix",
        ["a", "b"],
        "bin_fn_t",
        e.mb.operator_neg(
            e.mb.operator_add(
                e.mb.operator_div(e.mb.operator_sub(e.mb.operator_mul(e.v("a"), e.v("b")), e.v("a")), e.v("b")),
                e.mb.operator_mod(e.v("a"), e.v("b")),
            )
        ),
        "func_strict_fn",
    )
    # An i64 operand widens to the f80 (its 64-bit mantissa holds every i64).
    func("imix", ["a", "b"], "if_fn_t", e.mb.operator_add(e.v("a"), e.v("b")), "func_strict_fn")
    func("dd", ["a", "b"], "dd_fn_t", e.mb.operator_div(e.v("a"), e.v("b")), "func_strict_fn")
    func("ff", ["a", "b"], "ff_fn_t", e.mb.operator_div(e.v("a"), e.v("b")), "func_strict_fn")

    labels = []

    def label(text):
        bind = "s_l" + str(len(labels))
        labels.append(bind)
        cstr(bind, text + " ")
        return bind

    body = []

    def show(text, value):
        body.append(e.mb.set(_lo(e, "g_f"), value))
        body.append(call("p80", _lo(e, label(text))))

    def show_f32(text, value):
        body.append(e.mb.set(_lo(e, "g_s"), value))
        body.append(e.call(printf, e.tup(_lo(e, label(text)))))
        body.append(pf("s_x8", tm.ptr_at(e, ptr(_lo(e, "g_s"), "t_pu32"), e.n(0))))

    for name, v in CONSTANTS:
        show("const " + name, f80(e.n(v)))
    show("const inf", f80(e.mb.operator_div(e.n(1.0), e.n(0.0))))
    show("const -inf", f80(e.mb.operator_div(e.n(-1.0), e.n(0.0))))
    inf = e.mb.operator_div(e.n(1.0), e.n(0.0))
    show("const nan", f80(e.mb.operator_sub(inf, e.mb.operator_div(e.n(1.0), e.n(0.0)))))
    show("zero", e.call(e.lower(e.fld(e.v("values"), "zero")), _lo(e, "t_f80")))
    show("global", _lo(e, "g_init"))
    for i in range(len(LIST)):
        show("list " + str(i), tm.ptr_at(e, ptr(_lo(e, "tbl"), "t_pf80"), e.n(i)))
    body.append(e.call(printf, e.tup(_lo(e, label("size")))))
    body.append(pf("s_d", e.mb.as_(_lo(e, "f80_size"), _lo(e, "t_i32"))))
    body.append(e.call(printf, e.tup(_lo(e, label("align")))))
    body.append(pf("s_d", e.mb.as_(_lo(e, "f80_align"), _lo(e, "t_i32"))))
    cws = [("nearest", CW_NEAREST), ("down", CW_DOWN), ("up", CW_UP), ("chop", CW_CHOP), ("pc53", CW_PC53)]
    for cw_name, cw in cws:
        show("1/3 " + cw_name, call("div_cw", u16(cw), f80(e.n(1)), f80(e.n(3))))
        show("-2/3 " + cw_name, call("div_cw", u16(cw), f80(e.n(-2)), f80(e.n(3))))
    body.append(call("cw_read", u16(CW_CHOP)))
    body.append(e.call(printf, e.tup(_lo(e, label("fnstcw")))))
    body.append(pf("s_d", e.call(e.fld(_lo(e, "g_cwr"), "wrap"), _lo(e, "t_i32"))))
    third_down = call("div_cw", u16(CW_DOWN), f80(e.n(1)), f80(e.n(3)))
    third_up = call("div_cw", u16(CW_UP), f80(e.n(1)), f80(e.n(3)))
    body.append(e.call(printf, e.tup(_lo(e, label("down<up")))))
    body.append(pf("s_d", call("lt", third_down, third_up)))
    body.append(e.call(printf, e.tup(_lo(e, label("up<down")))))
    body.append(pf("s_d", call("lt", third_up, third_down)))
    # 2^53 + 1 (made in target code: host numbers are doubles): no f64 holds it, an f80 does.
    big = e.mb.operator_add(e.mb.as_(e.n(2.0**53), _lo(e, "t_i64")), e.n(1))
    show("i2f", call("i2f", big))
    body.append(e.call(printf, e.tup(_lo(e, label("f2i")))))
    body.append(pf("s_ld", call("f2i", call("i2f", big))))
    show("d2f", call("d2f", e.mb.as_(e.n(0.1), _lo(e, "t_f64"))))
    third = call("div_cw", u16(CW_NEAREST), f80(e.n(1)), f80(e.n(3)))
    for cw_name, cw in [("nearest", CW_NEAREST), ("down", CW_DOWN), ("up", CW_UP)]:
        show_f32("f32 " + cw_name, call("trunc_cw", u16(cw), third))
    show("fsin 1", call("fsin", f80(e.n(1))))
    show("fsin 3", call("fsin", f80(e.n(3))))
    show("fyl2x", call("fyl2x", f80(e.n(10)), f80(e.n(1))))
    show("mix", call("mix", f80(e.n(7)), f80(e.n(3))))
    body.append(
        e.mb.set(_lo(e, "g_s"), call("ff", e.mb.as_(e.n(1), _lo(e, "t_f32")), e.mb.as_(e.n(3), _lo(e, "t_f32"))))
    )
    body.append(e.call(printf, e.tup(_lo(e, label("f32 div")))))
    body.append(pf("s_x8", tm.ptr_at(e, ptr(_lo(e, "g_s"), "t_pu32"), e.n(0))))
    show("f64 div", call("d2f", call("dd", e.mb.as_(e.n(1), _lo(e, "t_f64")), e.mb.as_(e.n(3), _lo(e, "t_f64")))))
    show("i64+f80", call("imix", big, f80(e.n(0.5))))
    body.append(e.ret(e.n(0)))
    top.append(main_func(e, "ll", "main_fn_t", e.seq(*body)))
    top.append(root_mode_finish(APP if mode == ERR_CORE else mode, e, e.v("platform"), e.v("ll")))
    return top
