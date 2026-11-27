"""landing_test.atz: an llvm app checking that a block landing fed by references of two roots (an `if` whose arms are
converted to the first arm's type; a labeled block's two arrivals) borrows both roots for as long as the landing
value lives, and that a landing reached twice from one root keeps its borrow. The exit status is the number of
failed checks; `first_block` and `second_block` are owned blocks (destructor.atz, freed when they drop) marked 1 and 2,
`record` an owned local record {value: 1, mark: 2} (`destructor.local`):
- `pick(selector)`: `landing = if selector == 1 { first_block as ref } else { second_block as ref }`, the mark read
through `landing`: `pick(1)` is 1, `pick(2)`
  is 2;
- `land(selector)`: the same over a labeled block whose two arrivals are the two roots (an early exit with
`first_block`, else `second_block`);
- `twice(selector)`: a labeled block reached twice from one root at two paths (an early exit with `record.value`, else
`record.mark`): the
  landing's borrow of `record` joins the paths (`record` itself), and the value read is 1 or 2;
- `same(selector)`: `if selector == 1 { record.value as ref } else { record.mark as ref }`, read: 1 or 2;
- `declared(selector)` and `declared_mutable(selector)`: a landing whose first arm borrows nothing (`first_block`'s raw
pointer as lifetimes_sys's
  `unchecked` borrow type: a declared borrow, no root, no loans) and whose second arm borrows `second_block`
  (`second_block as ref`, or `second_block as mut` arriving at the shared landing: the join is the lesser kind, so its
  borrow is shared): the landing's join takes the rooted arm's provenance (the borrow type's `merge`), the mark read
  through `landing` in an inner block, then `second_block` moved once `landing` has dropped: 1 or 2;
- `finally(selector)`: a labeled block owning a third block `third_block` (marked 3) whose two return sites
  (`first_block as ref` early, else `second_block as ref`) leave through a `finally` that writes `third_block`'s
  mark: each site is carried as its own type, forks after the finally and `third_block`'s drop, lands at its own
  stub and casts to the join there (the heap check sees `third_block` freed once on either path); the mark read
  through `landing`: 1 or 2;
- `caught(selector)`:
  `landing = try { if selector == 1 { throw 7 }; second_block as ref } catch error { first_block as ref }`, the try's
  value and the catch's
  joined (the function declares the exception): 1 or 2.

ERROR_MODES each build one function `bad(selector)` that must fail to compile, the landing value `landing` bound and
read after the offending statement: `if_move_first` and `if_move_second` move `first_block` or `second_block` (passed by
value to `take`) while `pick`'s `landing` lives; `land_move_second` moves `second_block` while `land`'s `landing` lives
(the second arrival's root, borrowed under the join's reservation); `twice_set` assigns `record.value` while `twice`'s
`landing` lives (the second arrival carried out of the block as its own type, its borrow moved under the join's by the
cast at its stub, so it is still held); `same_set` assigns `record.mark` while `same`'s `landing` lives (the joined
borrow covers both fields); `declaration_move_second` and `declaration_mut_move_second` move `second_block` while
`declared`'s or `declared_mutable`'s `landing` lives (the landing's first arm borrowed nothing, so only the join's
provenance, the second arm's, names `second_block`'s borrow). Two have the offence inside the landing itself:
`finally_inner` returns `third_block as ref` (the block's own `third_block`) through the finally (the carried borrow
would outlive its root, dropped as the site leaves), and `catch_inner` yields the try body's own block's borrow as the
try's value (dropped as the body ends).
"""

from .. import target_builder
from ..source_builder import entry
from ..llvm.app import fails_check, module_function, llvm_setup, main_function
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

ERROR_MODES = [
    "if_move_first",
    "if_move_second",
    "land_move_second",
    "twice_set",
    "same_set",
    "declaration_move_second",
    "declaration_mut_move_second",
    "finally_inner",
    "catch_inner",
]


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "function"),
        builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", result)),
    )


def _function_throws_type(builder, parameters, result, throws):
    return builder.call(
        builder.field(builder.use("llvm"), "function_throws"),
        builder.record(
            entry("parameters", builder.tuple(*parameters)), entry("return_type", result), entry("throws", throws)
        ),
    )


