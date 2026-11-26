"""struct_test.atz: an llvm app exercising a composite as a struct in memory through a pointer to it:
`p.name` on a `ptr(record)` is the field's place (load/store with the field type's own instruction, an `i1`
a byte), fields sit at C offsets (by alignment, in canonical key order), a nested record and a tuple field are
places too, and a tuple field assigns whole. The app exits with the number of failed checks (19)."""

from .. import target_builder
from .app import AppTest

BLOCKS = [
    ("scalars_block", "scalars_type"),
    ("nested_block", "nested_type"),
    ("tuple_block", "tuple_field_type"),
    ("cell", "type_i32"),
]


def _types(builder, app):
    """The record types and the pointer types."""
    library = app.target_use()
    app.let("pointer_cast", builder.field(library, "pointer_cast"))
    app.let(
        "scalars_type",
        builder.call(
            builder.field(library, "record"),
            builder.record(
                builder.entry("flag", builder.use("type_i1")),
                builder.entry("integer", builder.use("type_i32")),
                builder.entry("number", builder.use("type_f64")),
                builder.entry("pointer", builder.use("type_pointer_i32")),
            ),
        ),
    )
    app.let(
        "nested_type",
        builder.call(
            builder.field(library, "record"),
            builder.record(
                builder.entry("inner", builder.use("scalars_type")), builder.entry("outer", builder.use("type_i32"))
            ),
        ),
    )
    app.let(
        "pair_type",
        builder.call(builder.field(library, "tuple"), builder.tuple(builder.use("type_i32"), builder.use("type_i32"))),
    )
    app.let(
        "tuple_field_type",
        builder.call(
            builder.field(library, "record"),
            builder.record(
                builder.entry("pair", builder.use("pair_type")), builder.entry("word", builder.use("type_i32"))
            ),
        ),
    )
    for name in ["scalars_type", "nested_type", "tuple_field_type", "f64", "u8"]:
        app.pointer_type(
            "type_pointer_" + name.replace("_type", ""), name if name.endswith("_type") else "type_" + name
        )


