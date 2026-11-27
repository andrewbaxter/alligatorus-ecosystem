"""reborrow_test.atz: an llvm app checking that a borrow passed to a coroutine awaited in place (its `call`, llvm
coroutine.py) is lent for the await: the caller uses its borrow again after it. The exit status is the number of failed
checks:
- `bump(borrow)` (a mutable borrow of an i32) suspends once, then adds 1 through the borrow; `twice(borrow)` awaits
`bump(borrow)`
  twice on its own borrow parameter (nested reborrows), then adds 10 through it; `pair(first, second)` (two mutable
  borrows) adds 1 to each; `outer(value)` awaits `bump(first_local)`, `twice(first_local)` and
  `pair(first_local, second_local)` on owned locals (`destructor.local`: borrows come only from owned values)
  `first_local = second_local = value`, then adds 100 to `first_local`: `outer(1)` is first_local + second_local = 115 +
  2;
- the same over an owned block (destructor.atz, freed when it drops): `mark_block(block_borrow)` (a mutable borrow of
the block)
  suspends, then adds 1 to the block's first i32; `mark_block_twice(block_borrow)` awaits `mark_block(block_borrow)`
  twice, then adds 10; `block_outer(value)` awaits `mark_block(owned_block)` and `mark_block_twice(owned_block)` on a
  block it owns, marked `value`, and reads the mark: `block_outer(1)` is 14;
- disjoint parts of one borrow passed to two mutable parameters of one call (every argument borrow of a call is held
  for it, so only overlapping ones conflict): `coroutine_fields(borrow)` (a mutable borrow of a record {value, mark})
  awaits `pair(borrow.value, borrow.mark)` and yields value + mark, awaited by `outer` on a local {value: 1, mark: 2}
  (`outer(1)` is 117 + 5); `field_sum(borrow)`, a plain function, calls the plain
  `plain_pair(borrow.value, borrow.mark)` (the same as `pair`) and yields value + mark: 5 on {value: 1, mark: 2};
- a mutable borrow parameter passed whole to a call in a loop and assigned through after it (the call's hold ends with
  the call): `field_step(borrow)` runs three rounds of `plain_add(borrow, amount)` (adds `amount` to `borrow.value`)
  with `amount` copied out of `borrow.mark` before the call, then `borrow.mark += 1`, and yields `borrow.value`: 10 on
  {value: 1, mark: 2};
- an owned block cast to a shared borrow twice, the two arguments of one call (shared reservations allow each
  other): `block_both(value)` calls `block_share(owned_block as ref, owned_block as ref)` (the sum of both marks) on a
  block marked `value`: 2 on 1; the same from a borrow binding (a cast of a borrow to a borrow reserves at its kind
  too): `borrow_block_both(value)` passes the block to `borrow_block_share(borrow)` (a mutable borrow parameter), which
  yields `block_share(borrow as ref, borrow as ref)`: 2 on 1; and with the first argument a labeled block's result
  (`landed_both(value)`: `block_share(land(owned_block as ref), owned_block as ref)`, the landing value holding the
  block's shared borrow until the call has it): 2 on 1.

ERROR_MODES each build one coroutine that must fail to compile: `new` keeps a local's borrow in a frame made by `new`
(the frame can be spawned or stored: nothing bounds how long it holds the borrow), `init` the same in a frame
allocation `init` fills, `owned_new` an owned block's borrow in a frame by value, and `twice_held` passes the same
owned block to both mutable borrows of `block_pair` in one awaited call (the first is held by the call while the second
is taken). Plain functions, called from `main`: `twice_held_plain` the same in a plain call (`block_pair_plain`),
`ref_mut` the block as both a mutable and a shared borrow of one call (`block_mixed`), `cast_move` the block cast to a
mutable borrow and moved, the two arguments of one call (`block_move`: the borrow would outlive the move),
`cast_mut_use` the block cast to a mutable borrow and read (its mark, a shared use), the two arguments of one call
(`block_mutable_use`: the cast's reservation is mutable, so it excludes the read), `cast_mut_ref` the block cast to a
mutable and to a shared borrow, the two arguments of `block_mixed`, `borrow_cast_mut_use` and `borrow_cast_mut_ref` the
same two calls from a borrow binding (`borrow_bad(borrow)`, a mutable borrow parameter passed the block:
`block_mutable_use(borrow as mut, marker(borrow))`, `block_mixed(borrow as mut, borrow as ref)`: the reborrow's
reservation is mutable), `land_mut_use` the block's mutable borrow as a labeled block's result, read before the call has
it (`block_mutable_use(land(owned_block as mut), marker(owned_block))`: the landing value holds the carried borrow until
it is consumed), `field_twice` one field of a record borrow as both mutable borrows of `plain_pair`.
"""

