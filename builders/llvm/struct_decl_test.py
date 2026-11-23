"""struct-decl-test.atz / struct-decl-err.atz: llvm apps exercising declared records (`record_declare` then
`record_impl`): a linked node whose field is a pointer to its own type, two mutually referencing records, and (the
err module) a field read on a record declared but not implemented, the build error. The app exits with the number of
failed checks (7)."""

from .. import target_mb as tm
from .app import AppTest

ERROR = "err"
BLOCKS = [("n1", "node"), ("n2", "node"), ("ba", "ra"), ("bb", "rb")]


def _types(builder, app, implement):
    """The declared records and their pointer types; `implement` gives them their fields (the err module skips
    `node`'s)."""
    lib = app.lib_v()
    app.let("ptr_cast", builder.field(lib, "ptr_cast"))
    for name in ["node", "ra", "rb"]:
        app.let(name, builder.call(builder.field(lib, "record_declare"), builder.string(name)))
        app.ptr("t_p" + name, name)

    def implement_record(name, fields):
        app.setup.append(
            builder.call(
                builder.field(lib, "record_impl"),
                builder.record(
                    builder.entry("rec", builder.use(name)), builder.entry("fields", builder.record(*fields))
                ),
            )
        )

    if implement:
        implement_record(
            "node", [builder.entry("next", builder.use("t_pnode")), builder.entry("v", builder.use("t_i32"))]
        )
    implement_record("ra", [builder.entry("pb", builder.use("t_prb")), builder.entry("x", builder.use("t_i32"))])
    implement_record("rb", [builder.entry("pa", builder.use("t_pra")), builder.entry("y", builder.use("t_i32"))])


def _checks(builder, lower_use, check, error):
    def field_of(pointer, name):
        """Field `name` of the record the pointer `ptr` points at (its element 0)."""
        return builder.module_builder.field(tm.pointer_at(builder, pointer, builder.number(0)), builder.string(name))

    def block(name, to):
        return tm.convert(builder, lower_use("ptr_cast"), builder.call(lower_use(name), builder.tuple()), lower_use(to))

    first_node, second_node, record_a_pointer, record_b_pointer = (
        builder.use("p1"),
        builder.use("p2"),
        builder.use("pa"),
        builder.use("pb"),
    )
    if error:
        return [
            builder.let("p1", block("n1", "t_pnode")),
            check(builder.equal(field_of(first_node, "v"), builder.number(1))),
        ]
    return [
        builder.let("p1", block("n1", "t_pnode")),
        builder.let("p2", block("n2", "t_pnode")),
        # a self-referencing record: the pointer field is a place, and the pointee is read through it
        builder.module_builder.set(field_of(first_node, "v"), builder.number(1)),
        builder.module_builder.set(field_of(first_node, "next"), second_node),
        builder.module_builder.set(field_of(second_node, "v"), builder.number(2)),
        builder.module_builder.set(field_of(second_node, "next"), first_node),
        check(builder.equal(field_of(first_node, "next"), second_node)),
        check(builder.equal(field_of(field_of(first_node, "next"), "v"), builder.number(2))),
        check(builder.equal(field_of(field_of(field_of(first_node, "next"), "next"), "v"), builder.number(1))),
        check(builder.equal(field_of(field_of(second_node, "next"), "v"), builder.number(1))),
        # two mutually referencing records
        builder.let("pa", block("ba", "t_pra")),
        builder.let("pb", block("bb", "t_prb")),
        builder.module_builder.set(field_of(record_a_pointer, "x"), builder.number(10)),
        builder.module_builder.set(field_of(record_a_pointer, "pb"), record_b_pointer),
        builder.module_builder.set(field_of(record_b_pointer, "y"), builder.number(20)),
        builder.module_builder.set(field_of(record_b_pointer, "pa"), record_a_pointer),
        check(builder.equal(field_of(field_of(record_a_pointer, "pb"), "y"), builder.number(20))),
        check(builder.equal(field_of(field_of(record_b_pointer, "pa"), "x"), builder.number(10))),
        check(builder.equal(field_of(field_of(field_of(record_a_pointer, "pb"), "pa"), "x"), builder.number(10))),
    ]


def module(builder, mode=None):
    app = AppTest(builder)
    _types(builder, app, mode != ERROR)
    for name, type_name in BLOCKS:
        app.block(name, type_name)
    check = app.lower()
    return app.finish(_checks(builder, app.lo, check, mode == ERROR))
