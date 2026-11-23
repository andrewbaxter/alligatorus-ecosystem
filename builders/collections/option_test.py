"""option-test.atz: an llvm app exercising option-llvm.atz over the target's tuple values: options made
by `some`, `none` and `of`, read with `match` (with and without a fallback), passed to and returned from a function,
assigned through their binding and returned through a labeled block; an option over a tuple element (its `none`
holds the tuple's zero); an option over an option (`none`, `some(none)` and `some(some(v))` are distinct); and an
option over an owned block (destructor.atz, a destroy counting into a cell): a consumed temporary's payload is
destroyed with the case binding, a bound option destroys its payload at its scope's end, `.move()` consumes, an
unmatched option destroys its payload when dropped or assigned over, a match without `.move()` reads the payload in
place, `.drop()` destroys it now, and branches that move the payload out (by a match, or taking the value whole) and
drop the value destroy it once either way. The app exits with the number of failed checks."""

from .. import target_mb as tm
from ..memory.counted import owned_block

from ..root_mode import APP, root_mode_finish
from ..llvm.app import (
    func,
    typed_func_dep,
    llvm_check,
    llvm_fail_text,
    llvm_fails_body,
    llvm_setup,
    main_func,
)

CHECKS = 36


def _checks(builder, lower_use, check, decrement):
    """The checks over `dec`, the function mapping `some(v)` to `some(v - 1)` and `none` to `none`."""

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("t_i32"))

    def value_of(option):
        """The payload of `opt`, or -1 for none (an exhaustive match)."""
        return builder.match_of(
            option, "v", None, builder.entry("some", builder.use("v")), builder.entry("none", i32(-1))
        )

    def value_or(option, default):
        """The payload of `opt`, or `dflt` from the fallback arm."""
        return builder.match_of(option, "v", i32(default), builder.entry("some", builder.use("v")))

    def some(value):
        return builder.call(lower_use("some"), value)

    none = builder.call(lower_use("none"), builder.tuple())
    return [
        builder.let("a", some(builder.number(10))),
        check(builder.equal(value_of(builder.use("a")), builder.number(10))),
        builder.let("b", none),
        check(builder.equal(value_of(builder.use("b")), builder.number(-1))),
        check(builder.equal(value_or(builder.use("b"), -2), builder.number(-2))),
        builder.let("c", builder.call(decrement, builder.use("a"))),
        check(builder.equal(value_of(builder.use("c")), builder.number(9))),
        check(builder.equal(value_or(builder.call(decrement, builder.use("b")), -3), builder.number(-3))),
        builder.module_builder.set(builder.use("a"), some(builder.number(7))),
        check(builder.equal(value_of(builder.use("a")), builder.number(7))),
        check(builder.equal(value_of(builder.call(lower_use("of"), builder.tuple(i32(1), i32(3)))), builder.number(3))),
        builder.let(
            "w",
            builder.module_builder.labeled(
                "w",
                builder.sequence(
                    builder.module_builder.return_to("w", builder.call(decrement, some(builder.number(20))))
                ),
            ),
        ),
        check(builder.equal(value_of(builder.use("w")), builder.number(19))),
        # An option over a pair: `none` carries the pair's zero; `some` the pair.
        builder.let("p0", builder.call(lower_use("none2"), builder.tuple())),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("p0"),
                    "v",
                    i32(-5),
                    builder.entry("some", builder.module_builder.field(builder.use("v"), builder.number(1))),
                ),
                builder.number(-5),
            )
        ),
        builder.let("p1", builder.call(lower_use("some2"), builder.tuple(i32(3), i32(4)))),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("p1"),
                    "v",
                    i32(-5),
                    builder.entry("some", builder.module_builder.field(builder.use("v"), builder.number(1))),
                ),
                builder.number(4),
            )
        ),
        # An option over an option: none, some(none) and some(some(v)) are three distinct values.
        builder.let("q0", builder.call(lower_use("none3"), builder.tuple())),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("q0"), "v", i32(-7), builder.entry("some", value_or(builder.use("v"), -8))
                ),
                builder.number(-7),
            )
        ),
        builder.let("q1", builder.call(lower_use("some3"), none)),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("q1"), "v", i32(-7), builder.entry("some", value_or(builder.use("v"), -8))
                ),
                builder.number(-8),
            )
        ),
        builder.let("q2", builder.call(lower_use("some3"), some(builder.number(5)))),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("q2"), "v", i32(-7), builder.entry("some", value_or(builder.use("v"), -8))
                ),
                builder.number(5),
            )
        ),
    ]


def _decrement_body(builder, lower_use):
    """dec(p) -> some(v - 1) for some(v), none for none."""
    return builder.match_of(
        builder.use("p"),
        "v",
        None,
        builder.entry(
            "some",
            builder.call(lower_use("some"), builder.module_builder.operator_sub(builder.use("v"), builder.number(1))),
        ),
        builder.entry("none", builder.call(lower_use("none"), builder.tuple())),
    )


