"""union-test.atz: an llvm app exercising union-llvm.atz over the target's tuple values: a union of a unit
variant, an i32 variant and a pair variant made by its constructors, read with `match` (exhaustive and with a fallback),
passed to and returned from a function, assigned through its binding; and a union over an owned block (destructor.atz, a
destroy counting into a cell) beside a unit variant, declared and implemented with a type made at runtime: a consumed
temporary's payload is destroyed with the case binding, a bound union destroys its payload at its scope's end, `.move()`
consumes, an unmatched union destroys its payload when dropped or assigned over, a unit variant destroys nothing, a
match without `.move()` reads the payload in place, and a match through a shared borrow yields its payload out of the
arm (a reborrow of the matched place, used after the match: Rust's `match &o { Some(h) => h, .. }`), passed straight to
a call, put in a tuple literal (before or after a plain value) whose element is bound and used in a loop past a branch
that traps, and matched through a borrow of a bound tuple's element; and a union whose
variants lay out differently, each variant read back bound and through a function. The app exits with the number of
failed checks. The `ERR_*` apps must fail to compile.
"""

from .. import target_mb as tm
from ..llvm.app import typed_func_dep
from ..memory.counted import owned_block
from ..root_mode import APP
from .option_test import OWNED_DESTROYS, app_module, eat_lets, owned_checks

CHECKS = 68
# The apps that must fail to compile, each the app with one refused use of an owned union (`_bad`): dropped while
# borrowed, used after a drop, its payload moved by a match in one branch of an `if` and not the other, taken whole
# or borrowed after a match moved its payload.
ERROR_DROP_BORROWED = "err_drop_borrowed"
ERROR_DROP_USE = "err_drop_use"
ERROR_IF_MOVED = "err_if_moved"
ERROR_TAKE_MOVED = "err_take_moved"
ERROR_BORROW_MOVED = "err_borrow_moved"
# The payload yielded out of a match through a shared borrow (`yielded`) outliving the matched value: dropped, or moved
# into `eat_own`, while it is used after.
ERROR_YIELD_DROP = "err_yield_drop"
ERROR_YIELD_MOVE = "err_yield_move"
# The union cast to a mutable borrow and moved, the two arguments of one call (`ou_mut_eat`): the borrow would outlive
# the move.
ERROR_CAST_MOVE = "err_cast_move"
# The layout union: variants of different shapes, each payload's components with the type binding they are made of;
# each is the one storage, sized for the largest (`r`).
LAYOUT = [
    ("p", [(3, "t_i32"), (2.5, "lay_f64")]),
    ("q", [(5000000000, "lay_i64"), (-4, "t_i32")]),
    ("r", [(1.25, "lay_f64"), (-0.5, "lay_f64"), (7, "t_i32")]),
]


def _checks(builder, lower_use, check, bump):
    """The checks over `bump`, the function mapping `b(v)` to `b(v + 1)`, `c((x, y))` to `c((y, x))`, `a` to itself."""

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("t_i32"))

    def value_of(union):
        """The payload as a number: -1 for `a`, the number of `b`, the second of `c`'s pair."""
        return builder.match_of(
            union,
            "v",
            None,
            builder.entry("a", i32(-1)),
            builder.entry("b", builder.use("v")),
            builder.entry("c", builder.module_builder.field(builder.use("v"), builder.number(1))),
        )

    def b_number_or(union, default):
        """`b`'s number, or `dflt` from the fallback arm."""
        return builder.match_of(union, "v", i32(default), builder.entry("b", builder.use("v")))

    def variant_a():
        return builder.call(lower_use("u_a"), builder.tuple())

    def variant_b(value):
        return builder.call(lower_use("u_b"), value)

    def variant_c(first, second):
        return builder.call(lower_use("u_c"), builder.tuple(i32(first), i32(second)))

    return [
        builder.let("x", variant_b(builder.number(10))),
        check(builder.equal(value_of(builder.use("x")), builder.number(10))),
        builder.let("y", variant_a()),
        check(builder.equal(value_of(builder.use("y")), builder.number(-1))),
        check(builder.equal(b_number_or(builder.use("y"), -2), builder.number(-2))),
        builder.let("z", variant_c(3, 4)),
        check(builder.equal(value_of(builder.use("z")), builder.number(4))),
        check(builder.equal(b_number_or(builder.use("z"), -3), builder.number(-3))),
        # through a function
        check(builder.equal(value_of(builder.call(bump, builder.use("x"))), builder.number(11))),
        check(builder.equal(value_of(builder.call(bump, builder.use("y"))), builder.number(-1))),
        check(builder.equal(value_of(builder.call(bump, builder.use("z"))), builder.number(3))),
        # assigned over, each variant in turn
        builder.module_builder.set(builder.use("x"), variant_a()),
        check(builder.equal(value_of(builder.use("x")), builder.number(-1))),
        builder.module_builder.set(builder.use("x"), variant_c(7, 8)),
        check(builder.equal(value_of(builder.use("x")), builder.number(8))),
        builder.module_builder.set(builder.use("x"), variant_b(builder.number(9))),
        check(builder.equal(value_of(builder.use("x")), builder.number(9))),
        # returned through a labeled block
        builder.let(
            "w",
            builder.module_builder.labeled(
                "w",
                builder.sequence(
                    builder.module_builder.return_to("w", builder.call(bump, variant_b(builder.number(20))))
                ),
            ),
        ),
        check(builder.equal(value_of(builder.use("w")), builder.number(21))),
        *_layout_checks(builder, lower_use, check),
    ]


