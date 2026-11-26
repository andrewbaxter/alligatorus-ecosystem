"""record_test.atz: an llvm app exercising record_llvm.atz: a record
of an i32, an f64, an owned block (destroyed with the record, counted into a cell), an (i32, i32) pair and an
(f64, i32) tuple, read and assigned through its field places, an empty record, a record keyed by other keys, and the
consuming field take (`take((record_value, key))`) of a record of two owned blocks and an i32: an owned field taken out
of a bound record (the other block dropped at the take, once; the taken one where its binding drops), the i32 taken out
of one (both blocks dropped) and out of a temporary; it exits with its number of failed checks (the platform checks the
heap balance: every record freed).

`error_step="take_use"` (record_test_error_take_use.atz) uses the record after a take moved it: it must fail to build.
"""

from .. import target_builder

from ..source_builder import entry
from ..target_builder import convert
from . import record
from ..llvm.app import AppTest


def _keys(builder, staged):
    """The non-string field keys: an integer, a boolean, a record and a unique (a builtin's; lowered into staged
    code, which has no builtins in scope)."""
    unique = builder.module_builder.eval_aspect_drop_dynamic_id()
    return [
        builder.number(3),
        builder.boolean(True),
        builder.module_builder.record([(builder.string("first"), builder.number(1))]),
        builder.lower(unique) if staged else unique,
    ]


