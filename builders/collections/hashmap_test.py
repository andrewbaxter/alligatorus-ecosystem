"""hashmap_test.atz: an llvm app exercising map and set (`map_llvm.atz`, `set_llvm.atz`) with i32 keys, then with owned
block keys (destructor.atz, a destroy counting into a cell; a key is a block's identity, its address): `add`/`put` move
the key in, a present key drops the one passed, lookups take a borrow of the key type (a raw address converts to one
unchecked, lifetimes_sys's `unchecked`), and `remove` and `clear` destroy the stored keys. The app exits with the number
of failed checks (37)."""

from .. import target_builder
from ..llvm.app import AppTest, option_pointer_value, typed_function_dependency
from ..memory.counted import adopt_block, malloc_block

COUNT = 200


def module(builder):
    app = AppTest(builder)
    app.primitive("void")
    app.pointer_type("type_pointer_void", "type_void")
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(app.target_use(), "pointer_cast"))
    app.block("count", "type_i32")
    check = app.top_start()
    app.sibling("map")
    app.sibling("set")
    top = app.top
    lower_use = app.lower_use
    library = builder.use(app.target)
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "int_map",
            builder.call(
                builder.field(builder.use("map"), "type"),
                builder.tuple(builder.use("type_i32"), builder.use("type_i32")),
            ),
        )
    )
    top.append(builder.let("int_set", builder.call(builder.field(builder.use("set"), "type"), builder.use("type_i32"))))
    for type_name in ["int_map", "int_set"]:
        for member in ["type", "new"]:
            top.append(builder.let(type_name + "_" + member, builder.field(builder.use(type_name), member)))

    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                lower_use("pointer_cast"),
                builder.call(lower_use("count"), builder.tuple()),
                lower_use("type_pointer_i32"),
            ),
            builder.number(0),
        )

    # the owned block: its destroy counts into the cell (the block itself is a test's identity key, owned by several
    # keys in turn: the test frees it at the end)
    top.append(
        typed_function_dependency(
            builder,
            library,
            "destroy",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
        )
    )
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry("destroy", builder.stage(builder.call(lower_use("destroy"), builder.use("self")))),
                ),
            ),
        )
    )
    for member in ["type", "ref", "own"]:
        top.append(builder.let("block_" + member, builder.field(builder.use("block"), member)))
    # a raw address re-enters as a borrow only unchecked (lifetimes_sys's `unchecked`): the lookups' keys
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(
        builder.let(
            "block_ref_raw", target_builder.sys_unchecked(builder, builder.use("lifetimes"), builder.use("block_ref"))
        )
    )
    top.append(
        builder.let(
            "block_set_type", builder.call(builder.field(builder.use("set"), "type"), builder.use("block_type"))
        )
    )
    top.append(
        builder.let(
            "block_map_type",
            builder.call(
                builder.field(builder.use("map"), "type"),
                builder.tuple(builder.use("block_type"), builder.use("type_i32")),
            ),
        )
    )
    for type_name in ["block_set_type", "block_map_type"]:
        top.append(builder.let(type_name + "_new", builder.field(builder.use(type_name), "new")))

    def method(binding, name, *arguments):
        return builder.call(
            builder.field(builder.use(binding), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def own(pointer):
        return adopt_block(builder, lower_use, builder.use(pointer))

    def ref(pointer):
        return builder.module_builder.as_(builder.use(pointer), lower_use("block_ref_raw"))

    def got(map_binding, key):
        return option_pointer_value(builder, lower_use, method(map_binding, "get", key))

    owned = [
        builder.module_builder.set(cell(), builder.number(0)),
        builder.let("first_pointer", malloc_block(builder, lower_use)),
        builder.let("second_pointer", malloc_block(builder, lower_use)),
        builder.let("block_set", builder.call(lower_use("block_set_type_new"), builder.tuple())),
        # the set: two blocks moved in, looked up by address, one removed (destroyed), the rest cleared (destroyed)
        builder.sequence(
            builder.let("first_block", own("first_pointer")),
            builder.let("second_block", own("second_pointer")),
            method("block_set", "add", builder.use("first_block")),
            method("block_set", "add", builder.use("second_block")),
        ),
        check(builder.equal(builder.field(builder.use("block_set"), "len"), builder.number(2))),
        check(method("block_set", "has", ref("first_pointer"))),
        check(builder.equal(cell(), builder.number(0))),
        check(method("block_set", "remove", ref("first_pointer"))),
        check(builder.equal(cell(), builder.number(1))),
        check(builder.not_(method("block_set", "has", ref("first_pointer")))),
        check(builder.equal(builder.field(builder.use("block_set"), "len"), builder.number(1))),
        # adding a present key drops the one passed and keeps the stored one
        builder.sequence(
            builder.let("second_block_again", own("second_pointer")),
            method("block_set", "add", builder.use("second_block_again")),
        ),
        check(builder.equal(cell(), builder.number(2))),
        check(builder.equal(builder.field(builder.use("block_set"), "len"), builder.number(1))),
        method("block_set", "clear", builder.tuple()),
        check(builder.equal(cell(), builder.number(3))),
        check(builder.equal(builder.field(builder.use("block_set"), "len"), builder.number(0))),
        # the map: a key put twice keeps the stored key, drops the one passed and takes the new value
        builder.let("block_map", builder.call(lower_use("block_map_type_new"), builder.tuple())),
        builder.sequence(
            builder.let("third_block", own("first_pointer")),
            builder.let("third_block_again", own("first_pointer")),
            builder.let("fourth_block", own("second_pointer")),
            method("block_map", "put", builder.use("third_block"), builder.number(7)),
            method("block_map", "put", builder.use("fourth_block"), builder.number(8)),
            check(builder.equal(cell(), builder.number(3))),
            method("block_map", "put", builder.use("third_block_again"), builder.number(9)),
            check(builder.equal(cell(), builder.number(4))),
        ),
        check(builder.equal(got("block_map", ref("first_pointer")), builder.number(9))),
        check(builder.equal(got("block_map", ref("second_pointer")), builder.number(8))),
        check(builder.equal(builder.field(builder.use("block_map"), "len"), builder.number(2))),
        check(method("block_map", "remove", ref("second_pointer"))),
        check(builder.equal(cell(), builder.number(5))),
        check(builder.equal(got("block_map", ref("second_pointer")), builder.number(-1))),
        method("block_map", "clear", builder.tuple()),
        check(builder.equal(cell(), builder.number(6))),
        builder.call(builder.field(lower_use("libc"), "free"), builder.use("first_pointer")),
        builder.call(builder.field(lower_use("libc"), "free"), builder.use("second_pointer")),
    ]

    return app.finish(
        [
            builder.sequence(
                builder.let("number_map", builder.call(lower_use("int_map_new"), builder.tuple())),
                app.counted_loop(
                    "fill",
                    COUNT,
                    method(
                        "number_map",
                        "put",
                        builder.use("i"),
                        builder.module_builder.operator_mul(builder.use("i"), builder.number(3)),
                    ),
                ),
                check(builder.equal(builder.field(builder.use("number_map"), "len"), builder.number(COUNT))),
                check(method("number_map", "has", builder.number(150))),
                check(
                    builder.equal(
                        got("number_map", builder.number(7)),
                        builder.number(21),
                    )
                ),
                check(
                    builder.equal(
                        got("number_map", builder.number(500)),
                        builder.number(-1),
                    )
                ),
                check(builder.not_(method("number_map", "has", builder.number(500)))),
                check(method("number_map", "remove", builder.number(100))),
                check(builder.not_(method("number_map", "has", builder.number(100)))),
                check(builder.equal(builder.field(builder.use("number_map"), "len"), builder.number(COUNT - 1))),
                method("number_map", "put", builder.number(100), builder.number(5)),
                check(
                    builder.equal(
                        got("number_map", builder.number(100)),
                        builder.number(5),
                    )
                ),
                check(builder.equal(builder.field(builder.use("number_map"), "len"), builder.number(COUNT))),
                check(builder.not_(method("number_map", "remove", builder.number(999)))),
                method("number_map", "clear", builder.tuple()),
                check(builder.equal(builder.field(builder.use("number_map"), "len"), builder.number(0))),
                check(builder.not_(method("number_map", "has", builder.number(7)))),
                builder.let("number_set", builder.call(lower_use("int_set_new"), builder.tuple())),
                app.counted_loop("fills", 50, method("number_set", "add", builder.use("i"))),
                check(builder.equal(builder.field(builder.use("number_set"), "len"), builder.number(50))),
                check(method("number_set", "has", builder.number(25))),
                check(method("number_set", "remove", builder.number(25))),
                check(builder.equal(builder.field(builder.use("number_set"), "len"), builder.number(49))),
                check(builder.not_(method("number_set", "has", builder.number(25)))),
                method("number_set", "add", builder.number(25)),
                method("number_set", "add", builder.number(25)),
                check(builder.equal(builder.field(builder.use("number_set"), "len"), builder.number(50))),
                *owned,
            )
        ]
    )
