"""option_test.atz: an llvm app exercising option_llvm.atz over the target's tuple values: options made
by `some`, `none` and `of`, read with `match` (with and without a fallback), passed to and returned from a function,
assigned through their binding and returned through a labeled block; an option over a tuple element (its `none`
holds the tuple's zero); an option over an option (`none`, `some(none)` and `some(some(payload))` are distinct); and an
option over an owned block (destructor.atz, a destroy counting into a cell): a consumed temporary's payload is
destroyed with the case binding, a bound option destroys its payload at its scope's end, `.move()` consumes, an
unmatched option destroys its payload when dropped or assigned over, a match without `.move()` reads the payload in
place, `.drop()` destroys it now, and branches that move the payload out (by a match, or taking the value whole) and
drop the value destroy it once either way. The app exits with the number of failed checks."""

from .. import target_builder
from ..memory.counted import owned_block

from ..root_mode import APP, root_mode_finish
from ..llvm.app import (
    module_function,
    typed_function_dependency,
    llvm_check,
    llvm_fail_text,
    llvm_fails_body,
    llvm_setup,
    main_function,
)

CHECKS = 36


def _checks(builder, lower_use, check, decrement):
    """The checks over `decrement`, the function mapping `some(payload)` to `some(payload - 1)` and `none` to `none`."""

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("type_i32"))

    def value_of(option):
        """The payload of `option`, or -1 for none (an exhaustive match)."""
        return builder.match_of(
            option, "payload", None, builder.entry("some", builder.use("payload")), builder.entry("none", i32(-1))
        )

    def value_or(option, default):
        """The payload of `option`, or `default` from the fallback arm."""
        return builder.match_of(option, "payload", i32(default), builder.entry("some", builder.use("payload")))

    def some(value):
        return builder.call(lower_use("some"), value)

    none = builder.call(lower_use("none"), builder.tuple())
    return [
        builder.let("some_value", some(builder.number(10))),
        check(builder.equal(value_of(builder.use("some_value")), builder.number(10))),
        builder.let("none_value", none),
        check(builder.equal(value_of(builder.use("none_value")), builder.number(-1))),
        check(builder.equal(value_or(builder.use("none_value"), -2), builder.number(-2))),
        builder.let("decremented", builder.call(decrement, builder.use("some_value"))),
        check(builder.equal(value_of(builder.use("decremented")), builder.number(9))),
        check(builder.equal(value_or(builder.call(decrement, builder.use("none_value")), -3), builder.number(-3))),
        builder.module_builder.set(builder.use("some_value"), some(builder.number(7))),
        check(builder.equal(value_of(builder.use("some_value")), builder.number(7))),
        check(builder.equal(value_of(builder.call(lower_use("of"), builder.tuple(i32(1), i32(3)))), builder.number(3))),
        builder.let(
            "labeled",
            builder.module_builder.labeled(
                "labeled",
                builder.sequence(
                    builder.module_builder.return_to("labeled", builder.call(decrement, some(builder.number(20))))
                ),
            ),
        ),
        check(builder.equal(value_of(builder.use("labeled")), builder.number(19))),
        # An option over a pair: `none` carries the pair's zero; `some` the pair.
        builder.let("pair_none", builder.call(lower_use("none_of_pair"), builder.tuple())),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("pair_none"),
                    "payload",
                    i32(-5),
                    builder.entry("some", builder.module_builder.field(builder.use("payload"), builder.number(1))),
                ),
                builder.number(-5),
            )
        ),
        builder.let("pair_some", builder.call(lower_use("some_of_pair"), builder.tuple(i32(3), i32(4)))),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("pair_some"),
                    "payload",
                    i32(-5),
                    builder.entry("some", builder.module_builder.field(builder.use("payload"), builder.number(1))),
                ),
                builder.number(4),
            )
        ),
        # An option over an option: none, some(none) and some(some(v)) are three distinct values.
        builder.let("nested_none", builder.call(lower_use("none_of_option"), builder.tuple())),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("nested_none"),
                    "payload",
                    i32(-7),
                    builder.entry("some", value_or(builder.use("payload"), -8)),
                ),
                builder.number(-7),
            )
        ),
        builder.let("nested_some_none", builder.call(lower_use("some_of_option"), none)),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("nested_some_none"),
                    "payload",
                    i32(-7),
                    builder.entry("some", value_or(builder.use("payload"), -8)),
                ),
                builder.number(-8),
            )
        ),
        builder.let("nested_some_some", builder.call(lower_use("some_of_option"), some(builder.number(5)))),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("nested_some_some"),
                    "payload",
                    i32(-7),
                    builder.entry("some", value_or(builder.use("payload"), -8)),
                ),
                builder.number(5),
            )
        ),
    ]


