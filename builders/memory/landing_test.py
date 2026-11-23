"""landing-test.atz: an llvm app checking that a block landing fed by references of two roots (an `if` whose arms are
converted to the first arm's type; a labeled block's two arrivals) borrows both roots for as long as the landing
value lives, and that a landing reached twice from one root keeps its borrow. The exit status is the number of
failed checks; `a` and `b` are owned blocks (destructor.atz, freed when they drop) marked 1 and 2, `r` an owned local
record {n: 1, k: 2} (`destructor.local`):
- `pick(n)`: `m = if n == 1 { a as ref } else { b as ref }`, the mark read through `m`: `pick(1)` is 1, `pick(2)`
  is 2;
- `land(n)`: the same over a labeled block whose two arrivals are the two roots (an early exit with `a`, else `b`);
- `twice(n)`: a labeled block reached twice from one root at two paths (an early exit with `r.n`, else `r.k`): the
  landing's borrow of `r` joins the paths (`r` itself), and the value read is 1 or 2;
- `same(n)`: `if n == 1 { r.n as ref } else { r.k as ref }`, read: 1 or 2;
- `decl(n)` and `decl_mut(n)`: a landing whose first arm borrows nothing (`a`'s raw pointer as lifetimes-sys's
  `unchecked` borrow type: a declared borrow, no root, no loans) and whose second arm borrows `b` (`b as ref`, or
  `b as mut` arriving at the shared landing: the join is the lesser kind, so its borrow is shared): the landing's
  join takes the rooted arm's provenance (the borrow type's `merge`), the mark read through `m` in
  an inner block, then `b` moved once `m` has dropped: 1 or 2;
- `fin(n)`: a labeled block owning a third block `c` (marked 3) whose two return sites (`a as ref` early, else `b as
  ref`) leave through a `finally` that writes `c`'s mark: each site is carried as its own type, forks after the
  finally and `c`'s drop, lands at its own stub and casts to the join there (the heap check sees `c` freed once on
  either path); the mark read through `m`: 1 or 2;
- `caught(n)`: `m = try { if n == 1 { throw 7 }; b as ref } catch err { a as ref }`, the try's value and the catch's
  joined (the function declares the exception): 1 or 2.

ERR_MODES each build one function `bad(n)` that must fail to compile, the landing value `m` bound and read after
the offending statement: `if_move_a` and `if_move_b` move `a` or `b` (passed by value to `take`) while `pick`'s `m`
lives; `land_move_b` moves `b` while `land`'s `m` lives (the second arrival's root, borrowed under the join's
reservation); `twice_set` assigns `r.n` while `twice`'s `m` lives (the second arrival carried out of the block as its
own type, its borrow moved under the join's by the cast at its stub, so it is still held); `same_set` assigns `r.k`
while `same`'s `m` lives (the joined borrow covers both fields); `decl_move_b` and `decl_mut_move_b` move `b` while
`decl`'s or `decl_mut`'s `m` lives (the landing's first arm borrowed nothing, so only the join's provenance, the second
arm's, names `b`'s borrow). Two have the offence inside the landing itself: `fin_inner` returns `c as ref` (the block's
own `c`) through the finally (the carried borrow would outlive its root, dropped as the site leaves), and
`catch_inner` yields the try body's own block's borrow as the try's value (dropped as the body ends).
"""

from .. import target_mb
from ..eco_mb import entry
from ..llvm.app import fails_check, func, llvm_setup, main_func
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

ERR_MODES = [
    "if_move_a",
    "if_move_b",
    "land_move_b",
    "twice_set",
    "same_set",
    "decl_move_b",
    "decl_mut_move_b",
    "fin_inner",
    "catch_inner",
]


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "fn"),
        builder.record(entry("params", builder.tuple(*parameters)), entry("ret", result)),
    )


def _function_throws_type(builder, parameters, result, throws):
    return builder.call(
        builder.field(builder.use("llvm"), "fn_throws"),
        builder.record(entry("params", builder.tuple(*parameters)), entry("ret", result), entry("throws", throws)),
    )