def _layout_checks(builder, lower_use, check):
    """Every variant of the layout union made and read back component by component, bound and through `lay_id`;
    matched for the next variant it takes the fallback."""

    def missing(type_name):
        return -1.5 if type_name == "lay_f64" else -1

    def component(union, key, index, type_name):
        return builder.match_of(
            union,
            "v",
            builder.module_builder.as_(builder.number(missing(type_name)), lower_use(type_name)),
            builder.entry(key, builder.module_builder.field(builder.use("v"), builder.number(index))),
        )

    out = []
    for variant_index, (key, parts) in enumerate(LAYOUT):
        name = "lay_v" + key
        out.append(
            builder.let(
                name,
                builder.call(
                    lower_use("lay_" + key),
                    builder.tuple(
                        *[
                            builder.module_builder.as_(builder.number(value), lower_use(type_name))
                            for value, type_name in parts
                        ]
                    ),
                ),
            )
        )
        for union in [builder.use(name), builder.call(lower_use("lay_id"), builder.use(name))]:
            for i, (value, type_name) in enumerate(parts):
                out.append(check(builder.equal(component(union, key, i, type_name), builder.number(value))))
        other, other_parts = LAYOUT[(variant_index + 1) % len(LAYOUT)]
        first_type = other_parts[0][1]
        out.append(
            check(
                builder.equal(component(builder.use(name), other, 0, first_type), builder.number(missing(first_type)))
            )
        )
    return out


def _bump_body(builder, lower_use):
    """bump(u): b(v + 1) for b(v), c((y, x)) for c((x, y)), a for a."""
    return builder.match_of(
        builder.use("u"),
        "v",
        None,
        builder.entry("a", builder.call(lower_use("u_a"), builder.tuple())),
        builder.entry(
            "b",
            builder.call(lower_use("u_b"), builder.module_builder.operator_add(builder.use("v"), builder.number(1))),
        ),
        builder.entry(
            "c",
            builder.call(
                lower_use("u_c"),
                builder.tuple(
                    builder.module_builder.field(builder.use("v"), builder.number(1)),
                    builder.module_builder.field(builder.use("v"), builder.number(0)),
                ),
            ),
        ),
    )


