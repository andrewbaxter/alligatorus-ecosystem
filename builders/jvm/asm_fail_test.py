"""jvm-asm-fail-<kind>.atz: a class jvm-asm.atz refuses, one module per refusal, each a `build_fail` test
(tests/jvm/jvm-asm-fail-<kind>.att). `limit`: a method whose code is longer than 65535 bytes, the assembler's
captured error (`error_type`) caught and reported; `unmarked`: a jump to a label that is never marked (a panic);
`dead`: an instruction after a `return` that nothing reaches (a panic)."""

from ..eco_mb import p
from . import asm

MAJOR = 65
LIMIT = "limit"
UNMARKED = "unmarked"
DEAD = "dead"
NOPS = 70000


def module(e, kind):
    str_t = e.mb.types_string()
    asm_ = lambda *fs: e.fld(e.v("asm"), *fs)  # noqa: E731
    op = lambda name: e.fld(e.v("ops"), name)  # noqa: E731

    def m(name, arg):
        return e.call_m(e.v("m"), name, arg)

    def opc(name):
        return m("op", op(name))

    if kind == LIMIT:
        insns = [
            e.let("i", e.int_of(0)),
            e.mb.labeled(
                "nops",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.not_(e.mb.operator_lt(e.v("i"), e.int_of(NOPS))), e.mb.return_label("nops")),
                        opc("nop"),
                        e.incr(e.v("i")),
                    )
                ),
            ),
            opc("return"),
        ]
    elif kind == UNMARKED:
        insns = [e.let("l", m("label", e.tup())), m("jump", e.tup(op("goto"), e.v("l"))), opc("return")]
    elif kind == DEAD:
        insns = [opc("return"), opc("iconst_0"), opc("pop"), opc("return")]
    else:
        raise ValueError(kind)
    body = [
        e.let(
            "c",
            e.call(
                asm_("class_new"),
                e.rec(
                    p("name", e.s("Main")),
                    p("super_name", e.s("java/lang/Object")),
                    p("interfaces", e.list_new(str_t)),
                    p("flags", e.mb.operator_or(e.fld(e.v("access"), "public"), e.fld(e.v("access"), "super"))),
                    p("major", e.int_of(MAJOR)),
                    p("supers", e.map_new(str_t, str_t)),
                ),
            ),
        ),
        e.let(
            "m",
            e.call_m(
                e.v("c"),
                "method",
                e.rec(
                    p("name", e.s("run")),
                    p("desc", e.s("()V")),
                    p("flags", e.mb.operator_or(e.fld(e.v("access"), "public"), e.fld(e.v("access"), "static"))),
                ),
            ),
        ),
        *insns,
        e.ret(e.fld(e.call_m(e.v("c"), "bytes", e.tup()), "len")),
    ]
    block = [
        e.let("asm", e.import_local("asm", asm.FILE)),
        e.let("ops", e.fld(e.v("asm"), "ops")),
        e.let("access", e.fld(e.v("asm"), "access")),
        e.ret(
            e.mb.try_catch_finally(
                e.seq(*body),
                ("err", asm_("error_type"), e.mb.panic(e.cat(e.s("assembler error: "), e.fld(e.v("err"), "message")))),
                None,
            )
        ),
    ]
    return [e.let("k", e.lower(e.seq(*block))), e.ret(e.v("k"))]