def module(builder, mode=APP):
    error = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "t_pv", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.field(builder.use("llvm"), "void"))
        )
    )
    top.append(builder.let("t_pi32", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(builder.use("llvm"), "ptr_cast")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("t_pv")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(builder.lower(builder.field(builder.use("c"), "free")), builder.use("self"))
                        ),
                    ),
                ),
            ),
        )
    )
    for field in ["type", "own", "ref", "mut"]:
        top.append(builder.let("blk_" + field, builder.field(builder.use("blk"), field)))
    # `a`'s raw pointer re-enters as a borrow of no root (lifetimes-sys's `unchecked`: the sys surface)
    top.append(builder.let("blk_ref_raw", target_mb.sys_unchecked(builder, builder.use("lt"), builder.use("blk_ref"))))
    top.append(
        builder.let(
            "rec_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("n", builder.use("t_i32")), entry("k", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "rec_l_own",
            builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use("rec_t")), "own"),
        )
    )
    top.append(builder.let("i32_ref", builder.call(builder.field(builder.use("lt"), "ref_type"), builder.use("t_i32"))))
    top.append(builder.let("i32_fn_t", _function_type(builder, [builder.use("t_i32")], builder.use("t_i32"))))
    top.append(
        builder.let(
            "throws_fn_t",
            _function_throws_type(builder, [builder.use("t_i32")], builder.use("t_i32"), builder.use("t_i32")),
        )
    )
    top.append(builder.let("take_fn_t", _function_type(builder, [builder.use("blk_type")], builder.use("t_i32"))))
    top.append(builder.let("main_fn_t", _function_type(builder, [], builder.use("t_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    def plain(name, parameters, function_type, *statements):
        top.append(func(builder, "llvm", "ll", name, parameters, function_type, builder.sequence(*statements)))

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def marker(block):
        return block_marker(builder, lower_use, block)

    def block(name, mark):
        return marked_block(builder, lower_use, name, mark)

    def rec_local(name):
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.module_builder.as_(builder.record(entry("n", i32(1)), entry("k", i32(2))), lower_use("rec_t")),
                lower_use("rec_l_own"),
            ),
        )

    def first():
        return builder.equal(builder.use("n"), i32(1))

    def block_ref(name):
        return builder.module_builder.as_(builder.use(name), lower_use("blk_ref"))

    def raw_ref(name):
        return builder.module_builder.as_(
            target_mb.sys_raw(
                builder, builder.use(name), builder.lower(builder.field(builder.use("destructor"), "raw_key"))
            ),
            lower_use("blk_ref_raw"),
        )

    def field_ref(name, key):
        return builder.module_builder.as_(builder.field(builder.use(name), key), lower_use("i32_ref"))

    def landed(label, early, late):
        """A labeled block leaving early with `early` when `n` is 1, else with `late`: two arrivals at one landing."""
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
        """A labeled block owning the block `c` (marked 3), leaving early with `a as ref` when `n` is 1, else with
        `late`, each through a finally writing `c`'s mark: two arrivals forked after the finally and `c`'s drop."""
        return builder.module_builder.labeled(
            "__f",
            builder.sequence(
                *block("c", i32(3)),
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        builder.if_only(first(), builder.module_builder.return_to("__f", block_ref("a"))),
                        builder.module_builder.return_to("__f", late),
                    ),
                    None,
                    builder.module_builder.set(marker(builder.use("c")), i32(4)),
                ),
            ),
        )

    def caught_landing(*tried):
        """A try yielding the last of `tried` (after the statements before it) unless `n` is 1 (it throws 7, caught:
        `a as ref`): the try's and the catch's values joined. The body is a labeled block leaving with its value (a
        sequence yields none)."""
        return builder.module_builder.try_catch_finally(
            builder.module_builder.labeled(
                "__c",
                builder.sequence(
                    builder.if_only(
                        first(), builder.call(builder.lower(builder.field(builder.use("llvm"), "throw")), i32(7))
                    ),
                    *tried[:-1],
                    builder.module_builder.return_to("__c", tried[-1]),
                ),
            ),
            ("err", lower_use("t_i32"), block_ref("a")),
            None,
        )

    blocks_a_b = [*block("a", i32(1)), *block("b", i32(2))]
    # the landings, each binding the landing value `m` over two blocks or the record
    bodies = {
        "pick": (
            [*block("a", i32(1)), *block("b", i32(2))],
            builder.if_else(first(), block_ref("a"), block_ref("b")),
            True,
        ),
        "land": ([*block("a", i32(1)), *block("b", i32(2))], landed("__l", block_ref("a"), block_ref("b")), True),
        "twice": ([rec_local("r")], landed("__t", field_ref("r", "n"), field_ref("r", "k")), False),
        "same": ([rec_local("r")], builder.if_else(first(), field_ref("r", "n"), field_ref("r", "k")), False),
        "decl": (blocks_a_b, builder.if_else(first(), raw_ref("a"), block_ref("b")), True),
        "decl_mut": (
            blocks_a_b,
            builder.if_else(first(), raw_ref("a"), builder.module_builder.as_(builder.use("b"), lower_use("blk_mut"))),
            True,
        ),
        "fin": (blocks_a_b, fin_landed(block_ref("b")), True),
        "caught": (blocks_a_b, caught_landing(block_ref("b")), True),
    }
    # the landings whose function declares the exception its landing catches
    throwing = {"caught"}
    # the landings whose `m` drops before `b` is moved (an inner block reads the mark through it)
    moved_after = {"decl", "decl_mut"}

    def read(is_block):
        return marker(builder.use("m")) if is_block else builder.use("m")

    def function_type_of(name):
        return "throws_fn_t" if name in throwing else "i32_fn_t"

    plain("take", ["b"], "take_fn_t", builder.return_(marker(builder.use("b"))))
    check = fails_check(builder)
    if error is None:
        for name, (setup, landing, is_block) in bodies.items():
            if name in moved_after:
                plain(
                    name,
                    ["n"],
                    function_type_of(name),
                    *setup,
                    builder.let(
                        "v",
                        builder.module_builder.labeled(
                            "__r",
                            builder.sequence(
                                builder.let("m", landing), builder.module_builder.return_to("__r", read(is_block))
                            ),
                        ),
                    ),
                    builder.let("__q", move("b")),
                    builder.return_(builder.use("v")),
                )
            else:
                plain(
                    name,
                    ["n"],
                    function_type_of(name),
                    *setup,
                    builder.let("m", landing),
                    builder.return_(read(is_block)),
                )
        checks = []
        for name in bodies:
            for number in [1, 2]:
                checks.append(check(builder.equal(plain_call(name, i32(number)), builder.number(number))))
    else:
        # the offence after the landing (`None`: inside it), and the landing of the two whose offence is inside
        which, offence = {
            "if_move_a": ("pick", lambda: builder.let("__q", move("a"))),
            "if_move_b": ("pick", lambda: builder.let("__q", move("b"))),
            "land_move_b": ("land", lambda: builder.let("__q", move("b"))),
            "twice_set": ("twice", lambda: builder.module_builder.set(builder.field(builder.use("r"), "n"), i32(5))),
            "same_set": ("same", lambda: builder.module_builder.set(builder.field(builder.use("r"), "k"), i32(5))),
            "decl_move_b": ("decl", lambda: builder.let("__q", move("b"))),
            "decl_mut_move_b": ("decl_mut", lambda: builder.let("__q", move("b"))),
            "fin_inner": ("fin", None),
            "catch_inner": ("caught", None),
        }[error]
        setup, landing, is_block = bodies[which]
        if error == "fin_inner":
            landing = fin_landed(block_ref("c"))
        if error == "catch_inner":
            landing = caught_landing(*block("c", i32(3)), block_ref("c"))
        plain(
            "bad",
            ["n"],
            function_type_of(which),
            *setup,
            builder.let("m", landing),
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
                ("err", lower_use("t_i32"), builder.module_builder.set(builder.use("fails"), i32(100))),
                None,
            )
            if any(name in throwing for name in called)
            else builder.sequence(*checks)
        ),
        builder.return_(builder.use("fails")),
    )
    top.append(main_func(builder, "ll", "main_fn_t", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