def _decrement_body(builder, lower_use):
    """decrement(input) -> some(payload - 1) for some(payload), none for none."""
    return builder.match_of(
        builder.use("input"),
        "payload",
        None,
        builder.entry(
            "some",
            builder.call(
                lower_use("some"), builder.module_builder.operator_sub(builder.use("payload"), builder.number(1))
            ),
        ),
        builder.entry("none", builder.call(lower_use("none"), builder.tuple())),
    )


def owned_checks(builder, lower_use, check, make, empty, make_key, empty_key):
    """The checks over a type of an owned block or nothing (its constructors bound as `make` and `empty`, read with
    `match` arms `make_key` and `empty_key`), counting destroys in the cell."""

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("type_i32"))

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

    def block():
        return owned_block(builder, lower_use)

    def owned_some(value):
        return builder.call(lower_use(make), value)

    def owned_none():
        return builder.call(lower_use(empty), builder.tuple())

    def tag_of(option):
        return builder.match_of(
            option, "payload", None, builder.entry(make_key, i32(1)), builder.entry(empty_key, i32(0))
        )

    def drop(option):
        return builder.call(builder.field(option, "drop"), builder.tuple())

    def eat(function, value):
        return builder.call(function, value)

    def both_ways(destroys_before, test):
        """Checks running `test(condition)` (a scope destroying one payload) under a dynamic condition `condition` true,
        then false (`destroys_before` destroys before): one destroy each, in the scope."""
        out = []
        for expected, condition in [
            (destroys_before + 1, builder.equal(cell(), builder.number(destroys_before))),
            (destroys_before + 2, builder.equal(cell(), builder.number(-1))),
        ]:
            out.append(builder.sequence(test(condition), check(builder.equal(cell(), builder.number(expected)))))
            out.append(check(builder.equal(cell(), builder.number(expected))))
        return out

    return [
        builder.module_builder.set(cell(), builder.number(0)),
        # a consumed temporary: the payload moves into the case binding and is destroyed with it
        check(builder.equal(tag_of(owned_some(block())), builder.number(1))),
        check(builder.equal(cell(), builder.number(1))),
        # a bound value destroys its payload at the end of its scope
        builder.sequence(builder.let("bound", owned_some(block())), check(builder.equal(cell(), builder.number(1)))),
        check(builder.equal(cell(), builder.number(2))),
        # matching a bound value moves its payload into the case binding (the default move): destroyed once, in the
        # match; the binding then holds nothing
        builder.sequence(
            builder.let("matched", owned_some(block())),
            check(builder.equal(tag_of(builder.use("matched")), builder.number(1))),
            check(builder.equal(cell(), builder.number(3))),
        ),
        check(builder.equal(cell(), builder.number(3))),
        # unmatched temporaries: the empty variant holds nothing, the other destroys its payload
        owned_none(),
        owned_some(block()),
        check(builder.equal(cell(), builder.number(4))),
        check(builder.equal(tag_of(owned_none()), builder.number(0))),
        # assigning over a bound value destroys what it held
        builder.sequence(
            builder.let("assigned", owned_some(block())),
            builder.module_builder.set(builder.use("assigned"), owned_none()),
            check(builder.equal(cell(), builder.number(5))),
        ),
        check(builder.equal(cell(), builder.number(5))),
        # a bound value bound to another (the default move): destroyed once, with the binding it moved into
        builder.sequence(
            builder.let("moved_from", owned_some(block())),
            builder.let("moved_to", builder.use("moved_from")),
            check(builder.equal(cell(), builder.number(5))),
        ),
        check(builder.equal(cell(), builder.number(6))),
        # `.drop()` destroys the payload now; the binding then holds nothing
        builder.sequence(
            builder.let("dropped", owned_some(block())),
            drop(builder.use("dropped")),
            check(builder.equal(cell(), builder.number(7))),
        ),
        check(builder.equal(cell(), builder.number(7))),
        # a branch moving the payload out by a match (into `eat_blk`), the other dropping the value: destroyed once
        # either way (the empty variant is pending nothing in both)
        *both_ways(
            7,
            lambda condition: builder.sequence(
                builder.let("branch_matched", owned_some(block())),
                builder.if_else(
                    condition,
                    builder.match_of(
                        builder.use("branch_matched"),
                        "payload",
                        None,
                        builder.entry(
                            make_key,
                            builder.sequence(
                                builder.let("eaten_payload", eat(lower_use("eat_block"), builder.use("payload")))
                            ),
                        ),
                        builder.entry(empty_key, builder.sequence()),
                    ),
                    builder.sequence(drop(builder.use("branch_matched"))),
                ),
            ),
        ),
        # a branch taking the value whole (into `eat_own`), the other dropping it: destroyed once either way
        *both_ways(
            9,
            lambda condition: builder.sequence(
                builder.let("branch_taken", owned_some(block())),
                builder.if_else(
                    condition,
                    builder.sequence(
                        builder.let("eaten_whole", eat(lower_use("eat_own"), builder.use("branch_taken")))
                    ),
                    builder.sequence(drop(builder.use("branch_taken"))),
                ),
            ),
        ),
    ]


