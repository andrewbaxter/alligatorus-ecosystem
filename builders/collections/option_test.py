"""option-test-wasm.atz / option-test.atz: apps exercising option.atz over the targets' tuple values: options made
by `some`, `none` and `of`, read with `match` (with and without a fallback), passed to and returned from a function,
assigned through their binding and returned through a labeled block; an option over a tuple element (its `none`
holds the tuple's zero); an option over an option (`none`, `some(none)` and `some(some(v))` are distinct); and an
option over an owned block (destructor.atz, a destroy counting into a cell): a consumed temporary's payload is
destroyed with the case binding, a bound option destroys its payload at its scope's end, `.move()` consumes, an
unmatched option destroys its payload when dropped or assigned over, a match without `.move()` reads the payload in
place. The wasm app exits with the number of failed
checks; the llvm app prints `pass` or `fail` per check."""

from .. import target_mb as tm
from ..root_mode import APP, root_mode_finish
from ..apps import (
    func,
    llvm_check,
    llvm_puts,
    llvm_setup,
    fails_check,
    wasi_finish,
    wasi_proc_exit,
    wasi_setup,
)

WASM = "wasm"
LLVM = "llvm"
CHECKS = 24


def _checks(e, lo, check, dec):
    """The checks over `dec`, the function mapping `some(v)` to `some(v - 1)` and `none` to `none`."""

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def value_of(opt):
        """The payload of `opt`, or -1 for none (an exhaustive match)."""
        return e.match_of(opt, "v", None, e.p("some", e.v("v")), e.p("none", i32(-1)))

    def value_or(opt, dflt):
        """The payload of `opt`, or `dflt` from the fallback arm."""
        return e.match_of(opt, "v", i32(dflt), e.p("some", e.v("v")))

    def some(v):
        return e.call(lo("some"), v)

    none = e.call(lo("none"), e.tup())
    return [
        e.let("a", some(e.n(10))),
        check(e.eq(value_of(e.v("a")), e.n(10))),
        e.let("b", none),
        check(e.eq(value_of(e.v("b")), e.n(-1))),
        check(e.eq(value_or(e.v("b"), -2), e.n(-2))),
        e.let("c", e.call(dec, e.v("a"))),
        check(e.eq(value_of(e.v("c")), e.n(9))),
        check(e.eq(value_or(e.call(dec, e.v("b")), -3), e.n(-3))),
        e.mb.set(e.v("a"), some(e.n(7))),
        check(e.eq(value_of(e.v("a")), e.n(7))),
        check(e.eq(value_of(e.call(lo("of"), e.tup(i32(1), i32(3)))), e.n(3))),
        e.let(
            "w",
            e.mb.labeled("w", e.seq(e.mb.return_to("w", e.call(dec, some(e.n(20)))))),
        ),
        check(e.eq(value_of(e.v("w")), e.n(19))),
        # An option over a pair: `none` carries the pair's zero; `some` the pair.
        e.let("p0", e.call(lo("none2"), e.tup())),
        check(
            e.eq(
                e.match_of(
                    e.v("p0"), "v", i32(-5), e.p("some", e.mb.field(e.v("v"), e.n(1)))
                ),
                e.n(-5),
            )
        ),
        e.let("p1", e.call(lo("some2"), e.tup(i32(3), i32(4)))),
        check(
            e.eq(
                e.match_of(
                    e.v("p1"), "v", i32(-5), e.p("some", e.mb.field(e.v("v"), e.n(1)))
                ),
                e.n(4),
            )
        ),
        # An option over an option: none, some(none) and some(some(v)) are three distinct values.
        e.let("q0", e.call(lo("none3"), e.tup())),
        check(
            e.eq(
                e.match_of(
                    e.v("q0"), "v", i32(-7), e.p("some", value_or(e.v("v"), -8))
                ),
                e.n(-7),
            )
        ),
        e.let("q1", e.call(lo("some3"), none)),
        check(
            e.eq(
                e.match_of(
                    e.v("q1"), "v", i32(-7), e.p("some", value_or(e.v("v"), -8))
                ),
                e.n(-8),
            )
        ),
        e.let("q2", e.call(lo("some3"), some(e.n(5)))),
        check(
            e.eq(
                e.match_of(
                    e.v("q2"), "v", i32(-7), e.p("some", value_or(e.v("v"), -8))
                ),
                e.n(5),
            )
        ),
    ]


def _dec_body(e, lo):
    """dec(p) -> some(v - 1) for some(v), none for none."""
    return e.match_of(
        e.v("p"),
        "v",
        None,
        e.p("some", e.call(lo("some"), e.mb.operator_sub(e.v("v"), e.n(1)))),
        e.p("none", e.call(lo("none"), e.tup())),
    )


