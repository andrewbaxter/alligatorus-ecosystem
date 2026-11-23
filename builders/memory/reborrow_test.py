"""reborrow-test.atz: an llvm app checking that a borrow passed to a coroutine awaited in place (its `call`, llvm
coro.py) is lent for the await: the caller uses its borrow again after it. The exit status is the number of failed
checks:
- `bump(m)` (a mutable borrow of an i32) suspends once, then adds 1 through the borrow; `twice(m)` awaits `bump(m)`
  twice on its own borrow parameter (nested reborrows), then adds 10 through it; `pair(a, b)` (two mutable borrows)
  adds 1 to each; `outer(n)` awaits `bump(q)`, `twice(q)` and `pair(q, r)` on owned locals (`destructor.local`:
  borrows come only from owned values) `q = r = n`, then adds 100 to
  `q`: `outer(1)` is q + r = 115 + 2;
- the same over an owned block (destructor.atz, freed when it drops): `mark(b)` (a mutable borrow of the block)
  suspends, then adds 1 to the block's first i32; `mark2(b)` awaits `mark(b)` twice, then adds 10; `bouter(n)` awaits
  `mark(bb)` and `mark2(bb)` on a block it owns, marked `n`, and reads the mark: `bouter(1)` is 14;
- disjoint parts of one borrow passed to two mutable parameters of one call (every argument borrow of a call is held
  for it, so only overlapping ones conflict): `cfields(m)` (a mutable borrow of a record {n, k}) awaits
  `pair(m.n, m.k)` and yields n + k, awaited by `outer` on a local {n: 1, k: 2} (`outer(1)` is 117 + 5); `fsum(m)`, a
  plain function, calls the plain `ppair(m.n, m.k)` (the same as `pair`) and yields n + k: 5 on {n: 1, k: 2};
- a mutable borrow parameter passed whole to a call in a loop and assigned through after it (the call's hold ends with
  the call): `fstep(m)` runs three rounds of `padd(m, d)` (adds `d` to `m.n`) with `d` copied out of `m.k` before
  the call, then `m.k += 1`, and yields `m.n`: 10 on {n: 1, k: 2};
- an owned block cast to a shared borrow twice, the two arguments of one call (shared reservations allow each
  other): `bboth(n)` calls `bshare(bb as ref, bb as ref)` (the sum of both marks) on a block marked `n`: 2 on 1;
  the same from a borrow binding (a cast of a borrow to a borrow reserves at its kind too): `bbboth(n)` passes the
  block to `bbshare(m)` (a mutable borrow parameter), which yields `bshare(m as ref, m as ref)`: 2 on 1; and with
  the first argument a labeled block's result (`lboth(n)`: `bshare(land(bb as ref), bb as ref)`, the landing value
  holding the block's shared borrow until the call has it): 2 on 1.

ERR_MODES each build one coroutine that must fail to compile: `new` keeps a local's borrow in a frame made by `new`
(the frame can be spawned or stored: nothing bounds how long it holds the borrow), `init` the same in a frame
allocation `init` fills, `owned_new` an owned block's borrow in a frame by value, and `twice_held` passes the same
owned block to both mutable borrows of `bpair` in one awaited call (the first is held by the call while the second
is taken). Plain functions, called from `main`: `twice_held_plain` the same in a plain call (`bpairp`), `ref_mut` the
block as both a mutable and a shared borrow of one call (`bmixed`), `cast_move` the block cast to a mutable borrow and
moved, the two arguments of one call (`bmove`: the borrow would outlive the move), `cast_mut_use` the block cast to a
mutable borrow and read (its mark, a shared use), the two arguments of one call (`bmuse`: the cast's reservation is
mutable, so it excludes the read), `cast_mut_ref` the block cast to a mutable and to a shared borrow, the two
arguments of `bmixed`, `bcast_mut_use` and `bcast_mut_ref` the same two calls from a borrow binding (`bbad(m)`, a
mutable borrow parameter passed the block: `bmuse(m as mut, marker(m))`, `bmixed(m as mut, m as ref)`: the reborrow's
reservation is mutable), `land_mut_use` the block's mutable borrow as a labeled block's result, read before the call
has it (`bmuse(land(bb as mut), marker(bb))`: the landing value holds the carried borrow until it is consumed),
`field_twice` one field of a record borrow as both mutable borrows of `ppair`.
"""