def _owned(builder, lower_use, check, mode):
    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder, lower_use("ptr_cast"), builder.call(lower_use("count"), builder.tuple()), lower_use("t_pi32")
            ),
            builder.number(0),
        )

    def block_variant(constructor):
        return builder.call(lower_use(constructor), owned_block(builder, lower_use))

    def drop(union):
        return builder.call(builder.field(union, "drop"), builder.tuple())

    def eat_case(name):
        return builder.sequence(builder.let(name, builder.call(lower_use("eat_blk"), builder.use("x"))))

    def yield_of(binding):
        """`yield_at` the bound union `o`."""
        return yield_at(builder.use(binding))

    def yield_at(place):
        """The payload of the union at `place` (holding a block) matched through its shared borrow and yielded out of
        the arm: a borrow of the place (`empty` traps)."""
        return builder.match_of(
            builder.module_builder.as_(place, lower_use("ou_ref")),
            "x",
            None,
            builder.entry("blk", builder.use("x")),
            builder.entry(
                "empty", builder.call(builder.lower(builder.field(builder.use("llvm"), "trap")), builder.tuple())
            ),
        )

    def yielded(name, binding):
        """`yield_of(o)` bound as `name`."""
        return builder.let(name, yield_of(binding))

    destroys = OWNED_DESTROYS
    out = owned_checks(builder, lower_use, check, "ou_blk", "ou_empty", "blk", "empty") + [
        # a bound value matched through a shared borrow in a function (`ou_tag`): read in place, nothing moves or
        # drops; the value drops with its scope
        builder.sequence(
            builder.let("o6", block_variant("ou_blk")),
            check(builder.equal(builder.call(lower_use("ou_tag"), builder.use("o6")), builder.number(1))),
            check(builder.equal(cell(), builder.number(destroys))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 1))),
        # the payload yielded out of a match through a shared borrow is used after the match (`blk_live`); nothing
        # moves or drops until the value's scope ends
        builder.sequence(
            builder.let("o7", block_variant("ou_blk")),
            yielded("h7", "o7"),
            check(builder.equal(builder.call(lower_use("blk_live"), builder.use("h7")), builder.number(1))),
            check(builder.equal(cell(), builder.number(destroys + 1))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 2))),
        # the yielded payload passed straight to a call
        builder.sequence(
            builder.let("o8", block_variant("ou_blk")),
            check(builder.equal(builder.call(lower_use("blk_live"), yield_of("o8")), builder.number(1))),
            check(builder.equal(cell(), builder.number(destroys + 2))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 3))),
        # the yielded payload put in a tuple literal, the tuple bound, its element used
        builder.sequence(
            builder.let("o9", block_variant("ou_blk")),
            builder.let(
                "t9", builder.tuple(yield_of("o9"), builder.module_builder.as_(builder.number(1), lower_use("t_i32")))
            ),
            check(
                builder.equal(
                    builder.call(
                        lower_use("blk_live"), builder.module_builder.field(builder.use("t9"), builder.number(0))
                    ),
                    builder.number(1),
                )
            ),
            check(builder.equal(cell(), builder.number(destroys + 3))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 4))),
        # matched through a shared borrow of a field of a bound tuple: the payload yielded bound, passed to a call,
        # put in a tuple
        builder.sequence(
            builder.let(
                "r10",
                builder.tuple(
                    block_variant("ou_blk"), builder.module_builder.as_(builder.number(1), lower_use("t_i32"))
                ),
            ),
            builder.let("h10", yield_at(builder.module_builder.field(builder.use("r10"), builder.number(0)))),
            check(builder.equal(builder.call(lower_use("blk_live"), builder.use("h10")), builder.number(1))),
            check(
                builder.equal(
                    builder.call(
                        lower_use("blk_live"),
                        yield_at(builder.module_builder.field(builder.use("r10"), builder.number(0))),
                    ),
                    builder.number(1),
                )
            ),
            builder.let(
                "t10",
                builder.tuple(
                    yield_at(builder.module_builder.field(builder.use("r10"), builder.number(0))),
                    builder.module_builder.as_(builder.number(1), lower_use("t_i32")),
                ),
            ),
            builder.let("u10", builder.module_builder.field(builder.use("t10"), builder.number(0))),
            check(builder.equal(builder.call(lower_use("blk_live"), builder.use("u10")), builder.number(1))),
            # used in a loop and past a branch that traps (the bindings fork and merge)
            builder.let("i10", builder.module_builder.as_(builder.number(0), lower_use("t_i32"))),
            builder.let("k10", builder.module_builder.as_(builder.number(0), lower_use("t_i32"))),
            builder.module_builder.labeled(
                "l10",
                builder.foreach(
                    builder.lower(builder.field(builder.use("llvm"), "loop")),
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_lt(builder.use("i10"), builder.number(3))),
                            builder.module_builder.return_label("l10"),
                        ),
                        builder.module_builder.set(
                            builder.use("k10"),
                            builder.module_builder.operator_add(
                                builder.use("k10"), builder.call(lower_use("blk_live"), builder.use("u10"))
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("k10"), builder.number(0)),
                            builder.call(builder.lower(builder.field(builder.use("llvm"), "trap")), builder.tuple()),
                        ),
                        builder.module_builder.set(
                            builder.use("i10"),
                            builder.module_builder.operator_add(builder.use("i10"), builder.number(1)),
                        ),
                    ),
                ),
            ),
            check(builder.equal(builder.use("k10"), builder.number(3))),
            # after a plain value in a tuple
            builder.let(
                "t11",
                builder.tuple(
                    builder.module_builder.as_(builder.number(1), lower_use("t_i32")),
                    yield_at(builder.module_builder.field(builder.use("r10"), builder.number(0))),
                ),
            ),
            builder.let("u11", builder.module_builder.field(builder.use("t11"), builder.number(1))),
            check(builder.equal(builder.call(lower_use("blk_live"), builder.use("u11")), builder.number(1))),
            check(builder.equal(cell(), builder.number(destroys + 4))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 5))),
    ]
    if mode == APP:
        return out

    def moved_by_match(binding):
        return builder.match_of(
            builder.use(binding),
            "x",
            None,
            builder.entry("blk", eat_case("rb")),
            builder.entry("empty", builder.sequence()),
        )

    bad = {
        ERROR_DROP_BORROWED: [
            builder.let("rb", builder.module_builder.as_(builder.use("ob"), lower_use("ou_ref"))),
            drop(builder.use("ob")),
            builder.let("tb", builder.call(lower_use("ou_tag"), builder.use("rb"))),
        ],
        ERROR_DROP_USE: [
            drop(builder.use("ob")),
            builder.let(
                "tb",
                builder.match_of(
                    builder.use("ob"),
                    "x",
                    None,
                    builder.entry("blk", builder.module_builder.as_(builder.number(1), lower_use("t_i32"))),
                    builder.entry("empty", builder.module_builder.as_(builder.number(0), lower_use("t_i32"))),
                ),
            ),
        ],
        ERROR_IF_MOVED: [
            builder.if_only(builder.equal(cell(), builder.number(0)), builder.sequence(moved_by_match("ob")))
        ],
        ERROR_TAKE_MOVED: [
            moved_by_match("ob"),
            builder.let("tb", builder.call(lower_use("eat_own"), builder.use("ob"))),
        ],
        ERROR_BORROW_MOVED: [
            moved_by_match("ob"),
            builder.let("tb", builder.call(lower_use("ou_tag"), builder.use("ob"))),
        ],
        ERROR_YIELD_DROP: [
            yielded("hb", "ob"),
            drop(builder.use("ob")),
            builder.let("tb", builder.call(lower_use("blk_live"), builder.use("hb"))),
        ],
        ERROR_YIELD_MOVE: [
            yielded("hb", "ob"),
            builder.let("ub", builder.call(lower_use("eat_own"), builder.use("ob"))),
            builder.let("tb", builder.call(lower_use("blk_live"), builder.use("hb"))),
        ],
        ERROR_CAST_MOVE: [
            builder.let(
                "tb",
                builder.call(
                    lower_use("ou_mut_eat"),
                    builder.tuple(
                        builder.module_builder.as_(builder.use("ob"), lower_use("ou_mut")),
                        builder.call(builder.field(builder.use("ob"), "move"), builder.tuple()),
                    ),
                ),
            ),
        ],
    }[mode]
    return out + [builder.sequence(builder.let("ob", block_variant("ou_blk")), *bad)]


