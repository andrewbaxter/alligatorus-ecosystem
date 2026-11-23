"""record-test.atz: an llvm app exercising record-llvm.atz: a record
of an i32, an f64, an owned block (destroyed with the record, counted into a cell), an (i32, i32) pair and an
(f64, i32) tuple, read and assigned through its field places, an empty record, a record keyed by other keys, and the
consuming field take (`take((r, key))`) of a record of two owned blocks and an i32: an owned field taken out of a bound
record (the other block dropped at the take, once; the taken one where its binding drops), the i32 taken out of one
(both blocks dropped) and out of a temporary; it exits with its number of failed checks (the platform checks the heap
balance: every record freed).

`err="take_use"` (record-test-err-take-use.atz) uses the record after a take moved it: it must fail to build.
"""

from .. import target_mb as tm

from ..eco_mb import entry
from ..target_mb import convert
from . import record
from ..llvm.app import AppTest


def _keys(builder, staged):
    """The non-string field keys: an integer, a boolean, a record and a unique (a builtin's; lowered into staged
    code, which has no builtins in scope)."""
    unique = builder.module_builder.eval_aspect_drop_dynamic_id()
    return [
        builder.number(3),
        builder.boolean(True),
        builder.module_builder.record([(builder.string("a"), builder.number(1))]),
        builder.lower(unique) if staged else unique,
    ]