def owned_checks(e, lo, check, malloc, mk, empty, mk_key, empty_key):
    """The checks over a type of an owned block or nothing (its constructors bound as `mk` and `empty`, read with
    `match` arms `mk_key` and `empty_key`), counting destroys in the cell."""

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def cell():
        return e.mb.field(
            tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")),
            e.n(0),
        )

    def block():
        return e.mb.as_(malloc(), lo("blk_own"))

    def osome(v):
        return e.call(lo(mk), v)

    def onone():
        return e.call(lo(empty), e.tup())

    def tag_of(o):
        return e.match_of(o, "x", None, e.p(mk_key, i32(1)), e.p(empty_key, i32(0)))

    return [
        e.mb.set(cell(), e.n(0)),
        # a consumed temporary: the payload moves into the case binding and is destroyed with it
        check(e.eq(tag_of(osome(block())), e.n(1))),
        check(e.eq(cell(), e.n(1))),
        # a bound value destroys its payload at the end of its scope
        e.seq(e.let("o", osome(block())), check(e.eq(cell(), e.n(1)))),
        check(e.eq(cell(), e.n(2))),
        # `.move()` consumes the binding: destroyed once, in the match
        e.seq(
            e.let("o2", osome(block())),
            check(e.eq(tag_of(e.call(e.fld(e.v("o2"), "move"), e.tup())), e.n(1))),
            check(e.eq(cell(), e.n(3))),
        ),
        check(e.eq(cell(), e.n(3))),
        # unmatched temporaries: the empty variant holds nothing, the other destroys its payload
        onone(),
        osome(block()),
        check(e.eq(cell(), e.n(4))),
        check(e.eq(tag_of(onone()), e.n(0))),
        # assigning over a bound value destroys what it held
        e.seq(
            e.let("o3", osome(block())),
            e.mb.set(e.v("o3"), onone()),
            check(e.eq(cell(), e.n(5))),
        ),
        check(e.eq(cell(), e.n(5))),
        # read in place (no `.move()`): the payload is handed out as the raw block and stays held, destroyed at the
        # scope's end
        e.seq(
            e.let("o4", osome(block())),
            check(e.eq(tag_of(e.v("o4")), e.n(1))),
            check(e.eq(cell(), e.n(5))),
        ),
        check(e.eq(cell(), e.n(6))),
    ]


OPTION_NAMES = [
    "opt_t",
    "some",
    "none",
    "of",
    "opt2_t",
    "some2",
    "none2",
    "opt3_t",
    "some3",
    "none3",
]
OWNED_NAMES = ["t_pv", "t_pi32", "ptr_cast", "count", "blk_type", "blk_own"]


def _destroy_lets(e, top, lib, count_arg):
    """Setup statements: the destroy-count cell (a zeroed block) and the counting destroy dependency over `t_pv`."""
    top.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    top.append(
        e.let(
            "destroy_fn_t",
            e.call(
                e.fld(lib, "fn"),
                e.rec(e.p("params", e.tup(e.v("t_pv"))), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    top.append(
        e.let(
            "count",
            e.call(
                e.fld(lib, "alloc_dep"),
                e.rec(e.p("name", e.s("destroy_count")), count_arg),
            ),
        )
    )

    def cell():
        return e.mb.field(
            tm.conv(
                e,
                e.lower(e.v("ptr_cast")),
                e.call(e.lower(e.v("count")), e.tup()),
                e.lower(e.v("t_pi32")),
            ),
            e.n(0),
        )

    top.append(
        e.let(
            "destroy",
            e.call(
                e.fld(lib, "func_dep"),
                e.rec(
                    e.p("name", e.s("destroy")),
                    e.p("params", e.tup(e.s("p"))),
                    e.p("ty", e.v("destroy_fn_t")),
                    e.p(
                        "body",
                        e.stage(e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))),
                    ),
                ),
            ),
        )
    )


def _block_type_lets(e, top):
    """Statements one stage above the top: the owned block type over the lifted destroy dependency."""
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    e.p("under", e.v("t_pv")),
                    e.p(
                        "destroy", e.stage(e.call(e.lower(e.v("destroy")), e.v("self")))
                    ),
                ),
            ),
        )
    )
    for f in ["type", "own"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))


def _owned_option_lets(e, top):
    """Top-level statements: the option type of owned blocks (from the lowered block type) and its constructors."""
    top.append(e.let("ob", e.call(e.fld(e.v("option"), "type"), e.v("blk_type"))))
    top.append(e.let("ob_t", e.fld(e.v("ob"), "type")))
    top.append(e.let("osome", e.fld(e.v("ob"), "some")))
    top.append(e.let("onone", e.fld(e.v("ob"), "none")))