def _checks(builder, lower_use, check):
    def field_of(base, name):
        return builder.module_builder.field(base, builder.string(name))

    def element_at(base, index):
        return target_builder.pointer_at(builder, base, builder.number(index))

    def block(name, to):
        return target_builder.convert(
            builder, lower_use("pointer_cast"), builder.call(lower_use(name), builder.tuple()), lower_use(to)
        )

    def view(name, to):
        return block(name, to)

    one = builder.use("one")
    return [
        builder.let("one", builder.module_builder.as_(builder.number(1), lower_use("type_i32"))),
        builder.let("scalars_pointer", block("scalars_block", "type_pointer_scalars")),
        builder.let("cell_pointer", block("cell", "type_pointer_i32")),
        # scalar fields through the pointer: each a place with its own load/store
        builder.module_builder.set(
            field_of(element_at(builder.use("scalars_pointer"), 0), "integer"), builder.number(7)
        ),
        builder.module_builder.set(
            field_of(element_at(builder.use("scalars_pointer"), 0), "number"), builder.number(2.5)
        ),
        builder.module_builder.set(
            field_of(element_at(builder.use("scalars_pointer"), 0), "flag"), builder.equal(one, builder.number(1))
        ),
        builder.module_builder.set(
            field_of(element_at(builder.use("scalars_pointer"), 0), "pointer"), builder.use("cell_pointer")
        ),
        check(builder.equal(field_of(element_at(builder.use("scalars_pointer"), 0), "integer"), builder.number(7))),
        check(builder.equal(field_of(element_at(builder.use("scalars_pointer"), 0), "number"), builder.number(2.5))),
        check(field_of(element_at(builder.use("scalars_pointer"), 0), "flag")),
        check(
            builder.equal(
                field_of(element_at(builder.use("scalars_pointer"), 0), "pointer"), builder.use("cell_pointer")
            )
        ),
        # C offsets in canonical key order: flag at 0 (one byte), integer at 4, number at 8
        check(builder.equal(element_at(view("scalars_block", "type_pointer_u8"), 0), builder.number(1))),
        check(builder.equal(element_at(view("scalars_block", "type_pointer_i32"), 1), builder.number(7))),
        check(builder.equal(element_at(view("scalars_block", "type_pointer_f64"), 1), builder.number(2.5))),
        # writing through the raw view reads back through the field
        builder.module_builder.set(element_at(view("scalars_block", "type_pointer_i32"), 1), builder.number(11)),
        check(builder.equal(field_of(element_at(builder.use("scalars_pointer"), 0), "integer"), builder.number(11))),
        # a nested record: its fields are places inside the outer one; outer follows the 24-byte inner at 24
        builder.let("nested_pointer", block("nested_block", "type_pointer_nested")),
        builder.module_builder.set(
            field_of(field_of(element_at(builder.use("nested_pointer"), 0), "inner"), "integer"), builder.number(3)
        ),
        builder.module_builder.set(
            field_of(field_of(element_at(builder.use("nested_pointer"), 0), "inner"), "number"), builder.number(1.5)
        ),
        builder.module_builder.set(field_of(element_at(builder.use("nested_pointer"), 0), "outer"), builder.number(9)),
        check(
            builder.equal(
                field_of(field_of(element_at(builder.use("nested_pointer"), 0), "inner"), "integer"), builder.number(3)
            )
        ),
        check(builder.equal(field_of(element_at(builder.use("nested_pointer"), 0), "outer"), builder.number(9))),
        check(builder.equal(element_at(view("nested_block", "type_pointer_i32"), 1), builder.number(3))),
        check(builder.equal(element_at(view("nested_block", "type_pointer_f64"), 1), builder.number(1.5))),
        check(builder.equal(element_at(view("nested_block", "type_pointer_i32"), 6), builder.number(9))),
        # a tuple field: its components are places (pair.0 at 0, pair.1 at 4, word at 8); assigned whole too
        builder.let("tuple_pointer", block("tuple_block", "type_pointer_tuple_field")),
        builder.module_builder.set(
            builder.module_builder.field(
                field_of(element_at(builder.use("tuple_pointer"), 0), "pair"), builder.number(1)
            ),
            builder.number(5),
        ),
        builder.module_builder.set(
            builder.module_builder.field(
                field_of(element_at(builder.use("tuple_pointer"), 0), "pair"), builder.number(0)
            ),
            builder.number(4),
        ),
        builder.module_builder.set(field_of(element_at(builder.use("tuple_pointer"), 0), "word"), builder.number(6)),
        check(
            builder.equal(
                builder.module_builder.field(
                    field_of(element_at(builder.use("tuple_pointer"), 0), "pair"), builder.number(1)
                ),
                builder.number(5),
            )
        ),
        check(builder.equal(element_at(view("tuple_block", "type_pointer_i32"), 0), builder.number(4))),
        check(builder.equal(element_at(view("tuple_block", "type_pointer_i32"), 1), builder.number(5))),
        check(builder.equal(element_at(view("tuple_block", "type_pointer_i32"), 2), builder.number(6))),
        builder.module_builder.set(
            field_of(element_at(builder.use("tuple_pointer"), 0), "pair"),
            builder.module_builder.as_(builder.tuple(builder.number(8), builder.number(9)), lower_use("pair_type")),
        ),
        check(builder.equal(element_at(view("tuple_block", "type_pointer_i32"), 1), builder.number(9))),
        check(builder.equal(field_of(element_at(builder.use("tuple_pointer"), 0), "word"), builder.number(6))),
    ]


def module(builder):
    app = AppTest(builder)
    for primitive in ["i1", "f64", "u8"]:
        app.primitive(primitive)
    app.pointer_type("type_pointer_i32", "type_i32")
    _types(builder, app)
    for name, type_name in BLOCKS:
        app.block(name, type_name)
    check = app.top_start()
    return app.finish(_checks(builder, app.lower_use, check))