def _union(builder, top, bind, names, payloads):
    """Declares and implements the union `bind` of `names` (a tuple) with `payloads` ((name, type expression)
    pairs): binds `<bind>_t` (the type) and `<bind>_<name>` (each constructor)."""
    top.append(
        builder.let(
            bind + "_d",
            builder.call(
                builder.field(builder.use("union"), "declare"), builder.tuple(*[builder.string(name) for name in names])
            ),
        )
    )
    top.append(
        builder.let(
            bind,
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    builder.entry("union", builder.field(builder.use(bind + "_d"), "raw")),
                    builder.entry(
                        "payloads", builder.record(*[builder.entry(name, type_) for name, type_ in payloads])
                    ),
                ),
            ),
        )
    )
    top.append(builder.let(bind + "_t", builder.field(builder.use(bind), "type")))
    for name in names:
        top.append(
            builder.let(
                bind + "_" + name,
                builder.call_method(builder.field(builder.use(bind), "make"), "get", builder.string(name)),
            )
        )


def _union_lets(builder, top, library):
    """Binds the union type `u_t` of `{a: unit, b: i32, c: (i32, i32)}` and its constructors `u_a`, `u_b`, `u_c`."""
    top.append(
        builder.let(
            "pair_t",
            builder.call(
                builder.field(builder.use(library), "tuple"), builder.tuple(builder.use("t_i32"), builder.use("t_i32"))
            ),
        )
    )
    _union(
        builder,
        top,
        "u",
        ("a", "b", "c"),
        [("a", builder.field(builder.use(library), "unit")), ("b", builder.use("t_i32")), ("c", builder.use("pair_t"))],
    )
    # the layout union `lay_t` and `lay_id`, its identity function
    for type_name in ["i64", "f64"]:
        top.append(builder.let("lay_" + type_name, builder.field(builder.use(library), type_name)))
    payloads = []
    for key, parts in LAYOUT:
        top.append(
            builder.let(
                "lay_" + key + "_t",
                builder.call(
                    builder.field(builder.use(library), "tuple"),
                    builder.tuple(*[builder.use(type_name) for _, type_name in parts]),
                ),
            )
        )
        payloads.append((key, builder.use("lay_" + key + "_t")))
    _union(builder, top, "lay", tuple(key for key, _ in LAYOUT), payloads)
    top.append(
        typed_func_dep(
            builder,
            builder.use(library),
            "lay_id",
            ["u"],
            ["lay_t"],
            "lay_t",
            builder.sequence(builder.return_(builder.use("u"))),
        )
    )


