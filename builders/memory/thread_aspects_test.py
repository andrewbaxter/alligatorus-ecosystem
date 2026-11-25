"""thread_aspects_test.atz (an llvm app): values.atz's thread aspects (`is_send`, `is_sync`, `is_detach`: constant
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
from ..source_builder import entry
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


def module(builder, mode=APP):
    k = Kit(builder)
    top = []
    k.bind(top)
    v = builder.use
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("values", builder.import_local("values", "values.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(builder.let("box", builder.import_local("box", "box_llvm.atz")))
    top.append(builder.let("shared", builder.import_local("shared", "shared_llvm.atz")))
    top.append(builder.let("t_nums", k.struct_type("ta.nums", [("a", "t_i32"), ("b", "t_f64")])))
    top.append(builder.let("t_tnums", k.tuple_type(["t_i32", "t_u8"])))
    top.append(builder.let("t_holder", k.struct_type("ta.holder", [("p", "t_pv"), ("n", "t_i32")])))
    top.append(builder.let("t_tptr", k.tuple_type(["t_i32", "t_pu8"])))
    top.append(builder.let("t_fn", k.function_type(["t_i32"], "type_i32")))
    top.append(builder.let("main_fn_t", k.function_type([], "type_i32")))
    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("type_pointer_void")),
                    entry("destroy", builder.stage(k.library_call("c", "free", v("self")))),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "tblk_r",
            builder.call(
                builder.field(v("destructor"), "type_thread"),
                builder.record(
                    entry("under", v("type_pointer_void")),
                    entry("destroy", builder.stage(k.library_call("c", "free", v("self")))),
                    entry("send", builder.boolean(True)),
                    entry("sync", builder.boolean(True)),
                ),
            ),
        )
    )
    for r in ["blk", "tblk"]:
        for f, part in [("_t", "type"), ("_ref", "ref"), ("_mut", "mut")]:
            top.append(builder.let(r + f, builder.field(v(r + "_r"), part)))
    k.dependency(top, "noop", ["x"], ["t_i32"], "type_void", k.return_())
    top.append(
        builder.let(
            "lt",
            builder.call(
                builder.field(v("lifetimes"), "set"),
                builder.record(entry("name", builder.string("lt")), entry("count", builder.number(2))),
            ),
        )
    )
    top.append(
        builder.let(
            "L0",
            builder.call(
                builder.field(v("lifetimes"), "at"),
                builder.record(
                    entry("set", v("lt")), entry("index", builder.number(0)), entry("under", v("type_pointer_void"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "rec_u", builder.call(k.llvm("record"), builder.record(entry("b", v("L0")), entry("x", v("type_i32"))))
        )
    )
    top.append(
        builder.let(
            "rec_r",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("rec_u")),
                    entry("destroy", builder.stage(k.call("noop", builder.field(v("self"), "x")))),
                ),
            ),
        )
    )
    top.append(builder.let("rec_t", builder.field(v("rec_r"), "type")))
    top.append(
        builder.let(
            "rec_l1",
            builder.field(
                builder.call(
                    builder.field(v("destructor"), "leveled"),
                    builder.record(entry("type", v("rec_t")), entry("set", v("lt")), entry("level", builder.number(1))),
                ),
                "type",
            ),
        )
    )
    top.append(
        builder.let("sh_t", builder.field(builder.call(builder.field(v("shared"), "type"), v("type_i32")), "type"))
    )
    top.append(builder.let("bx_t", builder.field(builder.call(builder.field(v("box"), "type"), v("type_i32")), "type")))
    top.append(builder.let("t_hrec", k.record_type([("p", "t_pv"), ("n", "t_i32")])))
    top.append(builder.let("bxp_t", builder.field(builder.call(builder.field(v("box"), "type"), v("t_hrec")), "type")))
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("vc_t", builder.field(builder.call(builder.field(v("vec"), "type"), v("type_i32")), "type")))
    top.append(builder.let("vcp_t", builder.field(builder.call(builder.field(v("vec"), "type"), v("t_hrec")), "type")))
    top.append(builder.let("mutex", builder.import_local("mutex", "mutex_uv.atz")))
    top.append(builder.let("arc", builder.import_local("shared_atomic", "shared_atomic_llvm.atz")))
    top.append(
        builder.let("mx_t", builder.field(builder.call(builder.field(v("mutex"), "type"), v("type_i32")), "type"))
    )
    top.append(
        builder.let("mxp_t", builder.field(builder.call(builder.field(v("mutex"), "type"), v("t_hrec")), "type"))
    )
    top.append(builder.let("arc_t", builder.field(builder.call(builder.field(v("arc"), "type"), v("mx_t")), "type")))
    top.append(builder.let("static", builder.import_local("static", "static_llvm.atz")))
    top.append(
        builder.let("sti_t", builder.field(builder.call(builder.field(v("static"), "type"), v("type_i32")), "type"))
    )
    top.append(
        builder.let("sta_t", builder.field(builder.call(builder.field(v("static"), "type"), v("arc_t")), "type"))
    )
    k.text(top, "s_case", "%d:")
    k.text(top, "s_one", "1")
    k.text(top, "s_zero", "0")
    k.text(top, "s_nl", "\n")

    def printf(*args):
        return builder.call(k.lower_field("c", "printf"), builder.tuple(*args))

    def digit(aspect, ty):
        return builder.if_else(
            builder.call(k.lower_field("values", "is_" + aspect), k.lower_use(ty)),
            printf(k.c_string("s_one")),
            printf(k.c_string("s_zero")),
        )

    body = []
    for i, (_, ty, _, _, _) in enumerate(CASES):
        body.append(printf(k.c_string("s_case"), k.i32(i)))
        for aspect in ["send", "sync", "detach"]:
            body.append(digit(aspect, ty))
        body.append(printf(k.c_string("s_nl")))
    body.append(builder.return_(k.i32(0)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(builder.sequence(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), v("ll")))
    return top