OWNED_DESTROYS = 11


def _destroy_lets(builder, top, library, count_argument):
    """Setup statements: the destroy-count cell (a zeroed block) and the counting destroy dependency over
    `type_pointer_void`."""
    top.append(
        builder.let("type_pointer_i32", builder.call(builder.field(library, "pointer"), builder.use("type_i32")))
    )
    top.append(builder.let("pointer_cast", builder.field(library, "pointer_cast")))
    top.append(
        builder.let(
            "destroy_function_type",
            builder.call(
                builder.field(library, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple(builder.use("type_pointer_void"))),
                    builder.entry("return_type", builder.use("type_void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "allocation_dependency"),
                builder.record(builder.entry("name", builder.string("destroy_count")), count_argument),
            ),
        )
    )

    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                builder.lower(builder.use("pointer_cast")),
                builder.call(builder.lower(builder.use("count")), builder.tuple()),
                builder.lower(builder.use("type_pointer_i32")),
            ),
            builder.number(0),
        )

    top.append(
        builder.let(
            "destroy",
            builder.call(
                builder.field(library, "function_dependency"),
                builder.record(
                    builder.entry("name", builder.string("destroy")),
                    builder.entry("parameters", builder.tuple(builder.string("pointer"))),
                    builder.entry("type", builder.use("destroy_function_type")),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    cell(), builder.module_builder.operator_add(cell(), builder.number(1))
                                ),
                                builder.call(
                                    builder.field(builder.lower(builder.use("libc")), "free"), builder.use("pointer")
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )


def _block_type_lets(builder, top):
    """Statements one stage above the top: the owned block type over the lifted destroy dependency."""
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own"]:
        top.append(builder.let("block_" + member, builder.field(builder.use("block"), member)))


def eat_lets(builder, top, library, owned_type):
    """Top-level statements: the functions `eat_blk` and `eat_own` taking an owned block and a value of the owned
    type binding `owned_type` (destroyed at their end); both return 0."""
    for name, parameter_type in [("eat_block", "block_type"), ("eat_own", owned_type)]:
        top.append(
            typed_function_dependency(
                builder,
                builder.use(library),
                name,
                ["eaten"],
                [parameter_type],
                "type_i32",
                builder.sequence(
                    builder.return_(
                        builder.module_builder.as_(builder.number(0), builder.lower(builder.use("type_i32")))
                    )
                ),
            )
        )


def _owned_option_lets(builder, top, library):
    """Top-level statements: the option type of owned blocks (from the lowered block type), its constructors and its
    consumers (`eat_lets`)."""
    top.append(
        builder.let(
            "block_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("block_type"))
        )
    )
    top.append(builder.let("block_option_type", builder.field(builder.use("block_option"), "type")))
    top.append(builder.let("block_some", builder.field(builder.use("block_option"), "some")))
    top.append(builder.let("block_none", builder.field(builder.use("block_option"), "none")))
    eat_lets(builder, top, library, "block_option_type")


def _option_lets(builder, top, library):
    """Binds the option type and constructors for i32 (`option_type`, `some`, `none`, `of`) and for the pair (i32, i32)
    (`pair_option_type`, `some_of_pair`, `none_of_pair`), `library` the target module's binding name."""
    top.append(
        builder.let("int_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("type_i32")))
    )
    top.append(builder.let("option_type", builder.field(builder.use("int_option"), "type")))
    for kind in ["some", "none", "of"]:
        top.append(builder.let(kind, builder.field(builder.use("int_option"), kind)))
    top.append(
        builder.let(
            "pair_type",
            builder.call(
                builder.field(builder.use(library), "tuple"),
                builder.tuple(builder.use("type_i32"), builder.use("type_i32")),
            ),
        )
    )
    top.append(
        builder.let("pair_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("pair_type")))
    )
    top.append(builder.let("pair_option_type", builder.field(builder.use("pair_option"), "type")))
    for kind in ["some", "none"]:
        top.append(builder.let(kind + "_of_pair", builder.field(builder.use("pair_option"), kind)))
    top.append(
        builder.let(
            "nested_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("option_type"))
        )
    )
    top.append(builder.let("nested_option_type", builder.field(builder.use("nested_option"), "type")))
    for kind in ["some", "none"]:
        top.append(builder.let(kind + "_of_option", builder.field(builder.use("nested_option"), kind)))


def llvm_app(builder, library, lets, owned_lets, function, checks, owned):
    """The llvm app over the library `library` ((binding, file)): `lets(builder, top, "llvm")` binds the plain types,
    `owned_lets(builder, top, "llvm")` the owned ones (after the block type), `function` is (name, parameter, type
    binding) the test function mapping the type to itself with the body `function[3](builder, lower_use)`,
    `checks(builder, lower_use, check, function)` and `owned(builder, lower_use, check)` the check statements (the owned
    ones over counted.py's blocks).
    """
    top = []
    llvm_setup(builder, top)
    top.append(builder.let(library[0], builder.import_local(library[0], library[1])))
    top.append(builder.let("type_void", builder.field(builder.use("llvm"), "void")))
    top.append(
        builder.let(
            "type_pointer_void", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_void"))
        )
    )
    lets(builder, top, "llvm")
    _destroy_lets(builder, top, builder.use("llvm"), builder.entry("type", builder.use("type_i32")))
    name, parameter, type_name, body_of = function
    for function_type_name, parameter_names, result in [
        ("main_function_type", [], "type_i32"),
        (name + "_function_type", [type_name], type_name),
    ]:
        top.append(
            builder.let(
                function_type_name,
                builder.call(
                    builder.field(builder.use("llvm"), "function"),
                    builder.record(
                        builder.entry(
                            "parameters",
                            builder.tuple(*[builder.use(parameter_name) for parameter_name in parameter_names]),
                        ),
                        builder.entry("return_type", builder.use(result)),
                    ),
                ),
            )
        )
    _block_type_lets(builder, top)
    owned_lets(builder, top, "llvm")
    printf = llvm_fail_text(builder, top)

    def lower_use(name):
        return builder.lower(builder.use(name))

    check = llvm_check(builder, printf, lower_use)
    top.append(
        module_function(
            builder, "llvm", "llvm_module", name, [parameter], name + "_function_type", body_of(builder, lower_use)
        )
    )

    body = llvm_fails_body(
        builder,
        [
            builder.sequence(*checks(builder, lower_use, check, lower_use(name))),
            builder.sequence(*owned(builder, lower_use, check)),
        ],
        lower_use,
    )
    top.append(main_function(builder, "llvm_module", "main_function_type", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top


def _owned(builder, lower_use, check):
    return owned_checks(builder, lower_use, check, "block_some", "block_none", "some", "none")


def _lets(builder, top, library):
    _option_lets(builder, top, library)


def _owned_lets(builder, top, library):
    _owned_option_lets(builder, top, library)


def app_module(builder, library, lets, owned_lets, function, checks, owned):
    """The app module over the library `library` (its binding name; its file is `<library>_llvm.atz`): `llvm_app` over
    the rest."""
    return llvm_app(builder, (library, library + "_llvm.atz"), lets, owned_lets, function, checks, owned)


def module(builder):
    return app_module(
        builder,
        "option",
        _lets,
        _owned_lets,
        ("decrement", "input", "option_type", _decrement_body),
        _checks,
        _owned,
    )
