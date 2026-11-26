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
prints one line per case, `<index>:<send><sync><detach>` with 1 for yes; the expected output is the checked answer."""

from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import destructor

# (name, the type binding, expected send, sync, detach)
CASES = [
    ("int", "type_i32", 1, 1, 1),
    ("struct_numbers", "type_numbers", 1, 1, 1),
    ("tuple_numbers", "type_tuple_numbers", 1, 1, 1),
    ("struct_pointer", "type_holder", 0, 0, 1),
    ("tuple_pointer", "type_tuple_pointer", 0, 0, 1),
    ("function", "type_function", 1, 1, 1),
    ("owned_plain", "block_type", 0, 0, 1),
    ("owned_thread", "thread_block_type", 1, 1, 1),
    ("ref_thread", "thread_block_ref", 1, 1, 0),
    ("mut_thread", "thread_block_mut", 1, 1, 0),
    ("ref_plain", "block_ref", 0, 0, 0),
    ("mut_plain", "block_mut", 0, 0, 0),
    ("leveled", "record_level_1", 0, 0, 0),
    ("level_holder", "record_type", 0, 0, 0),
    ("level_ref", "level_0", 0, 0, 0),
    ("shared", "shared_type", 0, 0, 1),
    ("box", "box_type", 1, 1, 1),
    ("box_pointer", "box_pointer_type", 0, 0, 1),
    ("vec", "vec_type", 1, 1, 1),
    ("vec_pointer", "vec_pointer_type", 0, 0, 1),
    ("mutex_int", "mutex_type", 1, 1, 1),
    ("mutex_pointer", "mutex_pointer_type", 0, 0, 1),
    ("arc_mutex", "arc_type", 1, 1, 1),
    ("static_int", "static_int_type", 1, 1, 1),
    ("static_arc", "static_arc_type", 1, 1, 1),
    ("void", "type_void", 0, 0, 0),
]


def expected():
    """The stdout the app prints."""
    return "".join(f"{i}:{send}{sync}{detach}\n" for i, (_, _, send, sync, detach) in enumerate(CASES))


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("values", builder.import_local("values", "values.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(builder.let("box", builder.import_local("box", "box_llvm.atz")))
    top.append(builder.let("shared", builder.import_local("shared", "shared_llvm.atz")))
    top.append(
        builder.let(
            "type_numbers", kit.struct_type("thread_aspects.numbers", [("integer", "type_i32"), ("float", "type_f64")])
        )
    )
    top.append(builder.let("type_tuple_numbers", kit.tuple_type(["type_i32", "type_u8"])))
    top.append(
        builder.let(
            "type_holder",
            kit.struct_type("thread_aspects.holder", [("pointer", "type_pointer_void"), ("number", "type_i32")]),
        )
    )
    top.append(builder.let("type_tuple_pointer", kit.tuple_type(["type_i32", "type_pointer_u8"])))
    top.append(builder.let("type_function", kit.function_type(["type_i32"], "type_i32")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    top.append(
        builder.let(
            "block_destructor",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("type_pointer_void")),
                    entry("destroy", builder.stage(kit.library_call("libc", "free", use("self")))),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "thread_block_destructor",
            builder.call(
                builder.field(use("destructor"), "type_thread"),
                builder.record(
                    entry("under", use("type_pointer_void")),
                    entry("destroy", builder.stage(kit.library_call("libc", "free", use("self")))),
                    entry("send", builder.boolean(True)),
                    entry("sync", builder.boolean(True)),
                ),
            ),
        )
    )
    for block_name in ["block", "thread_block"]:
        for suffix, part in [("_type", "type"), ("_ref", "ref"), ("_mut", "mut")]:
            top.append(builder.let(block_name + suffix, builder.field(use(block_name + "_destructor"), part)))
    kit.dependency(top, "noop", ["value"], ["type_i32"], "type_void", kit.return_())
    top.append(
        builder.let(
            "lifetime_set",
            builder.call(
                builder.field(use("lifetimes"), "set"),
                builder.record(entry("name", builder.string("lifetime_set")), entry("count", builder.number(2))),
            ),
        )
    )
    top.append(
        builder.let(
            "level_0",
            builder.call(
                builder.field(use("lifetimes"), "at"),
                builder.record(
                    entry("set", use("lifetime_set")),
                    entry("index", builder.number(0)),
                    entry("under", use("type_pointer_void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "record_under",
            builder.call(
                kit.llvm("record"),
                builder.record(entry("level_reference", use("level_0")), entry("value", use("type_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "record_destructor",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("record_under")),
                    entry("destroy", builder.stage(kit.call("noop", builder.field(use("self"), "value")))),
                ),
            ),
        )
    )
    top.append(builder.let("record_type", builder.field(use("record_destructor"), "type")))
    top.append(
        builder.let(
            "record_level_1",
            builder.field(
                builder.call(
                    builder.field(use("destructor"), "leveled"),
                    builder.record(
                        entry("type", use("record_type")),
                        entry("set", use("lifetime_set")),
                        entry("level", builder.number(1)),
                    ),
                ),
                "type",
            ),
        )
    )
    top.append(
        builder.let(
            "shared_type", builder.field(builder.call(builder.field(use("shared"), "type"), use("type_i32")), "type")
        )
    )
    top.append(
        builder.let("box_type", builder.field(builder.call(builder.field(use("box"), "type"), use("type_i32")), "type"))
    )
    top.append(
        builder.let("type_holder_record", kit.record_type([("pointer", "type_pointer_void"), ("number", "type_i32")]))
    )
    top.append(
        builder.let(
            "box_pointer_type",
            builder.field(builder.call(builder.field(use("box"), "type"), use("type_holder_record")), "type"),
        )
    )
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(
        builder.let("vec_type", builder.field(builder.call(builder.field(use("vec"), "type"), use("type_i32")), "type"))
    )
    top.append(
        builder.let(
            "vec_pointer_type",
            builder.field(builder.call(builder.field(use("vec"), "type"), use("type_holder_record")), "type"),
        )
    )
    top.append(builder.let("mutex", builder.import_local("mutex", "mutex_uv.atz")))
    top.append(builder.let("arc", builder.import_local("shared_atomic", "shared_atomic_llvm.atz")))
    top.append(
        builder.let(
            "mutex_type", builder.field(builder.call(builder.field(use("mutex"), "type"), use("type_i32")), "type")
        )
    )
    top.append(
        builder.let(
            "mutex_pointer_type",
            builder.field(builder.call(builder.field(use("mutex"), "type"), use("type_holder_record")), "type"),
        )
    )
    top.append(
        builder.let(
            "arc_type", builder.field(builder.call(builder.field(use("arc"), "type"), use("mutex_type")), "type")
        )
    )
    top.append(builder.let("static", builder.import_local("static", "static_llvm.atz")))
    top.append(
        builder.let(
            "static_int_type",
            builder.field(builder.call(builder.field(use("static"), "type"), use("type_i32")), "type"),
        )
    )
    top.append(
        builder.let(
            "static_arc_type",
            builder.field(builder.call(builder.field(use("static"), "type"), use("arc_type")), "type"),
        )
    )
    kit.text(top, "string_case", "%d:")
    kit.text(top, "string_one", "1")
    kit.text(top, "string_zero", "0")
    kit.text(top, "string_newline", "\n")

    def printf(*arguments):
        return builder.call(kit.lower_field("libc", "printf"), builder.tuple(*arguments))

    def digit(aspect, type_name):
        return builder.if_else(
            builder.call(kit.lower_field("values", "is_" + aspect), kit.lower_use(type_name)),
            printf(kit.c_string("string_one")),
            printf(kit.c_string("string_zero")),
        )

    body = []
    for i, (_, type_name, _, _, _) in enumerate(CASES):
        body.append(printf(kit.c_string("string_case"), kit.i32(i)))
        for aspect in ["send", "sync", "detach"]:
            body.append(digit(aspect, type_name))
        body.append(printf(kit.c_string("string_newline")))
    body.append(builder.return_(kit.i32(0)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", use("main_function_type")),
                    entry("body", builder.stage(builder.sequence(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), use("llvm_module")))
    return top
