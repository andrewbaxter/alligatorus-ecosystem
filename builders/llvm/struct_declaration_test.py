"""struct_declaration_test.atz / struct_declaration_error.atz: llvm apps exercising declared records (`record_declare`
then `record_implementation`): a linked node whose field is a pointer to its own type, two mutually referencing records,
and (the error module) a field read on a record declared but not implemented, the build error. The app exits with the
number of failed checks (7)."""

from .. import target_builder
from .app import AppTest

ERROR = "error"
BLOCKS = [
    ("first_node_block", "node"),
    ("second_node_block", "node"),
    ("record_a_block", "record_a"),
    ("record_b_block", "record_b"),
]


def _types(builder, app, implement):
    """The declared records and their pointer types; `implement` gives them their fields (the error module skips
    `node`'s)."""
    library = app.target_use()
    app.let("pointer_cast", builder.field(library, "pointer_cast"))
    for name in ["node", "record_a", "record_b"]:
        app.let(name, builder.call(builder.field(library, "record_declare"), builder.string(name)))
        app.pointer_type("type_pointer_" + name, name)

    def implement_record(name, fields):
        app.setup.append(
            builder.call(
                builder.field(library, "record_implementation"),
                builder.record(
                    builder.entry("record", builder.use(name)), builder.entry("fields", builder.record(*fields))
                ),
            )
        )

    if implement:
        implement_record(
            "node",
            [builder.entry("next", builder.use("type_pointer_node")), builder.entry("value", builder.use("type_i32"))],
        )
    implement_record(
        "record_a",
        [
            builder.entry("pointer_b", builder.use("type_pointer_record_b")),
            builder.entry("number_a", builder.use("type_i32")),
        ],
    )
    implement_record(
        "record_b",
        [
            builder.entry("pointer_a", builder.use("type_pointer_record_a")),
            builder.entry("number_b", builder.use("type_i32")),
        ],
    )


def _checks(builder, lower_use, check, error):
    def field_of(pointer, name):
        """Field `name` of the record the pointer `ptr` points at (its element 0)."""
        return builder.module_builder.field(
            target_builder.pointer_at(builder, pointer, builder.number(0)), builder.string(name)
        )

    def block(name, to):
        return target_builder.convert(
            builder, lower_use("pointer_cast"), builder.call(lower_use(name), builder.tuple()), lower_use(to)
        )

    first_node, second_node, record_a_pointer, record_b_pointer = (
        builder.use("first_node"),
        builder.use("second_node"),
        builder.use("record_a_pointer"),
        builder.use("record_b_pointer"),
    )
    if error:
        return [
            builder.let("first_node", block("first_node_block", "type_pointer_node")),
            check(builder.equal(field_of(first_node, "value"), builder.number(1))),
        ]
    return [
        builder.let("first_node", block("first_node_block", "type_pointer_node")),
        builder.let("second_node", block("second_node_block", "type_pointer_node")),
        # a self-referencing record: the pointer field is a place, and the pointee is read through it
        builder.module_builder.set(field_of(first_node, "value"), builder.number(1)),
        builder.module_builder.set(field_of(first_node, "next"), second_node),
        builder.module_builder.set(field_of(second_node, "value"), builder.number(2)),
        builder.module_builder.set(field_of(second_node, "next"), first_node),
        check(builder.equal(field_of(first_node, "next"), second_node)),
        check(builder.equal(field_of(field_of(first_node, "next"), "value"), builder.number(2))),
        check(builder.equal(field_of(field_of(field_of(first_node, "next"), "next"), "value"), builder.number(1))),
        check(builder.equal(field_of(field_of(second_node, "next"), "value"), builder.number(1))),
        # two mutually referencing records
        builder.let("record_a_pointer", block("record_a_block", "type_pointer_record_a")),
        builder.let("record_b_pointer", block("record_b_block", "type_pointer_record_b")),
        builder.module_builder.set(field_of(record_a_pointer, "number_a"), builder.number(10)),
        builder.module_builder.set(field_of(record_a_pointer, "pointer_b"), record_b_pointer),
        builder.module_builder.set(field_of(record_b_pointer, "number_b"), builder.number(20)),
        builder.module_builder.set(field_of(record_b_pointer, "pointer_a"), record_a_pointer),
        check(builder.equal(field_of(field_of(record_a_pointer, "pointer_b"), "number_b"), builder.number(20))),
        check(builder.equal(field_of(field_of(record_b_pointer, "pointer_a"), "number_a"), builder.number(10))),
        check(
            builder.equal(
                field_of(field_of(field_of(record_a_pointer, "pointer_b"), "pointer_a"), "number_a"), builder.number(10)
            )
        ),
    ]


def module(builder, mode=None):
    app = AppTest(builder)
    _types(builder, app, mode != ERROR)
    for name, type_name in BLOCKS:
        app.block(name, type_name)
    check = app.top_start()
    return app.finish(_checks(builder, app.lower_use, check, mode == ERROR))
