"""thread-aspects-test.atz (an llvm app): values.atz's thread aspects (`is_send`, `is_sync`, `is_detach`: constant
bools, the fail-closed walks over a type's own answer or its parts) over the types the ecosystem gives a frame:
numbers, structs and tuples of them, a struct holding a raw pointer, a function type, an owned type declared for
threads (`destructor.type_thread`) and one that is not, their borrows (a shared borrow moves when its under is shared,
a mutable one when it moves; neither detaches), a leveled owned record and a plain owned record holding a level
reference (neither detaches), a shared block (never: its count is one thread's), a box and a vec of ints (both: their
elements are) and of a record holding a raw pointer (neither), a mutex of an int (sendable and shareable:
one thread at a time reaches the element) and of a record holding a raw pointer (neither), an atomic shared pointer
to the mutex of an int (both), static slots of an int and of that pointer (both: their handles are addresses
of shareable values), and `void` (no answer, no parts: refused). It
prints one line per case, `<n>:<send><sync><detach>` with 1 for yes; the expected output is the checked answer."""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish
from . import destructor

# (name, the type binding, expected send, sync, detach)
CASES = [
    ("int", "t_i32", 1, 1, 1),
    ("struct_nums", "t_nums", 1, 1, 1),
    ("tuple_nums", "t_tnums", 1, 1, 1),
    ("struct_ptr", "t_holder", 0, 0, 1),
    ("tuple_ptr", "t_tptr", 0, 0, 1),
    ("fn", "t_fn", 1, 1, 1),
    ("owned_plain", "blk_t", 0, 0, 1),
    ("owned_thread", "tblk_t", 1, 1, 1),
    ("ref_thread", "tblk_ref", 1, 1, 0),
    ("mut_thread", "tblk_mut", 1, 1, 0),
    ("ref_plain", "blk_ref", 0, 0, 0),
    ("mut_plain", "blk_mut", 0, 0, 0),
    ("leveled", "rec_l1", 0, 0, 0),
    ("level_holder", "rec_t", 0, 0, 0),
    ("level_ref", "L0", 0, 0, 0),
    ("shared", "sh_t", 0, 0, 1),
    ("box", "bx_t", 1, 1, 1),
    ("box_ptr", "bxp_t", 0, 0, 1),
    ("vec", "vc_t", 1, 1, 1),
    ("vec_ptr", "vcp_t", 0, 0, 1),
    ("mutex_int", "mx_t", 1, 1, 1),
    ("mutex_ptr", "mxp_t", 0, 0, 1),
    ("arc_mutex", "arc_t", 1, 1, 1),
    ("static_int", "sti_t", 1, 1, 1),
    ("static_arc", "sta_t", 1, 1, 1),
    ("void", "t_void", 0, 0, 0),
]