from ..source_builder import entry
from ..llvm.app import fails_check, frame_dependency, module_function, llvm_setup, main_function
from .. import target_builder
from .counted import owned_block
from ..root_mode import APP, root_mode_finish

PLAIN_ERRORS = [
    "twice_held_plain",
    "ref_mut",
    "field_twice",
    "cast_move",
    "cast_mut_use",
    "cast_mut_ref",
    "borrow_cast_mut_use",
    "borrow_cast_mut_ref",
    "land_mut_use",
]
ERROR_MODES = ["new", "init", "owned_new", "twice_held", *PLAIN_ERRORS]
# PLAIN_ERRORS: the modes whose failing call is in a plain function (`bad`, called from `main`).


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "function"),
        builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", result)),
    )


def module(builder, mode=APP):
    error = mode.removeprefix("error_") if mode.startswith("error_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "i32_mutable", builder.call(builder.field(builder.use("lifetimes"), "mut_type"), builder.use("type_i32"))
        )
    )
    top.append(
        builder.let(
            "type_pointer_void",
            builder.call(builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("llvm"), "void")),
        )
    )
    top.append(
        builder.let(
            "type_pointer_i32", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_i32"))
        )
    )
    top.append(builder.let("pointer_cast", builder.field(builder.use("llvm"), "pointer_cast")))
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("type_pointer_void")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(builder.lower(builder.field(builder.use("libc"), "free")), builder.use("self"))
                        ),
                    ),
                ),
            ),
        )
    )
    for field in ["type", "own", "ref", "mut"]:
        top.append(builder.let("block_" + field, builder.field(builder.use("block"), field)))
    top.append(
        builder.let(
            "record_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("value", builder.use("type_i32")), entry("mark", builder.use("type_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "record_mutable",
            builder.call(builder.field(builder.use("lifetimes"), "mut_type"), builder.use("record_type")),
        )
    )
    # the owned locals lent by reference (a plain value never converts to a borrow)
    for name, of in [("i32_owned_local", "type_i32"), ("record_owned_local", "record_type")]:
        top.append(
            builder.let(
                name,
                builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of)), "own"),
            )
        )
    top.append(
        builder.let(
            "record_function_type", _function_type(builder, [builder.use("record_mutable")], builder.use("type_i32"))
        )
    )
    top.append(
        builder.let(
            "block_mixed_function_type",
            _function_type(builder, [builder.use("block_mut"), builder.use("block_ref")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let(
            "block_move_function_type",
            _function_type(builder, [builder.use("block_mut"), builder.use("block_type")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let(
            "block_mutable_use_function_type",
            _function_type(builder, [builder.use("block_mut"), builder.use("type_i32")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let(
            "block_share_function_type",
            _function_type(builder, [builder.use("block_ref"), builder.use("block_ref")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let(
            "mutable_function_type", _function_type(builder, [builder.use("i32_mutable")], builder.use("type_i32"))
        )
    )
    top.append(
        builder.let(
            "pair_function_type",
            _function_type(builder, [builder.use("i32_mutable"), builder.use("i32_mutable")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let("block_function_type", _function_type(builder, [builder.use("block_mut")], builder.use("type_i32")))
    )
    top.append(
        builder.let(
            "block_pair_function_type",
            _function_type(builder, [builder.use("block_mut"), builder.use("block_mut")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let("i32_function_type", _function_type(builder, [builder.use("type_i32")], builder.use("type_i32")))
    )
    top.append(
        builder.let(
            "plain_add_function_type",
            _function_type(
                builder,
                [builder.use("record_mutable"), builder.use("type_i32")],
                builder.field(builder.use("llvm"), "void"),
            ),
        )
    )
    top.append(builder.let("raw_key", builder.field(builder.use("destructor"), "raw_key")))
    top.append(
        builder.let(
            "mark_pointer_function_type",
            _function_type(builder, [builder.use("type_pointer_void")], builder.use("type_pointer_i32")),
        )
    )
    top.append(
        builder.let(
            "new_block_function_type", _function_type(builder, [builder.use("type_i32")], builder.use("block_type"))
        )
    )
    top.append(builder.let("main_function_type", _function_type(builder, [], builder.use("type_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    def add(place, amount):
        """`place` (a function making the place expression) increased by `amount`."""
        return builder.module_builder.set(place(), builder.module_builder.operator_add(place(), builder.number(amount)))

    def coroutine(name, parameters, function_type, *statements):
        top.append(
            module_function(
                builder,
                "llvm",
                "llvm_module",
                name,
                parameters,
                function_type,
                builder.sequence(*statements),
                kind="coroutine_function",
            )
        )

    def plain(name, parameters, function_type, *statements):
        top.append(
            module_function(
                builder, "llvm", "llvm_module", name, parameters, function_type, builder.sequence(*statements)
            )
        )

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def call(name, *arguments):
        return builder.call(
            lower_field(name, "call"), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def suspend():
        return builder.call(lower_field("llvm", "suspend"), builder.tuple())

    def local(name):
        """An owned local i32 `name` (`destructor.local`) holding `value`."""
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.module_builder.operator_add(builder.use("value"), builder.number(0)),
                lower_use("i32_owned_local"),
            ),
        )

    def record_local(first, second):
        """An owned local record {value, mark}."""
        return builder.module_builder.as_(
            builder.module_builder.as_(
                builder.record(entry("value", first), entry("mark", second)), lower_use("record_type")
            ),
            lower_use("record_owned_local"),
        )

    def marker(block):
        """The first i32 of the owned block `block` (an owner or a borrow of it), through its raw pointer: a place."""
        return target_builder.pointer_at(
            builder,
            plain_call("mark_pointer", target_builder.sys_raw(builder, block, lower_use("raw_key"))),
            builder.number(0),
        )

    def land(value):
        """A labeled block whose result is `value` (the value lands at the block's landing)."""
        return builder.module_builder.labeled("__land", builder.module_builder.return_to("__land", value))

    def block():
        """Statements: a block `owned_block` owned by the coroutine, marked `value`."""
        return [builder.let("owned_block", plain_call("new_block", builder.use("value")))]

    plain(
        "mark_pointer",
        ["raw"],
        "mark_pointer_function_type",
        builder.return_(
            target_builder.convert(
                builder, lower_use("pointer_cast"), builder.use("raw"), lower_use("type_pointer_i32")
            )
        ),
    )
    plain(
        "new_block",
        ["mark"],
        "new_block_function_type",
        builder.let("made_block", owned_block(builder, lower_use)),
        builder.module_builder.set(marker(builder.use("made_block")), builder.use("mark")),
        builder.return_(builder.use("made_block")),
    )

    coroutine(
        "bump",
        ["borrow"],
        "mutable_function_type",
        suspend(),
        add(lambda: builder.use("borrow"), 1),
        builder.return_(builder.module_builder.operator_add(builder.use("borrow"), builder.number(0))),
    )
    coroutine(
        "twice",
        ["borrow"],
        "mutable_function_type",
        builder.let("first_result", call("bump", builder.use("borrow"))),
        builder.let("second_result", call("bump", builder.use("borrow"))),
        add(lambda: builder.use("borrow"), 10),
        builder.return_(builder.module_builder.operator_add(builder.use("borrow"), builder.number(0))),
    )
    coroutine(
        "pair",
        ["first", "second"],
        "pair_function_type",
        suspend(),
        add(lambda: builder.use("first"), 1),
        add(lambda: builder.use("second"), 1),
        builder.return_(builder.module_builder.operator_add(builder.use("first"), builder.use("second"))),
    )
    plain(
        "plain_pair",
        ["first", "second"],
        "pair_function_type",
        add(lambda: builder.use("first"), 1),
        add(lambda: builder.use("second"), 1),
        builder.return_(builder.module_builder.operator_add(builder.use("first"), builder.use("second"))),
    )

    def field_sum():
        return builder.return_(
            builder.module_builder.operator_add(
                builder.field(builder.use("borrow"), "value"), builder.field(builder.use("borrow"), "mark")
            )
        )

    coroutine(
        "mark_block",
        ["block_borrow"],
        "block_function_type",
        suspend(),
        add(lambda: marker(builder.use("block_borrow")), 1),
        builder.return_(marker(builder.use("block_borrow"))),
    )
    coroutine(
        "mark_block_twice",
        ["block_borrow"],
        "block_function_type",
        builder.let("first_result", call("mark_block", builder.use("block_borrow"))),
        builder.let("second_result", call("mark_block", builder.use("block_borrow"))),
        add(lambda: marker(builder.use("block_borrow")), 10),
        builder.return_(marker(builder.use("block_borrow"))),
    )
    if error == "twice_held":
        coroutine(
            "block_pair",
            ["first", "second"],
            "block_pair_function_type",
            suspend(),
            builder.return_(marker(builder.use("first"))),
        )
    if error is None:
        coroutine(
            "coroutine_fields",
            ["borrow"],
            "record_function_type",
            builder.let(
                "pair_result",
                call(
                    "pair", builder.field(builder.use("borrow"), "value"), builder.field(builder.use("borrow"), "mark")
                ),
            ),
            field_sum(),
        )
        plain(
            "field_sum",
            ["borrow"],
            "record_function_type",
            builder.let(
                "pair_result",
                plain_call(
                    "plain_pair",
                    builder.field(builder.use("borrow"), "value"),
                    builder.field(builder.use("borrow"), "mark"),
                ),
            ),
            field_sum(),
        )
        plain(
            "plain_add",
            ["borrow", "amount"],
            "plain_add_function_type",
            builder.module_builder.set(
                builder.field(builder.use("borrow"), "value"),
                builder.module_builder.operator_add(
                    builder.field(builder.use("borrow"), "value"), builder.use("amount")
                ),
            ),
        )
        plain(
            "field_step",
            ["borrow"],
            "record_function_type",
            builder.let("left", i32(3)),
            builder.module_builder.labeled(
                "work",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_gt(builder.use("left"), builder.number(0))),
                            builder.module_builder.return_label("work"),
                        ),
                        builder.let("amount", builder.field(builder.use("borrow"), "mark")),
                        plain_call("plain_add", builder.use("borrow"), builder.use("amount")),
                        add(lambda: builder.field(builder.use("borrow"), "mark"), 1),
                        builder.module_builder.set(
                            builder.use("left"),
                            builder.module_builder.operator_sub(builder.use("left"), builder.number(1)),
                        ),
                    )
                ),
            ),
            builder.return_(
                builder.module_builder.operator_add(builder.field(builder.use("borrow"), "value"), builder.number(0))
            ),
        )
        coroutine(
            "outer",
            ["value"],
            "i32_function_type",
            local("first_local"),
            builder.let("bump_result", call("bump", builder.use("first_local"))),
            builder.let("twice_result", call("twice", builder.use("first_local"))),
            local("second_local"),
            builder.let("pair_result", call("pair", builder.use("first_local"), builder.use("second_local"))),
            add(lambda: builder.use("first_local"), 100),
            builder.let("record", record_local(i32(1), i32(2))),
            builder.let("field_total", call("coroutine_fields", builder.use("record"))),
            builder.return_(
                builder.module_builder.operator_add(
                    builder.module_builder.operator_add(builder.use("first_local"), builder.use("second_local")),
                    builder.use("field_total"),
                )
            ),
        )
        coroutine(
            "block_outer",
            ["value"],
            "i32_function_type",
            *block(),
            builder.let("first_result", call("mark_block", builder.use("owned_block"))),
            builder.let("second_result", call("mark_block_twice", builder.use("owned_block"))),
            builder.return_(marker(builder.use("owned_block"))),
        )
        plain(
            "block_share",
            ["first", "second"],
            "block_share_function_type",
            builder.return_(
                builder.module_builder.operator_add(marker(builder.use("first")), marker(builder.use("second")))
            ),
        )
        plain(
            "block_both",
            ["value"],
            "i32_function_type",
            *block(),
            builder.return_(
                plain_call(
                    "block_share",
                    builder.module_builder.as_(builder.use("owned_block"), lower_use("block_ref")),
                    builder.module_builder.as_(builder.use("owned_block"), lower_use("block_ref")),
                )
            ),
        )
        plain(
            "borrow_block_share",
            ["borrow"],
            "block_function_type",
            builder.return_(
                plain_call(
                    "block_share",
                    builder.module_builder.as_(builder.use("borrow"), lower_use("block_ref")),
                    builder.module_builder.as_(builder.use("borrow"), lower_use("block_ref")),
                )
            ),
        )
        plain(
            "borrow_block_both",
            ["value"],
            "i32_function_type",
            *block(),
            builder.return_(plain_call("borrow_block_share", builder.use("owned_block"))),
        )
        plain(
            "landed_both",
            ["value"],
            "i32_function_type",
            *block(),
            builder.return_(
                plain_call(
                    "block_share",
                    land(builder.module_builder.as_(builder.use("owned_block"), lower_use("block_ref"))),
                    builder.module_builder.as_(builder.use("owned_block"), lower_use("block_ref")),
                )
            ),
        )
        top.append(frame_dependency(builder, "outer"))
        top.append(frame_dependency(builder, "block_outer"))
        check = fails_check(builder)

        def run(coroutine, frame, argument, want):
            label = "drive_" + coroutine
            return [
                builder.let(frame, builder.call(lower_use(coroutine + "_frame"), builder.tuple())),
                builder.call(lower_field(coroutine, "init"), builder.tuple(builder.use(frame), i32(argument))),
                builder.module_builder.labeled(
                    label,
                    builder.module_builder.loop(
                        builder.if_only(
                            builder.call(lower_field(coroutine, "resume"), builder.use(frame)),
                            builder.module_builder.return_label(label),
                        )
                    ),
                ),
                check(
                    builder.equal(
                        builder.call(lower_field(coroutine, "result"), builder.use(frame)), builder.number(want)
                    )
                ),
            ]

        checks = [
            builder.let("fails", i32(0)),
            *run("outer", "outer_instance", 1, 122),
            *run("block_outer", "block_outer_instance", 1, 14),
            builder.let("record", record_local(i32(1), i32(2))),
            check(builder.equal(plain_call("field_sum", builder.use("record")), builder.number(5))),
            builder.let("second_record", record_local(i32(1), i32(2))),
            check(builder.equal(plain_call("field_step", builder.use("second_record")), builder.number(10))),
            check(builder.equal(plain_call("block_both", i32(1)), builder.number(2))),
            check(builder.equal(plain_call("borrow_block_both", i32(1)), builder.number(2))),
            check(builder.equal(plain_call("landed_both", i32(1)), builder.number(2))),
            builder.return_(builder.use("fails")),
        ]
    elif error in PLAIN_ERRORS:
        plain(
            "block_pair_plain",
            ["first", "second"],
            "block_pair_function_type",
            builder.return_(marker(builder.use("first"))),
        )
        plain(
            "block_mixed",
            ["first", "second"],
            "block_mixed_function_type",
            builder.return_(marker(builder.use("first"))),
        )
        plain(
            "block_move", ["first", "second"], "block_move_function_type", builder.return_(marker(builder.use("first")))
        )
        plain(
            "block_mutable_use",
            ["first", "second"],
            "block_mutable_use_function_type",
            builder.return_(marker(builder.use("first"))),
        )
        bodies = {
            "twice_held_plain": [
                *block(),
                builder.let(
                    "result", plain_call("block_pair_plain", builder.use("owned_block"), builder.use("owned_block"))
                ),
            ],
            "ref_mut": [
                *block(),
                builder.let(
                    "result", plain_call("block_mixed", builder.use("owned_block"), builder.use("owned_block"))
                ),
            ],
            "cast_move": [
                *block(),
                builder.let(
                    "result",
                    plain_call(
                        "block_move",
                        builder.module_builder.as_(builder.use("owned_block"), lower_use("block_mut")),
                        builder.call(builder.field(builder.use("owned_block"), "move"), builder.tuple()),
                    ),
                ),
            ],
            "cast_mut_use": [
                *block(),
                builder.let(
                    "result",
                    plain_call(
                        "block_mutable_use",
                        builder.module_builder.as_(builder.use("owned_block"), lower_use("block_mut")),
                        marker(builder.use("owned_block")),
                    ),
                ),
            ],
            "cast_mut_ref": [
                *block(),
                builder.let(
                    "result",
                    plain_call(
                        "block_mixed",
                        builder.module_builder.as_(builder.use("owned_block"), lower_use("block_mut")),
                        builder.module_builder.as_(builder.use("owned_block"), lower_use("block_ref")),
                    ),
                ),
            ],
            "borrow_cast_mut_use": [
                *block(),
                builder.let("result", plain_call("borrow_bad", builder.use("owned_block"))),
            ],
            "borrow_cast_mut_ref": [
                *block(),
                builder.let("result", plain_call("borrow_bad", builder.use("owned_block"))),
            ],
            "land_mut_use": [
                *block(),
                builder.let(
                    "result",
                    plain_call(
                        "block_mutable_use",
                        land(builder.module_builder.as_(builder.use("owned_block"), lower_use("block_mut"))),
                        marker(builder.use("owned_block")),
                    ),
                ),
            ],
            "field_twice": [
                builder.let("record", record_local(builder.use("value"), builder.use("value"))),
                builder.let("result", plain_call("field_same", builder.use("record"))),
            ],
        }
        if error == "field_twice":
            plain(
                "field_same",
                ["borrow"],
                "record_function_type",
                builder.return_(
                    plain_call(
                        "plain_pair",
                        builder.field(builder.use("borrow"), "value"),
                        builder.field(builder.use("borrow"), "value"),
                    )
                ),
            )
        if error == "borrow_cast_mut_use":
            plain(
                "borrow_bad",
                ["borrow"],
                "block_function_type",
                builder.return_(
                    plain_call(
                        "block_mutable_use",
                        builder.module_builder.as_(builder.use("borrow"), lower_use("block_mut")),
                        marker(builder.use("borrow")),
                    )
                ),
            )
        if error == "borrow_cast_mut_ref":
            plain(
                "borrow_bad",
                ["borrow"],
                "block_function_type",
                builder.return_(
                    plain_call(
                        "block_mixed",
                        builder.module_builder.as_(builder.use("borrow"), lower_use("block_mut")),
                        builder.module_builder.as_(builder.use("borrow"), lower_use("block_ref")),
                    )
                ),
            )
        plain("bad", ["value"], "i32_function_type", *bodies[error], builder.return_(builder.use("value")))
        checks = [builder.return_(plain_call("bad", i32(1)))]
    else:
        top.append(frame_dependency(builder, "bump"))
        bodies = {
            "new": [
                local("local"),
                builder.let("frame", builder.call(lower_field("bump", "new"), builder.use("local"))),
            ],
            "init": [
                local("local"),
                builder.call(
                    lower_field("bump", "init"),
                    builder.tuple(builder.call(lower_use("bump_frame"), builder.tuple()), builder.use("local")),
                ),
            ],
            "owned_new": [
                *block(),
                builder.let("frame", builder.call(lower_field("mark_block", "new"), builder.use("owned_block"))),
            ],
            "twice_held": [
                *block(),
                builder.let("result", call("block_pair", builder.use("owned_block"), builder.use("owned_block"))),
            ],
        }
        coroutine("bad", ["value"], "i32_function_type", *bodies[error], builder.return_(builder.use("value")))
        top.append(frame_dependency(builder, "bad"))
        checks = [
            builder.let("frame", builder.call(lower_use("bad_frame"), builder.tuple())),
            builder.call(lower_field("bad", "init"), builder.tuple(builder.use("frame"), i32(1))),
            builder.return_(i32(0)),
        ]
    top.append(main_function(builder, "llvm_module", "main_function_type", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
