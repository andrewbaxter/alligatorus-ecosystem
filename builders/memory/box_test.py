"""box-test.atz: an llvm app over box-, shared- and cell-llvm.atz. The element is a
record `{resource: block, number: i32}` whose `block` is a destructor.atz type over `ptr(void)` counting its destroys
into a zeroed global. The app exits with 0, else the number of the first check that failed:
- a box of the record: `number` read through `get()` (5), assigned in place and read again (7), the block assigned in
  place (the old one destroyed at once: 1), the box dropped (its record's block: 2);
- a box moved to another binding: dropped once (3);
- a box of an i32: assigned through `get()` and read back (nothing drops);
- a box of a box of the record: the inner record's `number` read through both `get()`s, the outer box dropped (4);
- a shared record cloned twice (one clone dropped early): `number` read through two owners, nothing destroyed while an
  owner lives (4 still), the last owner's drop destroys the block once (5);
- a cell of the record: two readers at once (`number` 3 through both), then a writer assigning `number` (4), then a
  reader seeing it, the cell dropped (6); a reader and a writer one after another in a loop (each guard released at
  the end of its round);
- a shared cell (the editor's state shape): a writer through one owner, a reader through another seeing the write,
  the last owner's drop (7).
`ERRORS` must fail to compile; `TRAPS` must trap: a writer while a reader lives (`read_write`), a
reader while a writer lives (`write_read`), two writers (`write_write`).
"""

from .. import target_builder

from ..llvm.app import typed_function_dependency
from ..root_mode import APP, platform_let, root_mode_finish

