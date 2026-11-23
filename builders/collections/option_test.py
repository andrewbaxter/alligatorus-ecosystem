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


def _checks(builder, lo, check, dec):
    """The checks over `dec`, the function mapping `some(v)` to `some(v - 1)` and `none` to `none`."""

    def i32(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i32"))

    def value_of(opt):
        """The payload of `opt`, or -1 for none (an exhaustive match)."""
        return builder.match_of(opt, "v", None, builder.entry("some", builder.use("v")), builder.entry("none", i32(-1)))

    def value_or(opt, dflt):
        """The payload of `opt`, or `dflt` from the fallback arm."""
        return builder.match_of(opt, "v", i32(dflt), builder.entry("some", builder.use("v")))

    def some(v):
        return builder.call(lo("some"), v)

    none = builder.call(lo("none"), builder.tuple())
    return [
        builder.let("a", some(builder.number(10))),
        check(builder.equal(value_of(builder.use("a")), builder.number(10))),
        builder.let("b", none),
        check(builder.equal(value_of(builder.use("b")), builder.number(-1))),
        check(builder.equal(value_or(builder.use("b"), -2), builder.number(-2))),
        builder.let("c", builder.call(dec, builder.use("a"))),
        check(builder.equal(value_of(builder.use("c")), builder.number(9))),
        check(builder.equal(value_or(builder.call(dec, builder.use("b")), -3), builder.number(-3))),
        builder.module_builder.set(builder.use("a"), some(builder.number(7))),
        check(builder.equal(value_of(builder.use("a")), builder.number(7))),
        check(builder.equal(value_of(builder.call(lo("of"), builder.tuple(i32(1), i32(3)))), builder.number(3))),
        builder.let(
            "w",
            builder.module_builder.labeled(
                "w",
                builder.sequence(builder.module_builder.return_to("w", builder.call(dec, some(builder.number(20))))),
            ),
        ),
        check(builder.equal(value_of(builder.use("w")), builder.number(19))),
        # An option over a pair: `none` carries the pair's zero; `some` the pair.
        builder.let("p0", builder.call(lo("none2"), builder.tuple())),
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
        builder.let("p1", builder.call(lo("some2"), builder.tuple(i32(3), i32(4)))),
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
        builder.let("q0", builder.call(lo("none3"), builder.tuple())),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("q0"), "v", i32(-7), builder.entry("some", value_or(builder.use("v"), -8))
                ),
                builder.number(-7),
            )
        ),
        builder.let("q1", builder.call(lo("some3"), none)),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("q1"), "v", i32(-7), builder.entry("some", value_or(builder.use("v"), -8))
                ),
                builder.number(-8),
            )
        ),
        builder.let("q2", builder.call(lo("some3"), some(builder.number(5)))),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("q2"), "v", i32(-7), builder.entry("some", value_or(builder.use("v"), -8))
                ),
                builder.number(5),
            )
        ),
    ]


def _dec_body(builder, lo):
    """dec(p) -> some(v - 1) for some(v), none for none."""
    return builder.match_of(
        builder.use("p"),
        "v",
        None,
        builder.entry(
            "some", builder.call(lo("some"), builder.module_builder.operator_sub(builder.use("v"), builder.number(1)))
        ),
        builder.entry("none", builder.call(lo("none"), builder.tuple())),
    )