def _option_lets(e, top, lib):
    """Binds the option type and constructors for i32 (`opt_t`, `some`, `none`, `of`) and for the pair (i32, i32)
    (`opt2_t`, `some2`, `none2`), `lib` the target module's binding name."""
    top.append(e.let("o", e.call(e.fld(e.v("option"), "type"), e.v("t_i32"))))
    top.append(e.let("opt_t", e.fld(e.v("o"), "type")))
    for k in ["some", "none", "of"]:
        top.append(e.let(k, e.fld(e.v("o"), k)))
    top.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v(lib), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )
    top.append(e.let("o2", e.call(e.fld(e.v("option"), "type"), e.v("pair_t"))))
    top.append(e.let("opt2_t", e.fld(e.v("o2"), "type")))
    for k in ["some", "none"]:
        top.append(e.let(k + "2", e.fld(e.v("o2"), k)))
    top.append(e.let("o3", e.call(e.fld(e.v("option"), "type"), e.v("opt_t"))))
    top.append(e.let("opt3_t", e.fld(e.v("o3"), "type")))
    for k in ["some", "none"]:
        top.append(e.let(k + "3", e.fld(e.v("o3"), k)))


def wasm_app(e, lib, lets, owned_lets, fn, checks, owned):
    """The wasm app over the library `lib` ((binding, file)): `lets(e, top, "wasm")` binds the plain types,
    `owned_lets(e, top, "wasm")` the owned ones (after the block type), `fn` is (name, param, type binding) the test
    function mapping the type to itself with the body `fn[3](e, lo)`, `checks(e, lo, check, f)` and `owned(e, lo,
    check, malloc)` the check statements."""
    top = []
    wasi_setup(e, top)
    top.append(e.let(lib[0], e.import_local(lib[0], lib[1])))
    lets(e, top, "wasm")
    _destroy_lets(e, top, e.v("wasm"), e.p("size", e.n(4)))
    name, param, ty_name, body_ = fn
    top.append(
        e.let(
            name + "_fn_t",
            e.call(
                e.fld(e.v("wasm"), "fn"),
                e.rec(e.p("params", e.tup(e.v(ty_name))), e.p("ret", e.v(ty_name))),
            ),
        )
    )
    top.append(
        e.let(
            "start_fn_t",
            e.call(
                e.fld(e.v("wasm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    _block_type_lets(e, top)
    top.append(e.let("heap", e.import_local("heap", "wasm-alloc.atz")))
    owned_lets(e, top, "wasm")
    wasi_proc_exit(e, top)

    def lo(n):
        return e.lower(e.v(n))

    check = fails_check(e)
    top.append(func(e, "wasm", "m", name, [param], name + "_fn_t", body_(e, lo)))

    def malloc():
        return e.call(e.fld(lo("heap"), "malloc"), e.n(16))

    wasi_finish(
        e,
        top,
        lo,
        [e.seq(*checks(e, lo, check, lo(name))), e.seq(*owned(e, lo, check, malloc))],
    )
    return top


def llvm_app(e, lib, lets, owned_lets, fn, checks, owned):
    """The llvm app, as `wasm_app`."""
    top = []
    llvm_setup(e, top)
    top.append(e.let(lib[0], e.import_local(lib[0], lib[1])))
    top.append(e.let("t_void", e.fld(e.v("llvm"), "void")))
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_void"))))
    lets(e, top, "llvm")
    _destroy_lets(e, top, e.v("llvm"), e.p("ty", e.v("t_i32")))
    name, param, ty_name, body_ = fn
    for fname, params, ret in [
        ("main_fn_t", [], "t_i32"),
        (name + "_fn_t", [ty_name], ty_name),
    ]:
        top.append(
            e.let(
                fname,
                e.call(
                    e.fld(e.v("llvm"), "fn"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )
    _block_type_lets(e, top)
    owned_lets(e, top, "llvm")
    puts = llvm_puts(e, top)

    def lo(n):
        return e.lower(e.v(n))

    check = llvm_check(e, puts, lo)
    top.append(func(e, "llvm", "ll", name, [param], name + "_fn_t", body_(e, lo)))

    def malloc():
        return e.call(e.fld(lo("c"), "malloc"), e.n(16))

    body = e.seq(
        e.seq(*checks(e, lo, check, lo(name))),
        e.seq(*owned(e, lo, check, malloc)),
        e.ret(e.n(0)),
    )
    top.append(func(e, "llvm", "ll", "main", [], "main_fn_t", body, "export_fn"))
    top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
    return top


def _owned(e, lo, check, malloc):
    return owned_checks(e, lo, check, malloc, "osome", "onone", "some", "none")


def _lets(e, top, lib):
    _option_lets(e, top, lib)


def _owned_lets(e, top, lib):
    _owned_option_lets(e, top)


def app_module(e, kind, lib, lets, owned_lets, fn, checks, owned):
    """The app module of the target `kind` over the library `lib` (its binding name; its file is
    `<lib>-<kind>.atz`): `wasm_app`/`llvm_app` over the rest."""
    app = {WASM: wasm_app, LLVM: llvm_app}[kind]
    return app(e, (lib, lib + "-" + kind + ".atz"), lets, owned_lets, fn, checks, owned)


def module(e, kind):
    return app_module(
        e,
        kind,
        "option",
        _lets,
        _owned_lets,
        ("dec", "p", "opt_t", _dec_body),
        _checks,
        _owned,
    )
