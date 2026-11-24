"""union-test.atz: an llvm app exercising union-llvm.atz over the target's tuple values: a union of a unit
variant, an i32 variant and a pair variant made by its constructors, read with `match` (exhaustive and with a fallback),
passed to and returned from a function, assigned through its binding; and a union over an owned block (destructor.atz, a
destroy counting into a cell) beside a unit variant, declared and implemented with a type made dynamically: a consumed
temporary's payload is destroyed with the case binding, a bound union destroys its payload at its scope's end, `.move()`
consumes, an unmatched union destroys its payload when dropped or assigned over, a unit variant destroys nothing, a
match without `.move()` reads the payload in place, and a match through a shared borrow yields its payload out of the
arm (a reborrow of the matched place, used after the match: Rust's `match &o { Some(h) => h, .. }`), passed straight to
a call, put in a tuple literal (before or after a plain value) whose element is bound and used in a loop past a branch
that traps, and matched through a borrow of a bound tuple's element; and a union whose
variants lay out differently, each variant read back bound and through a function. The app exits with the number of
failed checks. The `ERROR_*` apps must fail to compile.
"""

from .. import target_builder
from ..llvm.app import typed_function_dependency
from ..memory.counted import owned_block
from ..root_mode import APP
from .option_test import OWNED_DESTROYS, app_module, eat_lets, owned_checks

CHECKS = 68
# The apps that must fail to compile, each the app with one refused use of an owned union (`_bad`): dropped while
# borrowed, used after a drop, its payload moved by a match in one branch of an `if` and not the other, taken whole
# or borrowed after a match moved its payload.
ERROR_DROP_BORROWED = "error_drop_borrowed"
ERROR_DROP_USE = "error_drop_use"
ERROR_IF_MOVED = "error_if_moved"
ERROR_TAKE_MOVED = "error_take_moved"
ERROR_BORROW_MOVED = "error_borrow_moved"
# The payload yielded out of a match through a shared borrow (`yielded`) outliving the matched value: dropped, or moved
# into `eat_own`, while it is used after.
ERROR_YIELD_DROP = "error_yield_drop"
ERROR_YIELD_MOVE = "error_yield_move"
# The union cast to a mutable borrow and moved, the two arguments of one call (`owned_union_mut_eat`): the borrow would
# outlive the move.
ERROR_CAST_MOVE = "error_cast_move"
# The layout union: variants of different shapes, each payload's components with the type binding they are made of;
# each is the one storage, sized for the largest (`floats_int`).
LAYOUT = [
    ("int_float", [(3, "type_i32"), (2.5, "layout_f64")]),
    ("long_int", [(5000000000, "layout_i64"), (-4, "type_i32")]),
    ("floats_int", [(1.25, "layout_f64"), (-0.5, "layout_f64"), (7, "type_i32")]),
]


def _checks(builder, lower_use, check, bump):
    """The checks over `bump`, the function mapping `number(payload)` to `number(payload + 1)`, `pair((x, y))` to
    `pair((y, x))`, `nothing` to itself."""

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("type_i32"))

    def value_of(union):
        """The payload as a number: -1 for `nothing`, the number of `number`, the second of `pair`'s pair."""
        return builder.match_of(
            union,
            "payload",
            None,
            builder.entry("nothing", i32(-1)),
            builder.entry("number", builder.use("payload")),
            builder.entry("pair", builder.module_builder.field(builder.use("payload"), builder.number(1))),
        )

    def number_or(union, default):
        """`number`'s payload, or `default` from the fallback arm."""
        return builder.match_of(union, "payload", i32(default), builder.entry("number", builder.use("payload")))

    def variant_nothing():
        return builder.call(lower_use("variants_nothing"), builder.tuple())

    def variant_number(value):
        return builder.call(lower_use("variants_number"), value)

    def variant_pair(first, second):
        return builder.call(lower_use("variants_pair"), builder.tuple(i32(first), i32(second)))

    return [
        builder.let("number_value", variant_number(builder.number(10))),
        check(builder.equal(value_of(builder.use("number_value")), builder.number(10))),
        builder.let("nothing_value", variant_nothing()),
        check(builder.equal(value_of(builder.use("nothing_value")), builder.number(-1))),
        check(builder.equal(number_or(builder.use("nothing_value"), -2), builder.number(-2))),
        builder.let("pair_value", variant_pair(3, 4)),
        check(builder.equal(value_of(builder.use("pair_value")), builder.number(4))),
        check(builder.equal(number_or(builder.use("pair_value"), -3), builder.number(-3))),
        # through a function
        check(builder.equal(value_of(builder.call(bump, builder.use("number_value"))), builder.number(11))),
        check(builder.equal(value_of(builder.call(bump, builder.use("nothing_value"))), builder.number(-1))),
        check(builder.equal(value_of(builder.call(bump, builder.use("pair_value"))), builder.number(3))),
        # assigned over, each variant in turn
        builder.module_builder.set(builder.use("number_value"), variant_nothing()),
        check(builder.equal(value_of(builder.use("number_value")), builder.number(-1))),
        builder.module_builder.set(builder.use("number_value"), variant_pair(7, 8)),
        check(builder.equal(value_of(builder.use("number_value")), builder.number(8))),
        builder.module_builder.set(builder.use("number_value"), variant_number(builder.number(9))),
        check(builder.equal(value_of(builder.use("number_value")), builder.number(9))),
        # returned through a labeled block
        builder.let(
            "labeled",
            builder.module_builder.labeled(
                "labeled",
                builder.sequence(
                    builder.module_builder.return_to("labeled", builder.call(bump, variant_number(builder.number(20))))
                ),
            ),
        ),
        check(builder.equal(value_of(builder.use("labeled")), builder.number(21))),
        *_layout_checks(builder, lower_use, check),
    ]