def module(builder, mode=APP):
    error = mode.removeprefix("error_") if mode.startswith("error_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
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
    # `first_block`'s raw pointer re-enters as a borrow of no root (lifetimes_sys's `unchecked`: the sys surface)
    top.append(
        builder.let(
            "block_reference_unchecked",
            target_builder.sys_unchecked(builder, builder.use("lifetimes"), builder.use("block_ref")),
        )
    )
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
            "record_owned_local",
            builder.field(
                builder.call(builder.field(builder.use("destructor"), "local"), builder.use("record_type")), "own"
            ),
        )
    )
    top.append(
        builder.let(
            "i32_reference", builder.call(builder.field(builder.use("lifetimes"), "ref_type"), builder.use("type_i32"))
        )
    )
    top.append(
        builder.let("i32_function_type", _function_type(builder, [builder.use("type_i32")], builder.use("type_i32")))
    )
    top.append(
        builder.let(
            "throws_function_type",
            _function_throws_type(builder, [builder.use("type_i32")], builder.use("type_i32"), builder.use("type_i32")),
        )
    )
    top.append(
        builder.let("take_function_type", _function_type(builder, [builder.use("block_type")], builder.use("type_i32")))
    )
    top.append(
        builder.let(
            "new_block_function_type", _function_type(builder, [builder.use("type_i32")], builder.use("block_type"))
        )
    )
    top.append(builder.let("main_function_type", _function_type(builder, [], builder.use("type_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    def plain(name, parameters, function_type, *statements):
        top.append(
            module_function(
                builder, "llvm", "llvm_module", name, parameters, function_type, builder.sequence(*statements)
            )
        )

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def marker(block):
        return block_marker(builder, lower_use, block)

    def block(name, mark):
        return [builder.let(name, plain_call("new_block", mark))]

    def rec_local(name):
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.module_builder.as_(
                    builder.record(entry("value", i32(1)), entry("mark", i32(2))), lower_use("record_type")
                ),
                lower_use("record_owned_local"),
            ),
        )

    def first():
        return builder.equal(builder.use("selector"), i32(1))

    def block_ref(name):
        return builder.module_builder.as_(builder.use(name), lower_use("block_ref"))

    def raw_ref(name):
        return builder.module_builder.as_(
            target_builder.sys_raw(
                builder, builder.use(name), builder.lower(builder.field(builder.use("destructor"), "raw_key"))
            ),
            lower_use("block_reference_unchecked"),
        )

    def field_ref(name, key):
        return builder.module_builder.as_(builder.field(builder.use(name), key), lower_use("i32_reference"))

    def landed(label, early, late):
        """A labeled block leaving early with `early` when `selector` is 1, else with `late`: two arrivals at one
        landing."""
        return builder.module_builder.labeled(
            label,
            builder.sequence(
                builder.if_only(first(), builder.module_builder.return_to(label, early)),
                builder.module_builder.return_to(label, late),
            ),
        )

    def move(name):
        return plain_call("take", builder.call(builder.field(builder.use(name), "move"), builder.tuple()))

    def fin_landed(late):
        """A labeled block owning the block `third_block` (marked 3), leaving early with `first_block as ref` when
        `selector` is 1, else with `late`, each through a finally writing `third_block`'s mark: two arrivals forked
        after the finally and `third_block`'s drop.
        """
        return builder.module_builder.labeled(
            "__finally",
            builder.sequence(
                *block("third_block", i32(3)),
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        builder.if_only(
                            first(), builder.module_builder.return_to("__finally", block_ref("first_block"))
                        ),
                        builder.module_builder.return_to("__finally", late),
                    ),
                    None,
                    builder.module_builder.set(marker(builder.use("third_block")), i32(4)),
                ),
            ),
        )

    def caught_landing(*tried):
        """A try yielding the last of `tried` (after the statements before it) unless `selector` is 1 (it throws 7,
        caught: `first_block as ref`): the try's and the catch's values joined. The body is a labeled block leaving with
        its value (a sequence yields none)."""
        return builder.module_builder.try_catch_finally(
            builder.module_builder.labeled(
                "__caught",
                builder.sequence(
                    builder.if_only(
                        first(), builder.call(builder.lower(builder.field(builder.use("llvm"), "throw")), i32(7))
                    ),
                    *tried[:-1],
                    builder.module_builder.return_to("__caught", tried[-1]),
                ),
            ),
            ("error", lower_use("type_i32"), block_ref("first_block")),
            None,
        )

    def blocks_a_b():
        return [*block("first_block", i32(1)), *block("second_block", i32(2))]

    # the landings, each binding the landing value `landing` over two blocks or the record
    bodies = {
        "pick": (
            blocks_a_b(),
            builder.if_else(first(), block_ref("first_block"), block_ref("second_block")),
            True,
        ),
        "land": (
            blocks_a_b(),
            landed("__landed", block_ref("first_block"), block_ref("second_block")),
            True,
        ),
        "twice": (
            [rec_local("record")],
            landed("__twice", field_ref("record", "value"), field_ref("record", "mark")),
            False,
        ),
        "same": (
            [rec_local("record")],
            builder.if_else(first(), field_ref("record", "value"), field_ref("record", "mark")),
            False,
        ),
        "declared": (blocks_a_b(), builder.if_else(first(), raw_ref("first_block"), block_ref("second_block")), True),
        "declared_mutable": (
            blocks_a_b(),
            builder.if_else(
                first(),
                raw_ref("first_block"),
                builder.module_builder.as_(builder.use("second_block"), lower_use("block_mut")),
            ),
            True,
        ),
        "finally": (blocks_a_b(), fin_landed(block_ref("second_block")), True),
        "caught": (blocks_a_b(), caught_landing(block_ref("second_block")), True),
    }
    # the landings whose function declares the exception its landing catches
    throwing = {"caught"}
    # the landings whose `landing` drops before `second_block` is moved (an inner block reads the mark through it)
    moved_after = {"declared", "declared_mutable"}

    def read(is_block):
        return marker(builder.use("landing")) if is_block else builder.use("landing")

    def function_type_of(name):
        return "throws_function_type" if name in throwing else "i32_function_type"

    plain(
        "new_block",
        ["mark"],
        "new_block_function_type",
        *marked_block(builder, lower_use, "made_block", builder.use("mark")),
        builder.return_(builder.use("made_block")),
    )
    plain("take", ["owned"], "take_function_type", builder.return_(marker(builder.use("owned"))))
    check = fails_check(builder)
    if error is None:
        for name, (setup, landing, is_block) in bodies.items():
            if name in moved_after:
                plain(
                    name,
                    ["selector"],
                    function_type_of(name),
                    *setup,
                    builder.let(
                        "value",
                        builder.module_builder.labeled(
                            "__read",
                            builder.sequence(
                                builder.let("landing", landing),
                                builder.module_builder.return_to("__read", read(is_block)),
                            ),
                        ),
                    ),
                    builder.let("__moved", move("second_block")),
                    builder.return_(builder.use("value")),
                )
            else:
                plain(
                    name,
                    ["selector"],
                    function_type_of(name),
                    *setup,
                    builder.let("landing", landing),
                    builder.return_(read(is_block)),
                )
        checks = []
        for name in bodies:
            for number in [1, 2]:
                checks.append(check(builder.equal(plain_call(name, i32(number)), builder.number(number))))
    else:
        # the offence after the landing (`None`: inside it), and the landing of the two whose offence is inside
        which, offence = {
            "if_move_first": ("pick", lambda: builder.let("__moved", move("first_block"))),
            "if_move_second": ("pick", lambda: builder.let("__moved", move("second_block"))),
            "land_move_second": ("land", lambda: builder.let("__moved", move("second_block"))),
            "twice_set": (
                "twice",
                lambda: builder.module_builder.set(builder.field(builder.use("record"), "value"), i32(5)),
            ),
            "same_set": (
                "same",
                lambda: builder.module_builder.set(builder.field(builder.use("record"), "mark"), i32(5)),
            ),
            "declaration_move_second": ("declared", lambda: builder.let("__moved", move("second_block"))),
            "declaration_mut_move_second": ("declared_mutable", lambda: builder.let("__moved", move("second_block"))),
            "finally_inner": ("finally", None),
            "catch_inner": ("caught", None),
        }[error]
        setup, landing, is_block = bodies[which]
        if error == "finally_inner":
            landing = fin_landed(block_ref("third_block"))
        if error == "catch_inner":
            landing = caught_landing(*block("third_block", i32(3)), block_ref("third_block"))
        plain(
            "bad",
            ["selector"],
            function_type_of(which),
            *setup,
            builder.let("landing", landing),
            *([] if offence is None else [offence()]),
            builder.return_(read(is_block)),
        )
        checks = [check(builder.equal(plain_call("bad", i32(1)), builder.number(1)))]
    # the calls of the functions declaring an exception are guarded (none throws out); a main calling none has no
    # exception site, so no handler
    called = bodies if error is None else [which]
    body = builder.sequence(
        builder.let("fails", i32(0)),
        (
            builder.module_builder.try_catch_finally(
                builder.sequence(*checks),
                ("error", lower_use("type_i32"), builder.module_builder.set(builder.use("fails"), i32(100))),
                None,
            )
            if any(name in throwing for name in called)
            else builder.sequence(*checks)
        ),
        builder.return_(builder.use("fails")),
    )
    top.append(main_function(builder, "llvm_module", "main_function_type", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