def owned_checks(builder, lower_use, check, make, empty, make_key, empty_key):
    """The checks over a type of an owned block or nothing (its constructors bound as `mk` and `empty`, read with
    `match` arms `mk_key` and `empty_key`), counting destroys in the cell."""

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("t_i32"))

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder, lower_use("ptr_cast"), builder.call(lower_use("count"), builder.tuple()), lower_use("t_pi32")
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
        return builder.match_of(option, "x", None, builder.entry(make_key, i32(1)), builder.entry(empty_key, i32(0)))

    def drop(option):
        return builder.call(builder.field(option, "drop"), builder.tuple())

    def eat(function, value):
        return builder.call(function, value)

    def both_ways(destroys_before, test):
        """Checks running `test(c)` (a scope destroying one payload) under a runtime condition `c` true, then
        false (`n` destroys before): one destroy each, in the scope."""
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
        builder.sequence(builder.let("o", owned_some(block())), check(builder.equal(cell(), builder.number(1)))),
        check(builder.equal(cell(), builder.number(2))),
        # matching a bound value moves its payload into the case binding (the default move): destroyed once, in the
        # match; the binding then holds nothing
        builder.sequence(
            builder.let("o2", owned_some(block())),
            check(builder.equal(tag_of(builder.use("o2")), builder.number(1))),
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
            builder.let("o3", owned_some(block())),
            builder.module_builder.set(builder.use("o3"), owned_none()),
            check(builder.equal(cell(), builder.number(5))),
        ),
        check(builder.equal(cell(), builder.number(5))),
        # a bound value bound to another (the default move): destroyed once, with the binding it moved into
        builder.sequence(
            builder.let("o4", owned_some(block())),
            builder.let("o5", builder.use("o4")),
            check(builder.equal(cell(), builder.number(5))),
        ),
        check(builder.equal(cell(), builder.number(6))),
        # `.drop()` destroys the payload now; the binding then holds nothing
        builder.sequence(
            builder.let("o6", owned_some(block())),
            drop(builder.use("o6")),
            check(builder.equal(cell(), builder.number(7))),
        ),
        check(builder.equal(cell(), builder.number(7))),
        # a branch moving the payload out by a match (into `eat_blk`), the other dropping the value: destroyed once
        # either way (the empty variant is pending nothing in both)
        *both_ways(
            7,
            lambda condition: builder.sequence(
                builder.let("o7", owned_some(block())),
                builder.if_else(
                    condition,
                    builder.match_of(
                        builder.use("o7"),
                        "x",
                        None,
                        builder.entry(
                            make_key, builder.sequence(builder.let("r7", eat(lower_use("eat_blk"), builder.use("x"))))
                        ),
                        builder.entry(empty_key, builder.sequence()),
                    ),
                    builder.sequence(drop(builder.use("o7"))),
                ),
            ),
        ),
        # a branch taking the value whole (into `eat_own`), the other dropping it: destroyed once either way
        *both_ways(
            9,
            lambda condition: builder.sequence(
                builder.let("o8", owned_some(block())),
                builder.if_else(
                    condition,
                    builder.sequence(builder.let("r8", eat(lower_use("eat_own"), builder.use("o8")))),
                    builder.sequence(drop(builder.use("o8"))),
                ),
            ),
        ),
    ]


OWNED_DESTROYS = 11


def _destroy_lets(builder, top, library, count_argument):
    """Setup statements: the destroy-count cell (a zeroed block) and the counting destroy dependency over `t_pv`."""
    top.append(builder.let("t_pi32", builder.call(builder.field(library, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(library, "ptr_cast")))
    top.append(
        builder.let(
            "destroy_fn_t",
            builder.call(
                builder.field(library, "fn"),
                builder.record(
                    builder.entry("params", builder.tuple(builder.use("t_pv"))),
                    builder.entry("ret", builder.use("t_void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "alloc_dep"),
                builder.record(builder.entry("name", builder.string("destroy_count")), count_argument),
            ),
        )
    )

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder,
                builder.lower(builder.use("ptr_cast")),
                builder.call(builder.lower(builder.use("count")), builder.tuple()),
                builder.lower(builder.use("t_pi32")),
            ),
            builder.number(0),
        )

    top.append(
        builder.let(
            "destroy",
            builder.call(
                builder.field(library, "func_dep"),
                builder.record(
                    builder.entry("name", builder.string("destroy")),
                    builder.entry("params", builder.tuple(builder.string("p"))),
                    builder.entry("ty", builder.use("destroy_fn_t")),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    cell(), builder.module_builder.operator_add(cell(), builder.number(1))
                                ),
                                builder.call(builder.field(builder.lower(builder.use("c")), "free"), builder.use("p")),
                            )
                        ),
                    ),
                ),
            ),
        )
    )


def _block_type_lets(builder, top):
    """Statements one stage above the top: the owned block type over the lifted destroy dependency."""
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own"]:
        top.append(builder.let("blk_" + member, builder.field(builder.use("blk"), member)))