def _layout_checks(builder, lower_use, check):
    """Every variant of the layout union made and read back component by component, bound and through `layout_id`;
    matched for the next variant it takes the fallback."""

    def missing(type_name):
        return -1.5 if type_name == "layout_f64" else -1

    def component(union, key, index, type_name):
        return builder.match_of(
            union,
            "payload",
            builder.module_builder.as_(builder.number(missing(type_name)), lower_use(type_name)),
            builder.entry(key, builder.module_builder.field(builder.use("payload"), builder.number(index))),
        )

    out = []
    for variant_index, (key, parts) in enumerate(LAYOUT):
        name = "layout_value_" + key
        out.append(
            builder.let(
                name,
                builder.call(
                    lower_use("layout_" + key),
                    builder.tuple(
                        *[
                            builder.module_builder.as_(builder.number(value), lower_use(type_name))
                            for value, type_name in parts
                        ]
                    ),
                ),
            )
        )
        for union in [builder.use(name), builder.call(lower_use("layout_id"), builder.use(name))]:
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
        builder.use("input"),
        "payload",
        None,
        builder.entry("nothing", builder.call(lower_use("variants_nothing"), builder.tuple())),
        builder.entry(
            "number",
            builder.call(
                lower_use("variants_number"),
                builder.module_builder.operator_add(builder.use("payload"), builder.number(1)),
            ),
        ),
        builder.entry(
            "pair",
            builder.call(
                lower_use("variants_pair"),
                builder.tuple(
                    builder.module_builder.field(builder.use("payload"), builder.number(1)),
                    builder.module_builder.field(builder.use("payload"), builder.number(0)),
                ),
            ),
        ),
    )


