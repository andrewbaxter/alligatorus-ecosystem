"""hashmap-test.atz: an llvm app exercising map and set (`map-llvm.atz`, `set-llvm.atz`) with i32 keys, then with owned
block keys (destructor.atz, a destroy counting into a cell; a key is a block's identity, its address): `add`/`put` move
the key in, a present key drops the one passed, lookups take a borrow of the key type (a raw address converts to one
unchecked, lifetimes-sys's `unchecked`), and `remove` and `clear` destroy the stored keys. The app exits with the number
of failed checks (37)."""

from .. import target_mb as tm
from ..llvm.app import AppTest, opt_ptr_value, typed_func_dep
from ..memory.counted import adopt_block, malloc_block

COUNT = 200


def module(builder):
    app = AppTest(builder)
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", builder.field(app.lib_v(), "ptr_cast"))
    app.block("count", "t_i32")
    check = app.lower()
    app.sibling("map")
    app.sibling("set")
    top = app.top
    lower_use = app.lo
    library = builder.use(app.lib)
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "imap",
            builder.call(
                builder.field(builder.use("map"), "type"), builder.tuple(builder.use("t_i32"), builder.use("t_i32"))
            ),
        )
    )
    top.append(builder.let("iset", builder.call(builder.field(builder.use("set"), "type"), builder.use("t_i32"))))
    for type_name in ["imap", "iset"]:
        for member in ["type", "new"]:
            top.append(builder.let(type_name + "_" + member, builder.field(builder.use(type_name), member)))

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder, lower_use("ptr_cast"), builder.call(lower_use("count"), builder.tuple()), lower_use("t_pi32")
            ),
            builder.number(0),
        )

    # the owned block: its destroy counts into the cell (the block itself is a test's identity key, owned by several
    # keys in turn: the test frees it at the end)
    top.append(
        typed_func_dep(
            builder,
            library,
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
        )
    )
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry("destroy", builder.stage(builder.call(lower_use("destroy"), builder.use("self")))),
                ),
            ),
        )
    )
    for member in ["type", "ref", "own"]:
        top.append(builder.let("blk_" + member, builder.field(builder.use("blk"), member)))
    # a raw address re-enters as a borrow only unchecked (lifetimes-sys's `unchecked`): the lookups' keys
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(builder.let("blk_ref_raw", tm.sys_unchecked(builder, builder.use("lt"), builder.use("blk_ref"))))
    top.append(builder.let("oset", builder.call(builder.field(builder.use("set"), "type"), builder.use("blk_type"))))
    top.append(
        builder.let(
            "omap",
            builder.call(
                builder.field(builder.use("map"), "type"), builder.tuple(builder.use("blk_type"), builder.use("t_i32"))
            ),
        )
    )
    for type_name in ["oset", "omap"]:
        top.append(builder.let(type_name + "_new", builder.field(builder.use(type_name), "new")))

    def method(binding, name, *arguments):
        return builder.call(
            builder.field(builder.use(binding), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def own(pointer):
        return adopt_block(builder, lower_use, builder.use(pointer))

    def ref(pointer):
        return builder.module_builder.as_(builder.use(pointer), lower_use("blk_ref_raw"))

    def got(map_binding, key):
        return opt_ptr_value(builder, lower_use, method(map_binding, "get", key))

    owned = [
        builder.module_builder.set(cell(), builder.number(0)),
        builder.let("p1", malloc_block(builder, lower_use)),
        builder.let("p2", malloc_block(builder, lower_use)),
        builder.let("os", builder.call(lower_use("oset_new"), builder.tuple())),
        # the set: two blocks moved in, looked up by address, one removed (destroyed), the rest cleared (destroyed)
        builder.sequence(
            builder.let("b1", own("p1")),
            builder.let("b2", own("p2")),
            method("os", "add", builder.use("b1")),
            method("os", "add", builder.use("b2")),
        ),
        check(builder.equal(builder.field(builder.use("os"), "len"), builder.number(2))),
        check(method("os", "has", ref("p1"))),
        check(builder.equal(cell(), builder.number(0))),
        check(method("os", "remove", ref("p1"))),
        check(builder.equal(cell(), builder.number(1))),
        check(builder.not_(method("os", "has", ref("p1")))),
        check(builder.equal(builder.field(builder.use("os"), "len"), builder.number(1))),
        # adding a present key drops the one passed and keeps the stored one
        builder.sequence(builder.let("b2b", own("p2")), method("os", "add", builder.use("b2b"))),
        check(builder.equal(cell(), builder.number(2))),
        check(builder.equal(builder.field(builder.use("os"), "len"), builder.number(1))),
        method("os", "clear", builder.tuple()),
        check(builder.equal(cell(), builder.number(3))),
        check(builder.equal(builder.field(builder.use("os"), "len"), builder.number(0))),
        # the map: a key put twice keeps the stored key, drops the one passed and takes the new value
        builder.let("om", builder.call(lower_use("omap_new"), builder.tuple())),
        builder.sequence(
            builder.let("b3", own("p1")),
            builder.let("b3b", own("p1")),
            builder.let("b4", own("p2")),
            method("om", "put", builder.use("b3"), builder.number(7)),
            method("om", "put", builder.use("b4"), builder.number(8)),
            check(builder.equal(cell(), builder.number(3))),
            method("om", "put", builder.use("b3b"), builder.number(9)),
            check(builder.equal(cell(), builder.number(4))),
        ),
        check(builder.equal(got("om", ref("p1")), builder.number(9))),
        check(builder.equal(got("om", ref("p2")), builder.number(8))),
        check(builder.equal(builder.field(builder.use("om"), "len"), builder.number(2))),
        check(method("om", "remove", ref("p2"))),
        check(builder.equal(cell(), builder.number(5))),
        check(builder.equal(got("om", ref("p2")), builder.number(-1))),
        method("om", "clear", builder.tuple()),
        check(builder.equal(cell(), builder.number(6))),
        builder.call(builder.field(lower_use("c"), "free"), builder.use("p1")),
        builder.call(builder.field(lower_use("c"), "free"), builder.use("p2")),
    ]

    return app.finish(
        [
            builder.sequence(
                builder.let("mp", builder.call(lower_use("imap_new"), builder.tuple())),
                app.counted_loop(
                    "fill",
                    COUNT,
                    method(
                        "mp",
                        "put",
                        builder.use("i"),
                        builder.module_builder.operator_mul(builder.use("i"), builder.number(3)),
                    ),
                ),
                check(builder.equal(builder.field(builder.use("mp"), "len"), builder.number(COUNT))),
                check(method("mp", "has", builder.number(150))),
                check(
                    builder.equal(
                        got("mp", builder.number(7)),
                        builder.number(21),
                    )
                ),
                check(
                    builder.equal(
                        got("mp", builder.number(500)),
                        builder.number(-1),
                    )
                ),
                check(builder.not_(method("mp", "has", builder.number(500)))),
                check(method("mp", "remove", builder.number(100))),
                check(builder.not_(method("mp", "has", builder.number(100)))),
                check(builder.equal(builder.field(builder.use("mp"), "len"), builder.number(COUNT - 1))),
                method("mp", "put", builder.number(100), builder.number(5)),
                check(
                    builder.equal(
                        got("mp", builder.number(100)),
                        builder.number(5),
                    )
                ),
                check(builder.equal(builder.field(builder.use("mp"), "len"), builder.number(COUNT))),
                check(builder.not_(method("mp", "remove", builder.number(999)))),
                method("mp", "clear", builder.tuple()),
                check(builder.equal(builder.field(builder.use("mp"), "len"), builder.number(0))),
                check(builder.not_(method("mp", "has", builder.number(7)))),
                builder.let("st", builder.call(lower_use("iset_new"), builder.tuple())),
                app.counted_loop("fills", 50, method("st", "add", builder.use("i"))),
                check(builder.equal(builder.field(builder.use("st"), "len"), builder.number(50))),
                check(method("st", "has", builder.number(25))),
                check(method("st", "remove", builder.number(25))),
                check(builder.equal(builder.field(builder.use("st"), "len"), builder.number(49))),
                check(builder.not_(method("st", "has", builder.number(25)))),
                method("st", "add", builder.number(25)),
                method("st", "add", builder.number(25)),
                check(builder.equal(builder.field(builder.use("st"), "len"), builder.number(50))),
                *owned,
            )
        ]
    )