from ..eco_mb import entry
from ..llvm.app import fails_check, frame_dep, func, llvm_setup, main_func
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

PLAIN_ERRORS = [
    "twice_held_plain",
    "ref_mut",
    "field_twice",
    "cast_move",
    "cast_mut_use",
    "cast_mut_ref",
    "bcast_mut_use",
    "bcast_mut_ref",
    "land_mut_use",
]
ERR_MODES = ["new", "init", "owned_new", "twice_held", *PLAIN_ERRORS]
# PLAIN_ERRORS: the modes whose failing call is in a plain function (`bad`, called from `main`).


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "fn"),
        builder.record(entry("params", builder.tuple(*parameters)), entry("ret", result)),
    )


def module(builder, mode=APP):
    error = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(builder.let("i32_mut", builder.call(builder.field(builder.use("lt"), "mut_type"), builder.use("t_i32"))))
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
    top.append(
        builder.let(
            "rec_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("n", builder.use("t_i32")), entry("k", builder.use("t_i32"))),
            ),
        )
    )
    top.append(builder.let("rec_mut", builder.call(builder.field(builder.use("lt"), "mut_type"), builder.use("rec_t"))))
    # the owned locals lent by reference (a plain value never converts to a borrow)
    for name, of in [("i32_l", "t_i32"), ("rec_l", "rec_t")]:
        top.append(
            builder.let(
                name + "_own",
                builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of)), "own"),
            )
        )
    top.append(builder.let("rec_fn_t", _function_type(builder, [builder.use("rec_mut")], builder.use("t_i32"))))
    top.append(
        builder.let(
            "bmixed_fn_t",
            _function_type(builder, [builder.use("blk_mut"), builder.use("blk_ref")], builder.use("t_i32")),
        )
    )
    top.append(
        builder.let(
            "bmove_fn_t",
            _function_type(builder, [builder.use("blk_mut"), builder.use("blk_type")], builder.use("t_i32")),
        )
    )
    top.append(
        builder.let(
            "bmuse_fn_t", _function_type(builder, [builder.use("blk_mut"), builder.use("t_i32")], builder.use("t_i32"))
        )
    )
    top.append(
        builder.let(
            "bshare_fn_t",
            _function_type(builder, [builder.use("blk_ref"), builder.use("blk_ref")], builder.use("t_i32")),
        )
    )
    top.append(builder.let("mut_fn_t", _function_type(builder, [builder.use("i32_mut")], builder.use("t_i32"))))
    top.append(
        builder.let(
            "pair_fn_t", _function_type(builder, [builder.use("i32_mut"), builder.use("i32_mut")], builder.use("t_i32"))
        )
    )
    top.append(builder.let("blk_fn_t", _function_type(builder, [builder.use("blk_mut")], builder.use("t_i32"))))
    top.append(
        builder.let(
            "bpair_fn_t",
            _function_type(builder, [builder.use("blk_mut"), builder.use("blk_mut")], builder.use("t_i32")),
        )
    )
    top.append(builder.let("i32_fn_t", _function_type(builder, [builder.use("t_i32")], builder.use("t_i32"))))
    top.append(
        builder.let(
            "padd_fn_t",
            _function_type(
                builder, [builder.use("rec_mut"), builder.use("t_i32")], builder.field(builder.use("llvm"), "void")
            ),
        )
    )
    top.append(builder.let("main_fn_t", _function_type(builder, [], builder.use("t_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    def add(place, amount):
        return builder.module_builder.set(place, builder.module_builder.operator_add(place, builder.number(amount)))

    def coroutine(name, parameters, function_type, *statements):
        top.append(
            func(builder, "llvm", "ll", name, parameters, function_type, builder.sequence(*statements), kind="coro_fn")
        )

    def plain(name, parameters, function_type, *statements):
        top.append(func(builder, "llvm", "ll", name, parameters, function_type, builder.sequence(*statements)))

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def call(name, *arguments):
        return builder.call(
            lower_field(name, "call"), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def suspend():
        return builder.call(lower_field("llvm", "suspend"), builder.tuple())

    def local(name):
        """An owned local i32 `name` (`destructor.local`) holding `n`."""
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.module_builder.operator_add(builder.use("n"), builder.number(0)), lower_use("i32_l_own")
            ),
        )

    def record_local(first, second):
        """An owned local record {n, k}."""
        return builder.module_builder.as_(
            builder.module_builder.as_(builder.record(entry("n", first), entry("k", second)), lower_use("rec_t")),
            lower_use("rec_l_own"),
        )

    def marker(block):
        return block_marker(builder, lower_use, block)

    def land(value):
        """A labeled block whose result is `v` (the value lands at the block's landing)."""
        return builder.module_builder.labeled("__land", builder.module_builder.return_to("__land", value))

    def block():
        """Statements: a block `bb` owned by the coroutine, marked `n`."""
        return marked_block(builder, lower_use, "bb", builder.use("n"))

    coroutine(
        "bump",
        ["m"],
        "mut_fn_t",
        suspend(),
        add(builder.use("m"), 1),
        builder.return_(builder.module_builder.operator_add(builder.use("m"), builder.number(0))),
    )
    coroutine(
        "twice",
        ["m"],
        "mut_fn_t",
        builder.let("a", call("bump", builder.use("m"))),
        builder.let("b", call("bump", builder.use("m"))),
        add(builder.use("m"), 10),
        builder.return_(builder.module_builder.operator_add(builder.use("m"), builder.number(0))),
    )
    coroutine(
        "pair",
        ["a", "b"],
        "pair_fn_t",
        suspend(),
        add(builder.use("a"), 1),
        add(builder.use("b"), 1),
        builder.return_(builder.module_builder.operator_add(builder.use("a"), builder.use("b"))),
    )
    plain(
        "ppair",
        ["a", "b"],
        "pair_fn_t",
        add(builder.use("a"), 1),
        add(builder.use("b"), 1),
        builder.return_(builder.module_builder.operator_add(builder.use("a"), builder.use("b"))),
    )

    def field_sum():
        return builder.return_(
            builder.module_builder.operator_add(
                builder.field(builder.use("m"), "n"), builder.field(builder.use("m"), "k")
            )
        )

    coroutine(
        "mark",
        ["b"],
        "blk_fn_t",
        suspend(),
        add(marker(builder.use("b")), 1),
        builder.return_(marker(builder.use("b"))),
    )
    coroutine(
        "mark2",
        ["b"],
        "blk_fn_t",
        builder.let("a", call("mark", builder.use("b"))),
        builder.let("a2", call("mark", builder.use("b"))),
        add(marker(builder.use("b")), 10),
        builder.return_(marker(builder.use("b"))),
    )
    if error == "twice_held":
        coroutine("bpair", ["a", "b"], "bpair_fn_t", suspend(), builder.return_(marker(builder.use("a"))))
    if error is None:
        coroutine(
            "cfields",
            ["m"],
            "rec_fn_t",
            builder.let("c", call("pair", builder.field(builder.use("m"), "n"), builder.field(builder.use("m"), "k"))),
            field_sum(),
        )
        plain(
            "fsum",
            ["m"],
            "rec_fn_t",
            builder.let(
                "c", plain_call("ppair", builder.field(builder.use("m"), "n"), builder.field(builder.use("m"), "k"))
            ),
            field_sum(),
        )
        plain(
            "padd",
            ["m", "d"],
            "padd_fn_t",
            builder.module_builder.set(
                builder.field(builder.use("m"), "n"),
                builder.module_builder.operator_add(builder.field(builder.use("m"), "n"), builder.use("d")),
            ),
        )
        plain(
            "fstep",
            ["m"],
            "rec_fn_t",
            builder.let("left", i32(3)),
            builder.module_builder.labeled(
                "work",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_gt(builder.use("left"), builder.number(0))),
                            builder.module_builder.return_label("work"),
                        ),
                        builder.let("d", builder.field(builder.use("m"), "k")),
                        plain_call("padd", builder.use("m"), builder.use("d")),
                        add(builder.field(builder.use("m"), "k"), 1),
                        builder.module_builder.set(
                            builder.use("left"),
                            builder.module_builder.operator_sub(builder.use("left"), builder.number(1)),
                        ),
                    )
                ),
            ),
            builder.return_(
                builder.module_builder.operator_add(builder.field(builder.use("m"), "n"), builder.number(0))
            ),
        )
        coroutine(
            "outer",
            ["n"],
            "i32_fn_t",
            local("q"),
            builder.let("a", call("bump", builder.use("q"))),
            builder.let("b", call("twice", builder.use("q"))),
            local("r"),
            builder.let("c", call("pair", builder.use("q"), builder.use("r"))),
            add(builder.use("q"), 100),
            builder.let("s", record_local(i32(1), i32(2))),
            builder.let("d", call("cfields", builder.use("s"))),
            builder.return_(
                builder.module_builder.operator_add(
                    builder.module_builder.operator_add(builder.use("q"), builder.use("r")), builder.use("d")
                )
            ),
        )
        coroutine(
            "bouter",
            ["n"],
            "i32_fn_t",
            *block(),
            builder.let("a", call("mark", builder.use("bb"))),
            builder.let("a2", call("mark2", builder.use("bb"))),
            builder.return_(marker(builder.use("bb"))),
        )
        plain(
            "bshare",
            ["a", "b"],
            "bshare_fn_t",
            builder.return_(builder.module_builder.operator_add(marker(builder.use("a")), marker(builder.use("b")))),
        )
        plain(
            "bboth",
            ["n"],
            "i32_fn_t",
            *block(),
            builder.return_(
                plain_call(
                    "bshare",
                    builder.module_builder.as_(builder.use("bb"), lower_use("blk_ref")),
                    builder.module_builder.as_(builder.use("bb"), lower_use("blk_ref")),
                )
            ),
        )
        plain(
            "bbshare",
            ["m"],
            "blk_fn_t",
            builder.return_(
                plain_call(
                    "bshare",
                    builder.module_builder.as_(builder.use("m"), lower_use("blk_ref")),
                    builder.module_builder.as_(builder.use("m"), lower_use("blk_ref")),
                )
            ),
        )
        plain("bbboth", ["n"], "i32_fn_t", *block(), builder.return_(plain_call("bbshare", builder.use("bb"))))
        plain(
            "lboth",
            ["n"],
            "i32_fn_t",
            *block(),
            builder.return_(
                plain_call(
                    "bshare",
                    land(builder.module_builder.as_(builder.use("bb"), lower_use("blk_ref"))),
                    builder.module_builder.as_(builder.use("bb"), lower_use("blk_ref")),
                )
            ),
        )
        top.append(frame_dep(builder, "outer"))
        top.append(frame_dep(builder, "bouter"))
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
            *run("outer", "of", 1, 122),
            *run("bouter", "bf", 1, 14),
            builder.let("s", record_local(i32(1), i32(2))),
            check(builder.equal(plain_call("fsum", builder.use("s")), builder.number(5))),
            builder.let("s2", record_local(i32(1), i32(2))),
            check(builder.equal(plain_call("fstep", builder.use("s2")), builder.number(10))),
            check(builder.equal(plain_call("bboth", i32(1)), builder.number(2))),
            check(builder.equal(plain_call("bbboth", i32(1)), builder.number(2))),
            check(builder.equal(plain_call("lboth", i32(1)), builder.number(2))),
            builder.return_(builder.use("fails")),
        ]
    elif error in PLAIN_ERRORS:
        plain("bpairp", ["a", "b"], "bpair_fn_t", builder.return_(marker(builder.use("a"))))
        plain("bmixed", ["a", "b"], "bmixed_fn_t", builder.return_(marker(builder.use("a"))))
        plain("bmove", ["a", "b"], "bmove_fn_t", builder.return_(marker(builder.use("a"))))
        plain("bmuse", ["a", "b"], "bmuse_fn_t", builder.return_(marker(builder.use("a"))))
        bodies = {
            "twice_held_plain": [
                *block(),
                builder.let("c", plain_call("bpairp", builder.use("bb"), builder.use("bb"))),
            ],
            "ref_mut": [*block(), builder.let("c", plain_call("bmixed", builder.use("bb"), builder.use("bb")))],
            "cast_move": [
                *block(),
                builder.let(
                    "c",
                    plain_call(
                        "bmove",
                        builder.module_builder.as_(builder.use("bb"), lower_use("blk_mut")),
                        builder.call(builder.field(builder.use("bb"), "move"), builder.tuple()),
                    ),
                ),
            ],
            "cast_mut_use": [
                *block(),
                builder.let(
                    "c",
                    plain_call(
                        "bmuse",
                        builder.module_builder.as_(builder.use("bb"), lower_use("blk_mut")),
                        marker(builder.use("bb")),
                    ),
                ),
            ],
            "cast_mut_ref": [
                *block(),
                builder.let(
                    "c",
                    plain_call(
                        "bmixed",
                        builder.module_builder.as_(builder.use("bb"), lower_use("blk_mut")),
                        builder.module_builder.as_(builder.use("bb"), lower_use("blk_ref")),
                    ),
                ),
            ],
            "bcast_mut_use": [*block(), builder.let("c", plain_call("bbad", builder.use("bb")))],
            "bcast_mut_ref": [*block(), builder.let("c", plain_call("bbad", builder.use("bb")))],
            "land_mut_use": [
                *block(),
                builder.let(
                    "c",
                    plain_call(
                        "bmuse",
                        land(builder.module_builder.as_(builder.use("bb"), lower_use("blk_mut"))),
                        marker(builder.use("bb")),
                    ),
                ),
            ],
            "field_twice": [
                builder.let("s", record_local(builder.use("n"), builder.use("n"))),
                builder.let("c", plain_call("fsame", builder.use("s"))),
            ],
        }
        if error == "field_twice":
            plain(
                "fsame",
                ["m"],
                "rec_fn_t",
                builder.return_(
                    plain_call("ppair", builder.field(builder.use("m"), "n"), builder.field(builder.use("m"), "n"))
                ),
            )
        if error == "bcast_mut_use":
            plain(
                "bbad",
                ["m"],
                "blk_fn_t",
                builder.return_(
                    plain_call(
                        "bmuse",
                        builder.module_builder.as_(builder.use("m"), lower_use("blk_mut")),
                        marker(builder.use("m")),
                    )
                ),
            )
        if error == "bcast_mut_ref":
            plain(
                "bbad",
                ["m"],
                "blk_fn_t",
                builder.return_(
                    plain_call(
                        "bmixed",
                        builder.module_builder.as_(builder.use("m"), lower_use("blk_mut")),
                        builder.module_builder.as_(builder.use("m"), lower_use("blk_ref")),
                    )
                ),
            )
        plain("bad", ["n"], "i32_fn_t", *bodies[error], builder.return_(builder.use("n")))
        checks = [builder.return_(plain_call("bad", i32(1)))]
    else:
        top.append(frame_dep(builder, "bump"))
        bodies = {
            "new": [local("q"), builder.let("f", builder.call(lower_field("bump", "new"), builder.use("q")))],
            "init": [
                local("q"),
                builder.call(
                    lower_field("bump", "init"),
                    builder.tuple(builder.call(lower_use("bump_frame"), builder.tuple()), builder.use("q")),
                ),
            ],
            "owned_new": [*block(), builder.let("f", builder.call(lower_field("mark", "new"), builder.use("bb")))],
            "twice_held": [*block(), builder.let("c", call("bpair", builder.use("bb"), builder.use("bb")))],
        }
        coroutine("bad", ["n"], "i32_fn_t", *bodies[error], builder.return_(builder.use("n")))
        top.append(frame_dep(builder, "bad"))
        checks = [
            builder.let("f", builder.call(lower_use("bad_frame"), builder.tuple())),
            builder.call(lower_field("bad", "init"), builder.tuple(builder.use("f"), i32(1))),
            builder.return_(i32(0)),
        ]
    top.append(main_func(builder, "ll", "main_fn_t", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