def module(builder, error_step=None):
    app = AppTest(builder)
    library = app.target_use()
    for name in ["void", "f64"]:
        app.primitive(name)
    app.pointer_type("type_pointer_void", "type_void")
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(library, "pointer_cast"))
    app.let(
        "pair_type",
        builder.call(builder.field(library, "tuple"), builder.tuple(builder.use("type_i32"), builder.use("type_i32"))),
    )
    app.let(
        "mixed_type",
        builder.call(builder.field(library, "tuple"), builder.tuple(builder.use("type_f64"), builder.use("type_i32"))),
    )
    app.function_type("unary_function_type", ["type_pointer_void"], "type_void")
    for name in ["counter_cell", "block_cell"]:
        app.block(name, "type_i32")
    check = app.top_start()
    top = app.top
    lower_use = app.lower_use

    def cell(pointer):
        return target_builder.pointer_at(
            builder,
            convert(builder, lower_use("pointer_cast"), pointer, lower_use("type_pointer_i32")),
            builder.number(0),
        )

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        static_block = builder.call(lower_use(name), builder.tuple())
        return convert(builder, lower_use("pointer_cast"), static_block, lower_use("type_pointer_void"))

    counter = cell(block("counter_cell"))
    top.append(
        builder.let(
            "block_destroy",
            builder.call(
                builder.field(library, "function_dependency"),
                builder.record(
                    entry("name", builder.string("block_destroy")),
                    entry("parameters", builder.tuple(builder.string("context"))),
                    entry("type", builder.use("unary_function_type")),
                    entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    counter, builder.module_builder.operator_add(counter, builder.number(1))
                                )
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "block_destructor",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("type_pointer_void")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("block_destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("block_type", builder.field(builder.use("block_destructor"), "type")))
    top.append(builder.let("block_own", builder.field(builder.use("block_destructor"), "own")))

    # The record types.
    top.append(builder.let("record", builder.import_local("record", record.FILE)))
    top.append(
        builder.let(
            "main_record",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.record(
                            entry("number", builder.use("type_i32")),
                            entry("real", builder.use("type_f64")),
                            entry("block", builder.use("block_type")),
                            entry("pair", builder.use("pair_type")),
                            entry("mixed", builder.use("mixed_type")),
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("main_record_new", builder.field(builder.use("main_record"), "new")))
    # two owned blocks and an i32: the consuming take
    top.append(
        builder.let(
            "take_record",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.record(
                            entry("taken", builder.use("block_type")),
                            entry("other", builder.use("block_type")),
                            entry("number", builder.use("type_i32")),
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("take_record_new", builder.field(builder.use("take_record"), "new")))
    top.append(builder.let("take_record_take", builder.field(builder.use("take_record"), "take")))
    top.append(
        builder.let(
            "empty",
            builder.call(
                builder.field(builder.use("record"), "type"), builder.record(entry("fields", builder.record()))
            ),
        )
    )
    top.append(builder.let("empty_new", builder.field(builder.use("empty"), "new")))
    # a record whose fields are keyed by an integer, a boolean, a record and a unique
    top.append(
        builder.let(
            "keyed",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.module_builder.record(
                            [(key, builder.use("type_i32")) for key in _keys(builder, False)]
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("keyed_new", builder.field(builder.use("keyed"), "new")))

    def block_cell(name):
        return target_builder.pointer_at(
            builder,
            convert(
                builder,
                lower_use("pointer_cast"),
                builder.call(lower_use(name), builder.tuple()),
                lower_use("type_pointer_i32"),
            ),
            builder.number(0),
        )

    def field_of(binding, name):
        return builder.field(builder.use(binding), name)

    def pair(first, second):
        return builder.module_builder.as_(
            builder.tuple(builder.number(first), builder.number(second)), lower_use("pair_type")
        )

    def counted(count):
        return check(builder.equal(block_cell("counter_cell"), builder.number(count)))

    def take_record(number):
        return builder.call(
            lower_use("take_record_new"),
            builder.record(
                entry("taken", builder.module_builder.as_(block("block_cell"), lower_use("block_own"))),
                entry("other", builder.module_builder.as_(block("block_cell"), lower_use("block_own"))),
                entry("number", builder.number(number)),
            ),
        )

    def take(record_value, key):
        return builder.call(lower_use("take_record_take"), builder.tuple(record_value, builder.string(key)))

    if error_step == "take_use":
        return app.finish(
            [
                builder.sequence(
                    builder.let("taker", take_record(5)),
                    builder.let("taken_block", take(builder.use("taker"), "taken")),
                    check(builder.equal(field_of("taker", "number"), builder.number(5))),
                )
            ]
        )
    assert error_step is None, error_step
    takes = [
        builder.module_builder.set(block_cell("counter_cell"), builder.number(0)),
        # an owned field taken out of a bound record: the other block drops at the take, the taken one with
        # `taken_block`
        builder.sequence(
            builder.let("taker", take_record(5)),
            builder.let("taken_block", take(builder.use("taker"), "taken")),
            counted(1),
            check(
                builder.equal(
                    target_builder.pointer_at(
                        builder,
                        convert(
                            builder,
                            lower_use("pointer_cast"),
                            target_builder.sys_raw(
                                builder,
                                builder.use("taken_block"),
                                builder.lower(builder.field(builder.use("destructor"), "raw_key")),
                            ),
                            lower_use("type_pointer_i32"),
                        ),
                        builder.number(0),
                    ),
                    builder.number(7),
                )
            ),
        ),
        counted(2),
        # a plain field taken: both blocks drop at the take
        builder.sequence(
            builder.let("taker", take_record(6)),
            builder.let("taken_number", take(builder.use("taker"), "number")),
            counted(4),
            check(builder.equal(builder.use("taken_number"), builder.number(6))),
        ),
        counted(4),
        # out of a temporary
        check(builder.equal(take(take_record(8), "number"), builder.number(8))),
        counted(6),
    ]
    return app.finish(
        [
            builder.module_builder.set(block_cell("counter_cell"), builder.number(0)),
            builder.module_builder.set(block_cell("block_cell"), builder.number(7)),
            builder.sequence(
                builder.let(
                    "block",
                    builder.module_builder.as_(
                        block("block_cell"),
                        lower_use("block_own"),
                    ),
                ),
                builder.let(
                    "record_value",
                    builder.call(
                        lower_use("main_record_new"),
                        builder.record(
                            entry("number", builder.number(3)),
                            entry("real", builder.module_builder.as_(builder.number(2.5), lower_use("type_f64"))),
                            entry("block", builder.call(builder.field(builder.use("block"), "move"), builder.tuple())),
                            entry("pair", pair(1, 2)),
                            entry(
                                "mixed",
                                builder.module_builder.as_(
                                    builder.tuple(
                                        builder.module_builder.as_(builder.number(0.5), lower_use("type_f64")),
                                        builder.number(9),
                                    ),
                                    lower_use("mixed_type"),
                                ),
                            ),
                        ),
                    ),
                ),
                check(builder.equal(field_of("record_value", "number"), builder.number(3))),
                check(builder.equal(field_of("record_value", "real"), builder.number(2.5))),
                # the owned field's raw block (a reference to an owned field is not its plain under): the block's cell
                check(
                    builder.equal(
                        target_builder.pointer_at(
                            builder,
                            convert(
                                builder,
                                lower_use("pointer_cast"),
                                target_builder.sys_raw(
                                    builder,
                                    field_of("record_value", "block"),
                                    builder.lower(builder.field(builder.use("destructor"), "raw_key")),
                                ),
                                lower_use("type_pointer_i32"),
                            ),
                            builder.number(0),
                        ),
                        builder.number(7),
                    )
                ),
                builder.module_builder.set(
                    field_of("record_value", "number"),
                    builder.module_builder.operator_add(field_of("record_value", "number"), builder.number(4)),
                ),
                builder.module_builder.set(
                    field_of("record_value", "real"),
                    builder.module_builder.operator_mul(field_of("record_value", "real"), builder.number(2)),
                ),
                check(builder.equal(field_of("record_value", "number"), builder.number(7))),
                check(builder.equal(field_of("record_value", "real"), builder.number(5))),
                # tuple fields: read by component, assigned whole, without disturbing their neighbours
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("record_value", "pair"), builder.number(0)),
                        builder.number(1),
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("record_value", "pair"), builder.number(1)),
                        builder.number(2),
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("record_value", "mixed"), builder.number(0)),
                        builder.number(0.5),
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("record_value", "mixed"), builder.number(1)),
                        builder.number(9),
                    )
                ),
                builder.module_builder.set(field_of("record_value", "pair"), pair(5, 6)),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("record_value", "pair"), builder.number(0)),
                        builder.number(5),
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("record_value", "pair"), builder.number(1)),
                        builder.number(6),
                    )
                ),
                check(builder.equal(field_of("record_value", "number"), builder.number(7))),
                check(builder.equal(field_of("record_value", "real"), builder.number(5))),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("record_value", "mixed"), builder.number(1)),
                        builder.number(9),
                    )
                ),
                builder.let("empty_value", builder.call(lower_use("empty_new"), builder.record())),
                # fields keyed by other kinds of keys: made, read and assigned by those keys
                builder.let(
                    "keyed_value",
                    builder.call(
                        lower_use("keyed_new"),
                        builder.module_builder.record(
                            [(key, builder.number(10 * (i + 1))) for i, key in enumerate(_keys(builder, True))]
                        ),
                    ),
                ),
                *[
                    check(
                        builder.equal(
                            builder.module_builder.field(builder.use("keyed_value"), key), builder.number(10 * (i + 1))
                        )
                    )
                    for i, key in enumerate(_keys(builder, True))
                ],
                builder.module_builder.set(
                    builder.module_builder.field(builder.use("keyed_value"), _keys(builder, True)[0]), builder.number(5)
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(builder.use("keyed_value"), _keys(builder, True)[0]),
                        builder.number(5),
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(builder.use("keyed_value"), _keys(builder, True)[3]),
                        builder.number(40),
                    )
                ),
                # nothing destroyed while r lives
                check(builder.equal(block_cell("counter_cell"), builder.number(0))),
            ),
            check(builder.equal(block_cell("counter_cell"), builder.number(1))),
            *takes,
        ],
    )