def module(builder, error_step=None):
    app = AppTest(builder)
    library = app.lib_v()
    for name in ["void", "f64"]:
        app.prim(name)
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", builder.field(library, "ptr_cast"))
    app.let(
        "pair_t",
        builder.call(builder.field(library, "tuple"), builder.tuple(builder.use("t_i32"), builder.use("t_i32"))),
    )
    app.let(
        "q_t", builder.call(builder.field(library, "tuple"), builder.tuple(builder.use("t_f64"), builder.use("t_i32")))
    )
    app.fn_type("unary_t", ["t_pv"], "t_void")
    for name in ["counter_cell", "b_cell"]:
        app.block(name, "t_i32")
    check = app.lower()
    top = app.top
    lower_use = app.lo

    def cell(pointer):
        return tm.pointer_at(
            builder, convert(builder, lower_use("ptr_cast"), pointer, lower_use("t_pi32")), builder.number(0)
        )

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        static_block = builder.call(lower_use(name), builder.tuple())
        return convert(builder, lower_use("ptr_cast"), static_block, lower_use("t_pv"))

    counter = cell(block("counter_cell"))
    top.append(
        builder.let(
            "blk_destroy",
            builder.call(
                builder.field(library, "func_dep"),
                builder.record(
                    entry("name", builder.string("blk_destroy")),
                    entry("params", builder.tuple(builder.string("v"))),
                    entry("ty", builder.use("unary_t")),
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
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("t_pv")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("blk_destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("blk_t", builder.field(builder.use("blk_r"), "type")))
    top.append(builder.let("blk_own", builder.field(builder.use("blk_r"), "own")))

    # The record types.
    top.append(builder.let("record", builder.import_local("record", record.FILE)))
    top.append(
        builder.let(
            "r",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.record(
                            entry("n", builder.use("t_i32")),
                            entry("x", builder.use("t_f64")),
                            entry("b", builder.use("blk_t")),
                            entry("p", builder.use("pair_t")),
                            entry("q", builder.use("q_t")),
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("r_new", builder.field(builder.use("r"), "new")))
    # two owned blocks and an i32: the consuming take
    top.append(
        builder.let(
            "tr",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.record(
                            entry("k", builder.use("blk_t")),
                            entry("s", builder.use("blk_t")),
                            entry("n", builder.use("t_i32")),
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("tr_new", builder.field(builder.use("tr"), "new")))
    top.append(builder.let("tr_take", builder.field(builder.use("tr"), "take")))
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
            "kr",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields",
                        builder.module_builder.record([(key, builder.use("t_i32")) for key in _keys(builder, False)]),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("kr_new", builder.field(builder.use("kr"), "new")))

    def block_cell(name):
        return tm.pointer_at(
            builder,
            convert(
                builder, lower_use("ptr_cast"), builder.call(lower_use(name), builder.tuple()), lower_use("t_pi32")
            ),
            builder.number(0),
        )

    def field_of(binding, name):
        return builder.field(builder.use(binding), name)

    def pair(first, second):
        return builder.module_builder.as_(
            builder.tuple(builder.number(first), builder.number(second)), lower_use("pair_t")
        )

    def counted(count):
        return check(builder.equal(block_cell("counter_cell"), builder.number(count)))

    def take_record(number):
        return builder.call(
            lower_use("tr_new"),
            builder.record(
                entry("k", builder.module_builder.as_(block("b_cell"), lower_use("blk_own"))),
                entry("s", builder.module_builder.as_(block("b_cell"), lower_use("blk_own"))),
                entry("n", builder.number(number)),
            ),
        )

    def take(record_value, key):
        return builder.call(lower_use("tr_take"), builder.tuple(record_value, builder.string(key)))

    if error_step == "take_use":
        return app.finish(
            [
                builder.sequence(
                    builder.let("t", take_record(5)),
                    builder.let("kk", take(builder.use("t"), "k")),
                    check(builder.equal(field_of("t", "n"), builder.number(5))),
                )
            ]
        )
    assert error_step is None, error_step
    takes = [
        builder.module_builder.set(block_cell("counter_cell"), builder.number(0)),
        # an owned field taken out of a bound record: the other block drops at the take, the taken one with `kk`
        builder.sequence(
            builder.let("t", take_record(5)),
            builder.let("kk", take(builder.use("t"), "k")),
            counted(1),
            check(
                builder.equal(
                    tm.pointer_at(
                        builder,
                        convert(
                            builder,
                            lower_use("ptr_cast"),
                            tm.sys_raw(
                                builder,
                                builder.use("kk"),
                                builder.lower(builder.field(builder.use("destructor"), "raw_key")),
                            ),
                            lower_use("t_pi32"),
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
            builder.let("t", take_record(6)),
            builder.let("nn", take(builder.use("t"), "n")),
            counted(4),
            check(builder.equal(builder.use("nn"), builder.number(6))),
        ),
        counted(4),
        # out of a temporary
        check(builder.equal(take(take_record(8), "n"), builder.number(8))),
        counted(6),
    ]
    return app.finish(
        [
            builder.module_builder.set(block_cell("counter_cell"), builder.number(0)),
            builder.module_builder.set(block_cell("b_cell"), builder.number(7)),
            builder.sequence(
                builder.let(
                    "b",
                    builder.module_builder.as_(
                        block("b_cell"),
                        lower_use("blk_own"),
                    ),
                ),
                builder.let(
                    "r",
                    builder.call(
                        lower_use("r_new"),
                        builder.record(
                            entry("n", builder.number(3)),
                            entry("x", builder.module_builder.as_(builder.number(2.5), lower_use("t_f64"))),
                            entry("b", builder.call(builder.field(builder.use("b"), "move"), builder.tuple())),
                            entry("p", pair(1, 2)),
                            entry(
                                "q",
                                builder.module_builder.as_(
                                    builder.tuple(
                                        builder.module_builder.as_(builder.number(0.5), lower_use("t_f64")),
                                        builder.number(9),
                                    ),
                                    lower_use("q_t"),
                                ),
                            ),
                        ),
                    ),
                ),
                check(builder.equal(field_of("r", "n"), builder.number(3))),
                check(builder.equal(field_of("r", "x"), builder.number(2.5))),
                # the owned field's raw block (a reference to an owned field is not its plain under): the block's cell
                check(
                    builder.equal(
                        tm.pointer_at(
                            builder,
                            convert(
                                builder,
                                lower_use("ptr_cast"),
                                tm.sys_raw(
                                    builder,
                                    field_of("r", "b"),
                                    builder.lower(builder.field(builder.use("destructor"), "raw_key")),
                                ),
                                lower_use("t_pi32"),
                            ),
                            builder.number(0),
                        ),
                        builder.number(7),
                    )
                ),
                builder.module_builder.set(
                    field_of("r", "n"), builder.module_builder.operator_add(field_of("r", "n"), builder.number(4))
                ),
                builder.module_builder.set(
                    field_of("r", "x"), builder.module_builder.operator_mul(field_of("r", "x"), builder.number(2))
                ),
                check(builder.equal(field_of("r", "n"), builder.number(7))),
                check(builder.equal(field_of("r", "x"), builder.number(5))),
                # tuple fields: read by component, assigned whole, without disturbing their neighbours
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("r", "p"), builder.number(0)), builder.number(1)
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("r", "p"), builder.number(1)), builder.number(2)
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("r", "q"), builder.number(0)), builder.number(0.5)
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("r", "q"), builder.number(1)), builder.number(9)
                    )
                ),
                builder.module_builder.set(field_of("r", "p"), pair(5, 6)),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("r", "p"), builder.number(0)), builder.number(5)
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("r", "p"), builder.number(1)), builder.number(6)
                    )
                ),
                check(builder.equal(field_of("r", "n"), builder.number(7))),
                check(builder.equal(field_of("r", "x"), builder.number(5))),
                check(
                    builder.equal(
                        builder.module_builder.field(field_of("r", "q"), builder.number(1)), builder.number(9)
                    )
                ),
                builder.let("z", builder.call(lower_use("empty_new"), builder.record())),
                # fields keyed by other kinds of keys: made, read and assigned by those keys
                builder.let(
                    "kv",
                    builder.call(
                        lower_use("kr_new"),
                        builder.module_builder.record(
                            [(key, builder.number(10 * (i + 1))) for i, key in enumerate(_keys(builder, True))]
                        ),
                    ),
                ),
                *[
                    check(
                        builder.equal(
                            builder.module_builder.field(builder.use("kv"), key), builder.number(10 * (i + 1))
                        )
                    )
                    for i, key in enumerate(_keys(builder, True))
                ],
                builder.module_builder.set(
                    builder.module_builder.field(builder.use("kv"), _keys(builder, True)[0]), builder.number(5)
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(builder.use("kv"), _keys(builder, True)[0]), builder.number(5)
                    )
                ),
                check(
                    builder.equal(
                        builder.module_builder.field(builder.use("kv"), _keys(builder, True)[3]), builder.number(40)
                    )
                ),
                # nothing destroyed while r lives
                check(builder.equal(block_cell("counter_cell"), builder.number(0))),
            ),
            check(builder.equal(block_cell("counter_cell"), builder.number(1))),
            *takes,
        ],
    )