def _owned(builder, lower_use, check, mode):
    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                lower_use("pointer_cast"),
                builder.call(lower_use("count"), builder.tuple()),
                lower_use("type_pointer_i32"),
            ),
            builder.number(0),
        )

    def block_variant(constructor):
        return builder.call(lower_use(constructor), owned_block(builder, lower_use))

    def drop(union):
        return builder.call(builder.field(union, "drop"), builder.tuple())

    def eat_case(name):
        return builder.sequence(builder.let(name, builder.call(lower_use("eat_block"), builder.use("payload"))))

    def yield_of(binding):
        """`yield_at` the bound union `binding`."""
        return yield_at(builder.use(binding))

    def yield_at(place):
        """The payload of the union at `place` (holding a block) matched through its shared borrow and yielded out of
        the arm: a borrow of the place (`empty` traps)."""
        return builder.match_of(
            builder.module_builder.as_(place, lower_use("owned_union_ref")),
            "payload",
            None,
            builder.entry("block", builder.use("payload")),
            builder.entry(
                "empty", builder.call(builder.lower(builder.field(builder.use("llvm"), "trap")), builder.tuple())
            ),
        )

    def yielded(name, binding):
        """`yield_of(binding)` bound as `name`."""
        return builder.let(name, yield_of(binding))

    destroys = OWNED_DESTROYS
    out = owned_checks(builder, lower_use, check, "owned_union_block", "owned_union_empty", "block", "empty") + [
        # a bound value matched through a shared borrow in a function (`owned_union_tag`): read in place, nothing moves
        # or drops; the value drops with its scope
        builder.sequence(
            builder.let("tagged", block_variant("owned_union_block")),
            check(builder.equal(builder.call(lower_use("owned_union_tag"), builder.use("tagged")), builder.number(1))),
            check(builder.equal(cell(), builder.number(destroys))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 1))),
        # the payload yielded out of a match through a shared borrow is used after the match (`block_live`); nothing
        # moves or drops until the value's scope ends
        builder.sequence(
            builder.let("yielding", block_variant("owned_union_block")),
            yielded("yielded", "yielding"),
            check(builder.equal(builder.call(lower_use("block_live"), builder.use("yielded")), builder.number(1))),
            check(builder.equal(cell(), builder.number(destroys + 1))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 2))),
        # the yielded payload passed straight to a call
        builder.sequence(
            builder.let("passed", block_variant("owned_union_block")),
            check(builder.equal(builder.call(lower_use("block_live"), yield_of("passed")), builder.number(1))),
            check(builder.equal(cell(), builder.number(destroys + 2))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 3))),
        # the yielded payload put in a tuple literal, the tuple bound, its element used
        builder.sequence(
            builder.let("tupled", block_variant("owned_union_block")),
            builder.let(
                "yield_tuple",
                builder.tuple(yield_of("tupled"), builder.module_builder.as_(builder.number(1), lower_use("type_i32"))),
            ),
            check(
                builder.equal(
                    builder.call(
                        lower_use("block_live"),
                        builder.module_builder.field(builder.use("yield_tuple"), builder.number(0)),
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
                "block_tuple",
                builder.tuple(
                    block_variant("owned_union_block"),
                    builder.module_builder.as_(builder.number(1), lower_use("type_i32")),
                ),
            ),
            builder.let(
                "field_yielded", yield_at(builder.module_builder.field(builder.use("block_tuple"), builder.number(0)))
            ),
            check(
                builder.equal(builder.call(lower_use("block_live"), builder.use("field_yielded")), builder.number(1))
            ),
            check(
                builder.equal(
                    builder.call(
                        lower_use("block_live"),
                        yield_at(builder.module_builder.field(builder.use("block_tuple"), builder.number(0))),
                    ),
                    builder.number(1),
                )
            ),
            builder.let(
                "field_yield_tuple",
                builder.tuple(
                    yield_at(builder.module_builder.field(builder.use("block_tuple"), builder.number(0))),
                    builder.module_builder.as_(builder.number(1), lower_use("type_i32")),
                ),
            ),
            builder.let(
                "field_yield_element", builder.module_builder.field(builder.use("field_yield_tuple"), builder.number(0))
            ),
            check(
                builder.equal(
                    builder.call(lower_use("block_live"), builder.use("field_yield_element")), builder.number(1)
                )
            ),
            # used in a loop and past a branch that traps (the bindings fork and merge)
            builder.let("loop_index", builder.module_builder.as_(builder.number(0), lower_use("type_i32"))),
            builder.let("loop_sum", builder.module_builder.as_(builder.number(0), lower_use("type_i32"))),
            builder.module_builder.labeled(
                "uses",
                builder.foreach(
                    builder.lower(builder.field(builder.use("llvm"), "loop")),
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                builder.module_builder.operator_lt(builder.use("loop_index"), builder.number(3))
                            ),
                            builder.module_builder.return_label("uses"),
                        ),
                        builder.module_builder.set(
                            builder.use("loop_sum"),
                            builder.module_builder.operator_add(
                                builder.use("loop_sum"),
                                builder.call(lower_use("block_live"), builder.use("field_yield_element")),
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("loop_sum"), builder.number(0)),
                            builder.call(builder.lower(builder.field(builder.use("llvm"), "trap")), builder.tuple()),
                        ),
                        builder.module_builder.set(
                            builder.use("loop_index"),
                            builder.module_builder.operator_add(builder.use("loop_index"), builder.number(1)),
                        ),
                    ),
                ),
            ),
            check(builder.equal(builder.use("loop_sum"), builder.number(3))),
            # after a plain value in a tuple
            builder.let(
                "after_plain_tuple",
                builder.tuple(
                    builder.module_builder.as_(builder.number(1), lower_use("type_i32")),
                    yield_at(builder.module_builder.field(builder.use("block_tuple"), builder.number(0))),
                ),
            ),
            builder.let(
                "after_plain_element", builder.module_builder.field(builder.use("after_plain_tuple"), builder.number(1))
            ),
            check(
                builder.equal(
                    builder.call(lower_use("block_live"), builder.use("after_plain_element")), builder.number(1)
                )
            ),
            check(builder.equal(cell(), builder.number(destroys + 4))),
        ),
        check(builder.equal(cell(), builder.number(destroys + 5))),
    ]
    if mode == APP:
        return out

    def moved_by_match(binding):
        return builder.match_of(
            builder.use(binding),
            "payload",
            None,
            builder.entry("block", eat_case("eaten")),
            builder.entry("empty", builder.sequence()),
        )

    bad = {
        ERROR_DROP_BORROWED: [
            builder.let("union_borrow", builder.module_builder.as_(builder.use("owned"), lower_use("owned_union_ref"))),
            drop(builder.use("owned")),
            builder.let("result_value", builder.call(lower_use("owned_union_tag"), builder.use("union_borrow"))),
        ],
        ERROR_DROP_USE: [
            drop(builder.use("owned")),
            builder.let(
                "result_value",
                builder.match_of(
                    builder.use("owned"),
                    "payload",
                    None,
                    builder.entry("block", builder.module_builder.as_(builder.number(1), lower_use("type_i32"))),
                    builder.entry("empty", builder.module_builder.as_(builder.number(0), lower_use("type_i32"))),
                ),
            ),
        ],
        ERROR_IF_MOVED: [
            builder.if_only(builder.equal(cell(), builder.number(0)), builder.sequence(moved_by_match("owned")))
        ],
        ERROR_TAKE_MOVED: [
            moved_by_match("owned"),
            builder.let("result_value", builder.call(lower_use("eat_own"), builder.use("owned"))),
        ],
        ERROR_BORROW_MOVED: [
            moved_by_match("owned"),
            builder.let("result_value", builder.call(lower_use("owned_union_tag"), builder.use("owned"))),
        ],
        ERROR_YIELD_DROP: [
            yielded("yielded_payload", "owned"),
            drop(builder.use("owned")),
            builder.let("result_value", builder.call(lower_use("block_live"), builder.use("yielded_payload"))),
        ],
        ERROR_YIELD_MOVE: [
            yielded("yielded_payload", "owned"),
            builder.let("eaten_union", builder.call(lower_use("eat_own"), builder.use("owned"))),
            builder.let("result_value", builder.call(lower_use("block_live"), builder.use("yielded_payload"))),
        ],
        ERROR_CAST_MOVE: [
            builder.let(
                "result_value",
                builder.call(
                    lower_use("owned_union_mut_eat"),
                    builder.tuple(
                        builder.module_builder.as_(builder.use("owned"), lower_use("owned_union_mut")),
                        builder.call(builder.field(builder.use("owned"), "move"), builder.tuple()),
                    ),
                ),
            ),
        ],
    }[mode]
    return out + [builder.sequence(builder.let("owned", block_variant("owned_union_block")), *bad)]