# modules that must fail to compile: a box of a borrow type (`borrow_element`: a stored reference carries a
# lifetime level), a shared value's element assigned through `get()` (`shared_set`: owners only share it), a box's
# element assigned through a shared borrow of the box (`ref_set`), a cell's element assigned through a reader
# (`reader_set`), a cell moved while a guard over it lives (`guard_move`: the guard holds a loan on it)
ERRORS = ["borrow_element", "shared_set", "ref_set", "reader_set", "guard_move"]
TRAPS = ["read_write", "write_read", "write_write"]


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, error=None):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("heap", builder.import_local("libc", "libc-hosted.atz")))
    library = builder.use("llvm")
    for type_name in ["i32", "void"]:
        top.append(builder.let("type_" + type_name, builder.field(library, type_name)))
    top.append(
        builder.let("type_pointer_void", builder.call(builder.field(library, "pointer"), builder.use("type_void")))
    )
    top.append(
        builder.let("type_pointer_i32", builder.call(builder.field(library, "pointer"), builder.use("type_i32")))
    )
    top.append(builder.let("pointer_cast", builder.field(library, "pointer_cast")))
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")),
                    builder.entry("type", builder.use("type_i32")),
                ),
            ),
        )
    )

    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                _lower_use(builder, "pointer_cast"),
                builder.call(_lower_use(builder, "count"), builder.tuple()),
                _lower_use(builder, "type_pointer_i32"),
            ),
            builder.number(0),
        )

    top.append(
        typed_function_dependency(
            builder,
            library,
            "destroy",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "heap"), "free"), builder.use("pointer")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for field, name in [("type", "block_type"), ("own", "block_owned"), ("ref", "block_reference")]:
        top.append(builder.let(name, builder.field(builder.use("block"), field)))
    top.append(
        builder.let(
            "record_type",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("resource", builder.use("block_type")),
                    builder.entry("number", builder.use("type_i32")),
                ),
            ),
        )
    )
    top.append(builder.let("box", builder.import_local("box", "box-llvm.atz")))
    top.append(
        builder.let("box_record", builder.call(builder.field(builder.use("box"), "type"), builder.use("record_type")))
    )
    top.append(builder.let("box_i32", builder.call(builder.field(builder.use("box"), "type"), builder.use("type_i32"))))
    top.append(
        builder.let(
            "box_box",
            builder.call(builder.field(builder.use("box"), "type"), builder.field(builder.use("box_record"), "type")),
        )
    )
    top.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    top.append(
        builder.let(
            "shared_record", builder.call(builder.field(builder.use("shared"), "type"), builder.use("record_type"))
        )
    )
    top.append(builder.let("cell_module", builder.import_local("cell", "cell-llvm.atz")))
    top.append(
        builder.let(
            "cell_record", builder.call(builder.field(builder.use("cell_module"), "type"), builder.use("record_type"))
        )
    )
    top.append(
        builder.let(
            "shared_cell",
            builder.call(
                builder.field(builder.use("shared"), "type"), builder.field(builder.use("cell_record"), "type")
            ),
        )
    )
    if error == "borrow_element":
        top.append(
            builder.let("bad", builder.call(builder.field(builder.use("box"), "type"), builder.use("block_reference")))
        )

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_i32"))

    def block():
        # the test's counted resource: a block adopted by the destructor type under test
        return builder.module_builder.as_(
            builder.call(builder.field(_lower_use(builder, "heap"), "malloc"), builder.number(16)),
            _lower_use(builder, "block_owned"),
        )

    def row(number):
        return builder.module_builder.as_(
            builder.record(builder.entry("resource", block()), builder.entry("number", i32(number))),
            _lower_use(builder, "record_type"),
        )

    def new(library_name, value):
        return builder.call(builder.lower(builder.field(builder.use(library_name), "new")), value)

    def get(value):
        return builder.call(builder.field(value, "get"), builder.tuple())

    numbers = iter(range(1, 100))

    def check(condition):
        """The first failed check's number is the status."""
        number = next(numbers)
        return builder.if_only(
            builder.module_builder.operator_and(
                builder.not_(condition), builder.equal(builder.use("fails"), builder.number(0))
            ),
            builder.module_builder.set(builder.use("fails"), i32(number)),
        )

    def destroyed(count):
        return check(builder.equal(cell(), builder.number(count)))

    statements = [
        builder.let("fails", i32(0)),
        builder.sequence(
            builder.let("boxed", new("box_record", row(5))),
            check(builder.equal(builder.field(get(builder.use("boxed")), "number"), builder.number(5))),
            builder.module_builder.set(builder.field(get(builder.use("boxed")), "number"), i32(7)),
            check(builder.equal(builder.field(get(builder.use("boxed")), "number"), builder.number(7))),
            destroyed(0),
            builder.module_builder.set(builder.field(get(builder.use("boxed")), "resource"), block()),
            destroyed(1),
        ),
        destroyed(2),
        builder.sequence(
            builder.let("boxed", new("box_record", row(1))),
            builder.let("moved", builder.call(builder.field(builder.use("boxed"), "move"), builder.tuple())),
        ),
        destroyed(3),
        builder.sequence(
            builder.let("boxed_i32", new("box_i32", i32(5))),
            builder.module_builder.set(get(builder.use("boxed_i32")), i32(6)),
            check(builder.equal(get(builder.use("boxed_i32")), builder.number(6))),
        ),
        destroyed(3),
        builder.sequence(
            builder.let("outer", new("box_box", new("box_record", row(4)))),
            check(builder.equal(builder.field(get(get(builder.use("outer"))), "number"), builder.number(4))),
        ),
        destroyed(4),
    ]

    def clone(library_name, owner):
        return builder.call(builder.lower(builder.field(builder.use(library_name), "clone")), owner)

    def guard(kind, cell):
        return builder.call(builder.lower(builder.field(builder.use("cell_record"), kind)), cell)

    loop = builder.lower(builder.field(library, "loop"))
    statements += [
        builder.sequence(
            builder.let("shared_owner", new("shared_record", row(9))),
            builder.let("second_owner", clone("shared_record", builder.use("shared_owner"))),
            builder.sequence(builder.let("third_owner", clone("shared_record", builder.use("second_owner")))),
            check(builder.equal(builder.field(get(builder.use("shared_owner")), "number"), builder.number(9))),
            check(builder.equal(builder.field(get(builder.use("second_owner")), "number"), builder.number(9))),
            destroyed(4),
        ),
        destroyed(5),
        builder.sequence(
            builder.let("cell", new("cell_record", row(3))),
            builder.sequence(
                builder.let("first_reader", guard("read", builder.use("cell"))),
                builder.let("second_reader", guard("read", builder.use("cell"))),
                check(builder.equal(builder.field(get(builder.use("first_reader")), "number"), builder.number(3))),
                check(builder.equal(builder.field(get(builder.use("second_reader")), "number"), builder.number(3))),
            ),
            builder.sequence(
                builder.let("writer", guard("write", builder.use("cell"))),
                builder.module_builder.set(builder.field(get(builder.use("writer")), "number"), i32(4)),
            ),
            builder.sequence(
                builder.let("reader", guard("read", builder.use("cell"))),
                check(builder.equal(builder.field(get(builder.use("reader")), "number"), builder.number(4))),
            ),
            builder.let("i", i32(0)),
            builder.module_builder.labeled(
                "rounds",
                builder.foreach(
                    loop,
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.equal(builder.use("i"), builder.number(3)),
                            builder.module_builder.return_label("rounds"),
                        ),
                        builder.sequence(
                            builder.let("reader", guard("read", builder.use("cell"))),
                            check(
                                builder.equal(builder.field(get(builder.use("reader")), "number"), builder.number(4))
                            ),
                        ),
                        builder.sequence(
                            builder.let("writer", guard("write", builder.use("cell"))),
                            builder.module_builder.set(builder.field(get(builder.use("writer")), "number"), i32(4)),
                        ),
                        builder.module_builder.set(
                            builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                        ),
                    ),
                ),
            ),
            destroyed(5),
        ),
        destroyed(6),
        builder.sequence(
            builder.let("cell_owner", new("shared_cell", new("cell_record", row(1)))),
            builder.let("second_cell_owner", clone("shared_cell", builder.use("cell_owner"))),
            builder.sequence(
                builder.let("writer", guard("write", get(builder.use("second_cell_owner")))),
                builder.module_builder.set(builder.field(get(builder.use("writer")), "number"), i32(8)),
            ),
            builder.sequence(
                builder.let("reader", guard("read", get(builder.use("cell_owner")))),
                check(builder.equal(builder.field(get(builder.use("reader")), "number"), builder.number(8))),
            ),
            destroyed(6),
        ),
        destroyed(7),
    ]
    if error in TRAPS:
        first, second = {
            "read_write": ("read", "write"),
            "write_read": ("write", "read"),
            "write_write": ("write", "write"),
        }[error]
        statements = [
            builder.let("fails", i32(0)),
            builder.let("cell", new("cell_record", row(1))),
            builder.let("first_guard", guard(first, builder.use("cell"))),
            builder.let("second_guard", guard(second, builder.use("cell"))),
        ]
    if error == "reader_set":
        statements = [
            builder.let("fails", i32(0)),
            builder.let("cell", new("cell_record", row(1))),
            builder.let("reader", guard("read", builder.use("cell"))),
            builder.module_builder.set(builder.field(get(builder.use("reader")), "number"), i32(2)),
        ]
    if error == "guard_move":
        statements = [
            builder.let("fails", i32(0)),
            builder.let("cell", new("cell_record", row(1))),
            builder.let("reader", guard("read", builder.use("cell"))),
            builder.let("moved", builder.call(builder.field(builder.use("cell"), "move"), builder.tuple())),
            check(builder.equal(builder.field(get(builder.use("reader")), "number"), builder.number(1))),
        ]
    if error == "shared_set":
        statements = [
            builder.let("fails", i32(0)),
            builder.let("shared_owner", new("shared_record", row(1))),
            builder.module_builder.set(builder.field(get(builder.use("shared_owner")), "number"), i32(2)),
        ]
    if error == "ref_set":
        statements = [
            builder.let("fails", i32(0)),
            builder.let("boxed", new("box_record", row(1))),
            builder.let(
                "reader",
                builder.module_builder.as_(
                    builder.use("boxed"), builder.field(_lower_use(builder, "box_record"), "ref")
                ),
            ),
            builder.module_builder.set(builder.field(get(builder.use("reader")), "number"), i32(2)),
        ]
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(library, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry(
                        "body", builder.stage(builder.sequence(*statements, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