def _owned_union_lets(builder, top, library):
    """Top-level statements: the union of an owned block or nothing (from the lowered block type: a type made at
    runtime, so `impl` takes its host-runtime twin), its constructors and consumers (`eat_lets`); a union over
    an llvm array (a type with no zero: the storage holds a payload whole, so a payload needs none)."""
    _union(
        builder,
        top,
        "ou",
        ("empty", "blk"),
        [("empty", builder.field(builder.use(library), "unit")), ("blk", builder.use("blk_type"))],
    )
    eat_lets(builder, top, library, "ou_t")
    array_type = builder.call(
        builder.field(builder.use(library), "array"),
        builder.record(builder.entry("elem", builder.use("t_i32")), builder.entry("count", builder.number(2))),
    )
    _union(builder, top, "zu", ("a",), [("a", array_type)])
    top.append(builder.let("ou_ref", builder.field(builder.use("ou"), "ref")))
    top.append(builder.let("ou_mut", builder.field(builder.use("ou"), "mut")))
    top.append(builder.let("blk_ref", builder.field(builder.use("blk"), "ref")))
    # 1 for a block taken by shared borrow (a use of the borrow)
    top.append(
        typed_func_dep(
            builder,
            builder.use(library),
            "blk_live",
            ["b"],
            ["blk_ref"],
            "t_i32",
            builder.sequence(
                builder.return_(builder.module_builder.as_(builder.number(1), builder.lower(builder.use("t_i32"))))
            ),
        )
    )
    # a union taken by mutable borrow beside one taken whole (which drops at the end): 1
    top.append(
        typed_func_dep(
            builder,
            builder.use(library),
            "ou_mut_eat",
            ["m", "w"],
            ["ou_mut", "ou_t"],
            "t_i32",
            builder.sequence(
                builder.return_(builder.module_builder.as_(builder.number(1), builder.lower(builder.use("t_i32"))))
            ),
        )
    )
    # the tag of a union taken by shared borrow: 1 for the block, 0 for nothing
    top.append(
        typed_func_dep(
            builder,
            builder.use(library),
            "ou_tag",
            ["s"],
            ["ou_ref"],
            "t_i32",
            builder.sequence(
                builder.match_of(
                    builder.use("s"),
                    "x",
                    None,
                    builder.entry(
                        "blk",
                        builder.return_(
                            builder.module_builder.as_(builder.number(1), builder.lower(builder.use("t_i32")))
                        ),
                    ),
                    builder.entry(
                        "empty",
                        builder.return_(
                            builder.module_builder.as_(builder.number(0), builder.lower(builder.use("t_i32")))
                        ),
                    ),
                )
            ),
        )
    )


def module(builder, mode=APP):
    return app_module(
        builder,
        "union",
        _union_lets,
        _owned_union_lets,
        ("bump", "u", "u_t", _bump_body),
        _checks,
        lambda inner_builder, lo, check: _owned(inner_builder, lo, check, mode),
    )
