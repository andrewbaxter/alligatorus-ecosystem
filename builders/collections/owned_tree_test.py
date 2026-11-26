"""owned_tree_test.atz: an llvm app exercising a recursive owned structure on record_llvm.atz: a node record
`{value: i32, next: ptr(void)}` (the raw node type is the struct's pointer: a next link converts to and from it with
`pointer_cast`) whose drop dependency is declared (`llvm.function_declare`, at the level that lowers it:
a declaration does not cross a level) before `record.owning` makes the owned node type over it, and given its body
after: it adopts the next node as an owned node, so dropping the
root destroys the whole chain (counted into a cell). The exit status is the number of failed checks.
"""

from .. import target_builder
from ..llvm.app import AppTest
from ..memory import destructor
from ..target_builder import convert
from . import record


def module(builder):
    app = AppTest(builder)
    library = app.target_use()
    app.setup.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    app.setup.append(builder.let("record", builder.import_local("record", record.FILE)))
    app.primitive("void")
    app.pointer_type("type_pointer_void", "type_void")
    app.let(
        "null_pointer",
        builder.call(
            builder.field(library, "reference_function"),
            builder.record(
                builder.entry("ref", builder.string("null")), builder.entry("type", builder.use("type_pointer_void"))
            ),
        ),
    )
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(library, "pointer_cast"))
    app.block("count", "type_i32")
    app.let(
        "node_struct",
        builder.call(
            builder.field(library, "record"),
            builder.record(
                builder.entry("value", builder.use("type_i32")), builder.entry("next", builder.use("type_pointer_void"))
            ),
        ),
    )
    app.setup.append(
        builder.let("node_over", builder.call(builder.field(builder.use("record"), "over"), builder.use("node_struct")))
    )
    app.let("node_raw", builder.field(builder.use("node_over"), "raw"))
    app.function_type("drop_function_type", ["node_raw"], "type_void")
    check = app.top_start()
    app.top.append(builder.let("record", builder.import_local("record", record.FILE)))
    app.top.append(
        builder.let(
            "node_drop",
            builder.call(
                builder.field(library, "function_declare"),
                builder.record(
                    builder.entry("name", builder.string("node_drop")),
                    builder.entry("parameters", builder.tuple(builder.string("self"))),
                    builder.entry("type", builder.use("drop_function_type")),
                ),
            ),
        )
    )
    app.top.append(
        builder.let(
            "owned_node",
            builder.call(
                builder.field(builder.use("record"), "owning"),
                builder.record(
                    builder.entry("struct", builder.use("node_struct")), builder.entry("drop", builder.use("node_drop"))
                ),
            ),
        )
    )
    app.top.append(builder.let("node_new", builder.field(builder.use("owned_node"), "new")))
    # the drop adopts the next node back from its plain pointer (a sys layer's adoption)
    app.top.append(
        builder.let(
            "node_own",
            builder.field(
                builder.call(
                    builder.field(builder.use("destructor"), "owner_parts"),
                    builder.field(builder.use("owned_node"), "type"),
                ),
                "own",
            ),
        )
    )
    lower_use = app.lower_use
    counter = target_builder.pointer_at(
        builder,
        convert(
            builder,
            lower_use("pointer_cast"),
            builder.call(lower_use("count"), builder.tuple()),
            lower_use("type_pointer_i32"),
        ),
        builder.number(0),
    )
    null = lower_use("null_pointer")

    def as_raw(pointer):
        return convert(builder, lower_use("pointer_cast"), pointer, lower_use("node_raw"))

    def as_node(pointer):
        return builder.module_builder.as_(as_raw(pointer), lower_use("node_own"))

    # The drop: counts, then adopts the next node (when there is one) so its drop runs too.
    app.top.append(
        builder.let(
            "node_drop",
            builder.call(
                builder.field(library, "function_implementation"),
                builder.record(
                    builder.entry("dependency", builder.use("node_drop")),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    counter, builder.module_builder.operator_add(counter, builder.number(1))
                                ),
                                builder.let("next_node", builder.field(builder.use("self"), "next")),
                                builder.if_only(
                                    builder.not_(builder.equal(builder.use("next_node"), null)),
                                    builder.sequence(builder.let("__child", as_node(builder.use("next_node")))),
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
            builder.record(builder.entry("value", builder.number(value)), builder.entry("next", next_)),
        )

    def forgotten(name):
        return convert(
            builder,
            lower_use("pointer_cast"),
            target_builder.sys_forget(
                builder, builder.use(name), builder.lower(builder.field(builder.use("destructor"), "forget_key"))
            ),
            lower_use("type_pointer_void"),
        )

    return app.finish(
        [
            builder.module_builder.set(counter, builder.number(0)),
            builder.sequence(
                builder.let("tail", node(1, null)),
                builder.let("middle", node(2, forgotten("tail"))),
                builder.let("root", node(3, forgotten("middle"))),
                check(builder.equal(builder.field(builder.use("root"), "value"), builder.number(3))),
                # the chain is reachable through the plain pointers
                check(
                    builder.equal(
                        builder.field(as_raw(builder.field(builder.use("root"), "next")), "value"),
                        builder.number(2),
                    )
                ),
                check(builder.equal(counter, builder.number(0))),
            ),
            # dropping the root destroyed all three nodes
            check(builder.equal(counter, builder.number(3))),
        ]
    )