def owned_checks(builder, lo, check, mk, empty, mk_key, empty_key):
    """The checks over a type of an owned block or nothing (its constructors bound as `mk` and `empty`, read with
    `match` arms `mk_key` and `empty_key`), counting destroys in the cell."""

    def i32(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i32"))

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(builder, lo("ptr_cast"), builder.call(lo("count"), builder.tuple()), lo("t_pi32")),
            builder.number(0),
        )

    def block():
        return owned_block(builder, lo)

    def osome(v):
        return builder.call(lo(mk), v)

    def onone():
        return builder.call(lo(empty), builder.tuple())

    def tag_of(o):
        return builder.match_of(o, "x", None, builder.entry(mk_key, i32(1)), builder.entry(empty_key, i32(0)))

    def drop(o):
        return builder.call(builder.field(o, "drop"), builder.tuple())

    def eat(f, v):
        return builder.call(f, v)

    def both_ways(n, test):
        """Checks running `test(c)` (a scope destroying one payload) under a runtime condition `c` true, then
        false (`n` destroys before): one destroy each, in the scope."""
        out = []
        for k, c in [
            (n + 1, builder.equal(cell(), builder.number(n))),
            (n + 2, builder.equal(cell(), builder.number(-1))),
        ]:
            out.append(builder.sequence(test(c), check(builder.equal(cell(), builder.number(k)))))
            out.append(check(builder.equal(cell(), builder.number(k))))
        return out

    return [
        builder.module_builder.set(cell(), builder.number(0)),
        # a consumed temporary: the payload moves into the case binding and is destroyed with it
        check(builder.equal(tag_of(osome(block())), builder.number(1))),
        check(builder.equal(cell(), builder.number(1))),
        # a bound value destroys its payload at the end of its scope
        builder.sequence(builder.let("o", osome(block())), check(builder.equal(cell(), builder.number(1)))),
        check(builder.equal(cell(), builder.number(2))),
        # matching a bound value moves its payload into the case binding (the default move): destroyed once, in the
        # match; the binding then holds nothing
        builder.sequence(
            builder.let("o2", osome(block())),
            check(builder.equal(tag_of(builder.use("o2")), builder.number(1))),
            check(builder.equal(cell(), builder.number(3))),
        ),
        check(builder.equal(cell(), builder.number(3))),
        # unmatched temporaries: the empty variant holds nothing, the other destroys its payload
        onone(),
        osome(block()),
        check(builder.equal(cell(), builder.number(4))),
        check(builder.equal(tag_of(onone()), builder.number(0))),
        # assigning over a bound value destroys what it held
        builder.sequence(
            builder.let("o3", osome(block())),
            builder.module_builder.set(builder.use("o3"), onone()),
            check(builder.equal(cell(), builder.number(5))),
        ),
        check(builder.equal(cell(), builder.number(5))),
        # a bound value bound to another (the default move): destroyed once, with the binding it moved into
        builder.sequence(
            builder.let("o4", osome(block())),
            builder.let("o5", builder.use("o4")),
            check(builder.equal(cell(), builder.number(5))),
        ),
        check(builder.equal(cell(), builder.number(6))),
        # `.drop()` destroys the payload now; the binding then holds nothing
        builder.sequence(
            builder.let("o6", osome(block())),
            drop(builder.use("o6")),
            check(builder.equal(cell(), builder.number(7))),
        ),
        check(builder.equal(cell(), builder.number(7))),
        # a branch moving the payload out by a match (into `eat_blk`), the other dropping the value: destroyed once
        # either way (the empty variant is pending nothing in both)
        *both_ways(
            7,
            lambda c: builder.sequence(
                builder.let("o7", osome(block())),
                builder.if_else(
                    c,
                    builder.match_of(
                        builder.use("o7"),
                        "x",
                        None,
                        builder.entry(
                            mk_key, builder.sequence(builder.let("r7", eat(lo("eat_blk"), builder.use("x"))))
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
            lambda c: builder.sequence(
                builder.let("o8", osome(block())),
                builder.if_else(
                    c,
                    builder.sequence(builder.let("r8", eat(lo("eat_own"), builder.use("o8")))),
                    builder.sequence(drop(builder.use("o8"))),
                ),
            ),
        ),
    ]


OWNED_DESTROYS = 11


def _destroy_lets(builder, top, lib, count_arg):
    """Setup statements: the destroy-count cell (a zeroed block) and the counting destroy dependency over `t_pv`."""
    top.append(builder.let("t_pi32", builder.call(builder.field(lib, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(lib, "ptr_cast")))
    top.append(
        builder.let(
            "destroy_fn_t",
            builder.call(
                builder.field(lib, "fn"),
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
                builder.field(lib, "alloc_dep"),
                builder.record(builder.entry("name", builder.string("destroy_count")), count_arg),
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
                builder.field(lib, "func_dep"),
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
    for f in ["type", "own"]:
        top.append(builder.let("blk_" + f, builder.field(builder.use("blk"), f)))


def eat_lets(builder, top, lib, own_t):
    """Top-level statements: the functions `eat_blk` and `eat_own` taking an owned block and a value of the owned
    type binding `own_t` (destroyed at their end); both return 0."""
    for name, param in [("eat_blk", "blk_type"), ("eat_own", own_t)]:
        top.append(
            typed_func_dep(
                builder,
                builder.use(lib),
                name,
                ["v"],
                [param],
                "t_i32",
                builder.sequence(
                    builder.return_(builder.module_builder.as_(builder.number(0), builder.lower(builder.use("t_i32"))))
                ),
            )
        )


def _owned_option_lets(builder, top, lib):
    """Top-level statements: the option type of owned blocks (from the lowered block type), its constructors and its
    consumers (`eat_lets`)."""
    top.append(builder.let("ob", builder.call(builder.field(builder.use("option"), "type"), builder.use("blk_type"))))
    top.append(builder.let("ob_t", builder.field(builder.use("ob"), "type")))
    top.append(builder.let("osome", builder.field(builder.use("ob"), "some")))
    top.append(builder.let("onone", builder.field(builder.use("ob"), "none")))
    eat_lets(builder, top, lib, "ob_t")


def _option_lets(builder, top, lib):
    """Binds the option type and constructors for i32 (`opt_t`, `some`, `none`, `of`) and for the pair (i32, i32)
    (`opt2_t`, `some2`, `none2`), `lib` the target module's binding name."""
    top.append(builder.let("o", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_i32"))))
    top.append(builder.let("opt_t", builder.field(builder.use("o"), "type")))
    for k in ["some", "none", "of"]:
        top.append(builder.let(k, builder.field(builder.use("o"), k)))
    top.append(
        builder.let(
            "pair_t",
            builder.call(
                builder.field(builder.use(lib), "tuple"), builder.tuple(builder.use("t_i32"), builder.use("t_i32"))
            ),
        )
    )
    top.append(builder.let("o2", builder.call(builder.field(builder.use("option"), "type"), builder.use("pair_t"))))
    top.append(builder.let("opt2_t", builder.field(builder.use("o2"), "type")))
    for k in ["some", "none"]:
        top.append(builder.let(k + "2", builder.field(builder.use("o2"), k)))
    top.append(builder.let("o3", builder.call(builder.field(builder.use("option"), "type"), builder.use("opt_t"))))
    top.append(builder.let("opt3_t", builder.field(builder.use("o3"), "type")))
    for k in ["some", "none"]:
        top.append(builder.let(k + "3", builder.field(builder.use("o3"), k)))


def llvm_app(builder, lib, lets, owned_lets, fn, checks, owned):
    """The llvm app over the library `lib` ((binding, file)): `lets(e, top, "llvm")` binds the plain types,
    `owned_lets(e, top, "llvm")` the owned ones (after the block type), `fn` is (name, param, type binding) the test
    function mapping the type to itself with the body `fn[3](e, lo)`, `checks(e, lo, check, f)` and `owned(e, lo,
    check)` the check statements (the owned ones over counted.py's blocks)."""
    top = []
    llvm_setup(builder, top)
    top.append(builder.let(lib[0], builder.import_local(lib[0], lib[1])))
    top.append(builder.let("t_void", builder.field(builder.use("llvm"), "void")))
    top.append(builder.let("t_pv", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.use("t_void"))))
    lets(builder, top, "llvm")
    _destroy_lets(builder, top, builder.use("llvm"), builder.entry("ty", builder.use("t_i32")))
    name, param, ty_name, body_ = fn
    for fname, params, ret in [
        ("main_fn_t", [], "t_i32"),
        (name + "_fn_t", [ty_name], ty_name),
    ]:
        top.append(
            builder.let(
                fname,
                builder.call(
                    builder.field(builder.use("llvm"), "fn"),
                    builder.record(
                        builder.entry("params", builder.tuple(*[builder.use(pn) for pn in params])),
                        builder.entry("ret", builder.use(ret)),
                    ),
                ),
            )
        )
    _block_type_lets(builder, top)
    owned_lets(builder, top, "llvm")
    printf = llvm_fail_text(builder, top)

    def lo(n):
        return builder.lower(builder.use(n))

    check = llvm_check(builder, printf, lo)
    top.append(func(builder, "llvm", "ll", name, [param], name + "_fn_t", body_(builder, lo)))

    body = llvm_fails_body(
        builder,
        [builder.sequence(*checks(builder, lo, check, lo(name))), builder.sequence(*owned(builder, lo, check))],
        lo,
    )
    top.append(main_func(builder, "ll", "main_fn_t", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top


def _owned(builder, lo, check):
    return owned_checks(builder, lo, check, "osome", "onone", "some", "none")


def _lets(builder, top, lib):
    _option_lets(builder, top, lib)


def _owned_lets(builder, top, lib):
    _owned_option_lets(builder, top, lib)


def app_module(builder, lib, lets, owned_lets, fn, checks, owned):
    """The app module over the library `lib` (its binding name; its file is `<lib>-llvm.atz`): `llvm_app` over the
    rest."""
    return llvm_app(builder, (lib, lib + "-llvm.atz"), lets, owned_lets, fn, checks, owned)


def module(builder):
    return app_module(
        builder,
        "option",
        _lets,
        _owned_lets,
        ("dec", "p", "opt_t", _dec_body),
        _checks,
        _owned,
    )