def _union(builder, top, bind, names, payloads):
    """Declares and implements the union `bind` of `names` (a tuple) with `payloads` ((name, type expression)
    pairs): binds `<bind>_t` (the type) and `<bind>_<name>` (each constructor)."""
    top.append(
        builder.let(
            bind + "_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"), builder.tuple(*[builder.string(name) for name in names])
            ),
        )
    )
    top.append(
        builder.let(
            bind,
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    builder.entry("union", builder.field(builder.use(bind + "_declaration"), "raw")),
                    builder.entry(
                        "payloads", builder.record(*[builder.entry(name, type_) for name, type_ in payloads])
                    ),
                ),
            ),
        )
    )
    top.append(builder.let(bind + "_type", builder.field(builder.use(bind), "type")))
    for name in names:
        top.append(
            builder.let(
                bind + "_" + name,
                builder.call_method(builder.field(builder.use(bind), "make"), "get", builder.string(name)),
            )
        )


def _union_lets(builder, top, library):
    """Binds the union type `variants_type` of `{nothing: unit, number: i32, pair: (i32, i32)}` and its constructors
    `variants_nothing`, `variants_number`, `variants_pair`."""
    top.append(
        builder.let(
            "pair_type",
            builder.call(
                builder.field(builder.use(library), "tuple"),
                builder.tuple(builder.use("type_i32"), builder.use("type_i32")),
            ),
        )
    )
    _union(
        builder,
        top,
        "variants",
        ("nothing", "number", "pair"),
        [
            ("nothing", builder.field(builder.use(library), "unit")),
            ("number", builder.use("type_i32")),
            ("pair", builder.use("pair_type")),
        ],
    )
    # the layout union `layout_type` and `layout_id`, its identity function
    for type_name in ["i64", "f64"]:
        top.append(builder.let("layout_" + type_name, builder.field(builder.use(library), type_name)))
    payloads = []
    for key, parts in LAYOUT:
        top.append(
            builder.let(
                "layout_" + key + "_type",
                builder.call(
                    builder.field(builder.use(library), "tuple"),
                    builder.tuple(*[builder.use(type_name) for _, type_name in parts]),
                ),
            )
        )
        payloads.append((key, builder.use("layout_" + key + "_type")))
    _union(builder, top, "layout", tuple(key for key, _ in LAYOUT), payloads)
    top.append(
        typed_function_dependency(
            builder,
            builder.use(library),
            "layout_id",
            ["input"],
            ["layout_type"],
            "layout_type",
            builder.sequence(builder.return_(builder.use("input"))),
        )
    )