def expected():
    """The stdout the app prints."""
    return "".join(f"{i}:{s}{y}{d}\n" for i, (_, _, s, y, d) in enumerate(CASES))


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("values", e.import_local("values", "values.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(e.let("box", e.import_local("box", "box-llvm.atz")))
    top.append(e.let("shared", e.import_local("shared", "shared-llvm.atz")))
    top.append(e.let("t_nums", k.struct_t("ta.nums", [("a", "t_i32"), ("b", "t_f64")])))
    top.append(e.let("t_tnums", k.tuple_t(["t_i32", "t_u8"])))
    top.append(e.let("t_holder", k.struct_t("ta.holder", [("p", "t_pv"), ("n", "t_i32")])))
    top.append(e.let("t_tptr", k.tuple_t(["t_i32", "t_pu8"])))
    top.append(e.let("t_fn", k.fn_t(["t_i32"], "t_i32")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(
        e.let(
            "blk_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(p("under", v("t_pv")), p("destroy", e.stage(k.lib("c", "free", v("self"))))),
            ),
        )
    )
    top.append(
        e.let(
            "tblk_r",
            e.call(
                e.fld(v("destructor"), "type_thread"),
                e.rec(
                    p("under", v("t_pv")),
                    p("destroy", e.stage(k.lib("c", "free", v("self")))),
                    p("send", e.b(True)),
                    p("sync", e.b(True)),
                ),
            ),
        )
    )
    for r in ["blk", "tblk"]:
        for f, part in [("_t", "type"), ("_ref", "ref"), ("_mut", "mut")]:
            top.append(e.let(r + f, e.fld(v(r + "_r"), part)))
    k.dep(top, "noop", ["x"], ["t_i32"], "t_void", k.ret())
    top.append(e.let("lt", e.call(e.fld(v("lifetimes"), "set"), e.rec(p("name", e.s("lt")), p("count", e.n(2))))))
    top.append(
        e.let(
            "L0",
            e.call(e.fld(v("lifetimes"), "at"), e.rec(p("set", v("lt")), p("index", e.n(0)), p("under", v("t_pv")))),
        )
    )
    top.append(e.let("rec_u", e.call(k.llvm("record"), e.rec(p("b", v("L0")), p("x", v("t_i32"))))))
    top.append(
        e.let(
            "rec_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(p("under", v("rec_u")), p("destroy", e.stage(k.call("noop", e.fld(v("self"), "x"))))),
            ),
        )
    )
    top.append(e.let("rec_t", e.fld(v("rec_r"), "type")))
    top.append(
        e.let(
            "rec_l1",
            e.fld(
                e.call(
                    e.fld(v("destructor"), "leveled"),
                    e.rec(p("type", v("rec_t")), p("set", v("lt")), p("level", e.n(1))),
                ),
                "type",
            ),
        )
    )
    top.append(e.let("sh_t", e.fld(e.call(e.fld(v("shared"), "type"), v("t_i32")), "type")))
    top.append(e.let("bx_t", e.fld(e.call(e.fld(v("box"), "type"), v("t_i32")), "type")))
    top.append(e.let("t_hrec", k.record_t([("p", "t_pv"), ("n", "t_i32")])))
    top.append(e.let("bxp_t", e.fld(e.call(e.fld(v("box"), "type"), v("t_hrec")), "type")))
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("vc_t", e.fld(e.call(e.fld(v("vec"), "type"), v("t_i32")), "type")))
    top.append(e.let("vcp_t", e.fld(e.call(e.fld(v("vec"), "type"), v("t_hrec")), "type")))
    top.append(e.let("mutex", e.import_local("mutex", "mutex-uv.atz")))
    top.append(e.let("arc", e.import_local("shared_atomic", "shared-atomic-llvm.atz")))
    top.append(e.let("mx_t", e.fld(e.call(e.fld(v("mutex"), "type"), v("t_i32")), "type")))
    top.append(e.let("mxp_t", e.fld(e.call(e.fld(v("mutex"), "type"), v("t_hrec")), "type")))
    top.append(e.let("arc_t", e.fld(e.call(e.fld(v("arc"), "type"), v("mx_t")), "type")))
    top.append(e.let("static", e.import_local("static", "static-llvm.atz")))
    top.append(e.let("sti_t", e.fld(e.call(e.fld(v("static"), "type"), v("t_i32")), "type")))
    top.append(e.let("sta_t", e.fld(e.call(e.fld(v("static"), "type"), v("arc_t")), "type")))
    k.text(top, "s_case", "%d:")
    k.text(top, "s_one", "1")
    k.text(top, "s_zero", "0")
    k.text(top, "s_nl", "\n")

    def printf(*args):
        return e.call(k.lof("c", "printf"), e.tup(*args))

    def digit(aspect, ty):
        return e.if_else(
            e.call(k.lof("values", "is_" + aspect), k.lo(ty)), printf(k.cstr("s_one")), printf(k.cstr("s_zero"))
        )

    body = []
    for i, (_, ty, _, _, _) in enumerate(CASES):
        body.append(printf(k.cstr("s_case"), k.i32(i)))
        for aspect in ["send", "sync", "detach"]:
            body.append(digit(aspect, ty))
        body.append(printf(k.cstr("s_nl")))
    body.append(e.ret(k.i32(0)))
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    p("mod", v("ll")), p("params", e.tup()), p("ty", v("main_fn_t")), p("body", e.stage(e.seq(*body)))
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, e, e.v("platform"), v("ll")))
    return top