def eat_lets(builder, top, library, owned_type):
    """Top-level statements: the functions `eat_blk` and `eat_own` taking an owned block and a value of the owned
    type binding `own_t` (destroyed at their end); both return 0."""
    for name, parameter_type in [("eat_blk", "blk_type"), ("eat_own", owned_type)]:
        top.append(
            typed_func_dep(
                builder,
                builder.use(library),
                name,
                ["v"],
                [parameter_type],
                "t_i32",
                builder.sequence(
                    builder.return_(builder.module_builder.as_(builder.number(0), builder.lower(builder.use("t_i32"))))
                ),
            )
        )


def _owned_option_lets(builder, top, library):
    """Top-level statements: the option type of owned blocks (from the lowered block type), its constructors and its
    consumers (`eat_lets`)."""
    top.append(builder.let("ob", builder.call(builder.field(builder.use("option"), "type"), builder.use("blk_type"))))
    top.append(builder.let("ob_t", builder.field(builder.use("ob"), "type")))
    top.append(builder.let("osome", builder.field(builder.use("ob"), "some")))
    top.append(builder.let("onone", builder.field(builder.use("ob"), "none")))
    eat_lets(builder, top, library, "ob_t")


def _option_lets(builder, top, library):
    """Binds the option type and constructors for i32 (`opt_t`, `some`, `none`, `of`) and for the pair (i32, i32)
    (`opt2_t`, `some2`, `none2`), `lib` the target module's binding name."""
    top.append(builder.let("o", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_i32"))))
    top.append(builder.let("opt_t", builder.field(builder.use("o"), "type")))
    for kind in ["some", "none", "of"]:
        top.append(builder.let(kind, builder.field(builder.use("o"), kind)))
    top.append(
        builder.let(
            "pair_t",
            builder.call(
                builder.field(builder.use(library), "tuple"), builder.tuple(builder.use("t_i32"), builder.use("t_i32"))
            ),
        )
    )
    top.append(builder.let("o2", builder.call(builder.field(builder.use("option"), "type"), builder.use("pair_t"))))
    top.append(builder.let("opt2_t", builder.field(builder.use("o2"), "type")))
    for kind in ["some", "none"]:
        top.append(builder.let(kind + "2", builder.field(builder.use("o2"), kind)))
    top.append(builder.let("o3", builder.call(builder.field(builder.use("option"), "type"), builder.use("opt_t"))))
    top.append(builder.let("opt3_t", builder.field(builder.use("o3"), "type")))
    for kind in ["some", "none"]:
        top.append(builder.let(kind + "3", builder.field(builder.use("o3"), kind)))


def llvm_app(builder, library, lets, owned_lets, function, checks, owned):
    """The llvm app over the library `lib` ((binding, file)): `lets(e, top, "llvm")` binds the plain types,
    `owned_lets(e, top, "llvm")` the owned ones (after the block type), `fn` is (name, param, type binding) the test
    function mapping the type to itself with the body `fn[3](e, lo)`, `checks(e, lo, check, f)` and `owned(e, lo,
    check)` the check statements (the owned ones over counted.py's blocks)."""
    top = []
    llvm_setup(builder, top)
    top.append(builder.let(library[0], builder.import_local(library[0], library[1])))
    top.append(builder.let("t_void", builder.field(builder.use("llvm"), "void")))
    top.append(builder.let("t_pv", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.use("t_void"))))
    lets(builder, top, "llvm")
    _destroy_lets(builder, top, builder.use("llvm"), builder.entry("ty", builder.use("t_i32")))
    name, parameter, type_name, body_of = function
    for function_type_name, parameter_names, result in [
        ("main_fn_t", [], "t_i32"),
        (name + "_fn_t", [type_name], type_name),
    ]:
        top.append(
            builder.let(
                function_type_name,
                builder.call(
                    builder.field(builder.use("llvm"), "fn"),
                    builder.record(
                        builder.entry(
                            "params",
                            builder.tuple(*[builder.use(parameter_name) for parameter_name in parameter_names]),
                        ),
                        builder.entry("ret", builder.use(result)),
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
    top.append(func(builder, "llvm", "ll", name, [parameter], name + "_fn_t", body_of(builder, lower_use)))

    body = llvm_fails_body(
        builder,
        [
            builder.sequence(*checks(builder, lower_use, check, lower_use(name))),
            builder.sequence(*owned(builder, lower_use, check)),
        ],
        lower_use,
    )
    top.append(main_func(builder, "ll", "main_fn_t", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top


def _owned(builder, lower_use, check):
    return owned_checks(builder, lower_use, check, "osome", "onone", "some", "none")


def _lets(builder, top, library):
    _option_lets(builder, top, library)


def _owned_lets(builder, top, library):
    _owned_option_lets(builder, top, library)


def app_module(builder, library, lets, owned_lets, function, checks, owned):
    """The app module over the library `lib` (its binding name; its file is `<lib>-llvm.atz`): `llvm_app` over the
    rest."""
    return llvm_app(builder, (library, library + "-llvm.atz"), lets, owned_lets, function, checks, owned)


def module(builder):
    return app_module(
        builder,
        "option",
        _lets,
        _owned_lets,
        ("dec", "p", "opt_t", _decrement_body),
        _checks,
        _owned,
    )
