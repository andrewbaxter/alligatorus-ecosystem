"""owned-tree-test.atz: an llvm app exercising a recursive owned structure on record-llvm.atz: a node record
`{v: i32, next: ptr(void)}` (the raw node type is the struct's pointer: a next link converts to and from it with
`ptr_cast`) whose drop dependency is declared (`llvm.func_declare`, at the level that lowers it:
a declaration does not cross a level) before `record.owning` makes the owned node type over it, and given its body
after: it adopts the next node as an owned node, so dropping the
root destroys the whole chain (counted into a cell). The exit status is the number of failed checks.
"""

from .. import target_mb as tm
from ..llvm.app import AppTest
from ..memory import destructor
from ..target_mb import convert
from . import record


def module(builder):
    app = AppTest(builder)
    library = app.lib_v()
    app.setup.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    app.setup.append(builder.let("record", builder.import_local("record", record.FILE)))
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.let(
        "null_pv",
        builder.call(
            builder.field(library, "ref_fn"),
            builder.record(builder.entry("ref", builder.string("null")), builder.entry("ty", builder.use("t_pv"))),
        ),
    )
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", builder.field(library, "ptr_cast"))
    app.block("count", "t_i32")
    app.let(
        "node_s",
        builder.call(
            builder.field(library, "record"),
            builder.record(builder.entry("v", builder.use("t_i32")), builder.entry("next", builder.use("t_pv"))),
        ),
    )
    app.setup.append(
        builder.let("o", builder.call(builder.field(builder.use("record"), "over"), builder.use("node_s")))
    )
    app.let("node_raw", builder.field(builder.use("o"), "raw"))
    app.fn_type("drop_fn_t", ["node_raw"], "t_void")
    check = app.lower()
    app.top.append(builder.let("record", builder.import_local("record", record.FILE)))
    app.top.append(
        builder.let(
            "node_drop",
            builder.call(
                builder.field(library, "func_declare"),
                builder.record(
                    builder.entry("name", builder.string("node_drop")),
                    builder.entry("params", builder.tuple(builder.string("self"))),
                    builder.entry("ty", builder.use("drop_fn_t")),
                ),
            ),
        )
    )
    app.top.append(
        builder.let(
            "nt",
            builder.call(
                builder.field(builder.use("record"), "owning"),
                builder.record(
                    builder.entry("struct", builder.use("node_s")), builder.entry("drop", builder.use("node_drop"))
                ),
            ),
        )
    )
    app.top.append(builder.let("node_new", builder.field(builder.use("nt"), "new")))
    # the drop adopts the next node back from its plain pointer (a sys layer's adoption)
    app.top.append(
        builder.let(
            "node_own",
            builder.field(
                builder.call(
                    builder.field(builder.use("destructor"), "owner_parts"), builder.field(builder.use("nt"), "type")
                ),
                "own",
            ),
        )
    )
    lower_use = app.lo
    counter = tm.pointer_at(
        builder,
        convert(builder, lower_use("ptr_cast"), builder.call(lower_use("count"), builder.tuple()), lower_use("t_pi32")),
        builder.number(0),
    )
    null = lower_use("null_pv")

    def as_raw(pointer):
        return convert(builder, lower_use("ptr_cast"), pointer, lower_use("node_raw"))

    def as_node(pointer):
        return builder.module_builder.as_(as_raw(pointer), lower_use("node_own"))

    # The drop: counts, then adopts the next node (when there is one) so its drop runs too.
    app.top.append(
        builder.let(
            "node_drop",
            builder.call(
                builder.field(library, "func_impl"),
                builder.record(
                    builder.entry("dep", builder.use("node_drop")),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    counter, builder.module_builder.operator_add(counter, builder.number(1))
                                ),
                                builder.let("nx", builder.field(builder.use("self"), "next")),
                                builder.if_only(
                                    builder.not_(builder.equal(builder.use("nx"), null)),
                                    builder.sequence(builder.let("__c", as_node(builder.use("nx")))),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )

    def node(value, next_):
        return builder.call(
            lower_use("node_new"),
            builder.record(builder.entry("v", builder.number(value)), builder.entry("next", next_)),
        )

    def forgotten(name):
        return convert(
            builder,
            lower_use("ptr_cast"),
            tm.sys_forget(
                builder, builder.use(name), builder.lower(builder.field(builder.use("destructor"), "forget_key"))
            ),
            lower_use("t_pv"),
        )

    return app.finish(
        [
            builder.module_builder.set(counter, builder.number(0)),
            builder.sequence(
                builder.let("a", node(1, null)),
                builder.let("b", node(2, forgotten("a"))),
                builder.let("c", node(3, forgotten("b"))),
                check(builder.equal(builder.field(builder.use("c"), "v"), builder.number(3))),
                # the chain is reachable through the plain pointers
                check(
                    builder.equal(
                        builder.field(as_raw(builder.field(builder.use("c"), "next")), "v"),
                        builder.number(2),
                    )
                ),
                check(builder.equal(counter, builder.number(0))),
            ),
            # dropping the root destroyed all three nodes
            check(builder.equal(counter, builder.number(3))),
        ]
    )