def _owned_union_lets(builder, top, library):
    """Top-level statements: the union of an owned block or nothing (from the lowered block type: a type made
    dynamically, so `implement` takes its host-dynamic twin), its constructors and consumers (`eat_lets`); a union over
    an llvm array (a type with no zero: the storage holds a payload whole, so a payload needs none)."""
    _union(
        builder,
        top,
        "owned_union",
        ("empty", "block"),
        [("empty", builder.field(builder.use(library), "unit")), ("block", builder.use("block_type"))],
    )
    eat_lets(builder, top, library, "owned_union_type")
    array_type = builder.call(
        builder.field(builder.use(library), "array"),
        builder.record(builder.entry("element", builder.use("type_i32")), builder.entry("count", builder.number(2))),
    )
    _union(builder, top, "array_union", ("array",), [("array", array_type)])
    top.append(builder.let("owned_union_ref", builder.field(builder.use("owned_union"), "ref")))
    top.append(builder.let("owned_union_mut", builder.field(builder.use("owned_union"), "mut")))
    top.append(builder.let("block_ref", builder.field(builder.use("block"), "ref")))
    # 1 for a block taken by shared borrow (a use of the borrow)
    top.append(
        typed_function_dependency(
            builder,
            builder.use(library),
            "block_live",
            ["block_borrow"],
            ["block_ref"],
            "type_i32",
            builder.sequence(
                builder.return_(builder.module_builder.as_(builder.number(1), builder.lower(builder.use("type_i32"))))
            ),
        )
    )
    # a union taken by mutable borrow beside one taken whole (which drops at the end): 1
    top.append(
        typed_function_dependency(
            builder,
            builder.use(library),
            "owned_union_mut_eat",
            ["borrowed", "whole"],
            ["owned_union_mut", "owned_union_type"],
            "type_i32",
            builder.sequence(
                builder.return_(builder.module_builder.as_(builder.number(1), builder.lower(builder.use("type_i32"))))
            ),
        )
    )
    # the tag of a union taken by shared borrow: 1 for the block, 0 for nothing
    top.append(
        typed_function_dependency(
            builder,
            builder.use(library),
            "owned_union_tag",
            ["shared"],
            ["owned_union_ref"],
            "type_i32",
            builder.sequence(
                builder.match_of(
                    builder.use("shared"),
                    "payload",
                    None,
                    builder.entry(
                        "block",
                        builder.return_(
                            builder.module_builder.as_(builder.number(1), builder.lower(builder.use("type_i32")))
                        ),
                    ),
                    builder.entry(
                        "empty",
                        builder.return_(
                            builder.module_builder.as_(builder.number(0), builder.lower(builder.use("type_i32")))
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
        ("bump", "input", "variants_type", _bump_body),
        _checks,
        lambda inner_builder, lo, check: _owned(inner_builder, lo, check, mode),
    )
