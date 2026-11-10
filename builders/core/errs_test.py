"""errs-test.atz / errs-test-err-set.atz / errs-test-err-leave.atz: errs.atz on the dynamic target, checked as the module compiles (a failed
check panics, failing the build).

- Two failures and a success wrapped with one collector: the success reads as its value, and reading a failure
  throws both failures' errors.
- An unread failure: `end` throws its errors.
- Only successes: `end` passes and the value reads.
- A field of a wrapped `list(int)` reads the list's field; of a wrapped failure it throws.
- Results kept in a list (a loop's): `add` each, then `end` throws all the failures' errors.

The err modules assign a wrapped result, and `leave` a collector holding a failure; both must fail to compile."""

from ..eco_mb import p

ERR_SET = "err_set"
ERR_LEAVE = "err_leave"


def _int(e):
    return e.mb.types_int()


def _box(e):
    return e.mb.types_int_box()


def _n(e, v):
    return e.mb.as_(e.n(v), _int(e))


def _okb(e, value):
    """The success of an int `value`, boxed."""
    return e.eresult_ok(_box(e), e.mb.as_(value, _box(e)))


def _errs_t(e):
    return e.list_type(e.mb.builtin("types", "expr_err"))


def _wrap(e, c, res):
    return e.call(e.fld(e.v("errs"), "wrap"), e.tup(e.v(c), res))


def _end(e, c):
    return e.call(e.fld(e.v("errs"), "end"), e.v(c))


def _fail(e, message):
    return e.mb.panic(e.s("errs-test: " + message))


def _try(e, result_type, *stmts):
    """`stmts` (ending with the `ok` value's return) in a try whose catch turns the thrown errors into the `errs`
    of `result_type`."""
    return e.mb.try_catch_finally(
        e.seq(*stmts),
        ("__x", _errs_t(e), e.eresult_errs(result_type, e.v("__x"))),
        None,
    )


def _expect_errs(e, res, count):
    """Statement: `res` failed with `count` errors."""
    return e.match_of(
        res,
        "__v",
        None,
        p("ok", _fail(e, "expected a failure")),
        p(
            "errs",
            e.if_only(
                e.not_(e.eq(e.fld(e.v("__v"), "len"), e.int_of(count))),
                _fail(e, "expected " + str(count) + " errors"),
            ),
        ),
    )


def _expect_ok(e, res, value):
    return e.match_of(
        res,
        "__v",
        None,
        p(
            "ok",
            e.if_only(e.not_(e.eq(e.mb.as_(e.v("__v"), _int(e)), _n(e, value))), _fail(e, "wrong value")),
        ),
        p("errs", _fail(e, "expected a success")),
    )


def module(e, mode=None):
    x = [
        e.let("errs", e.import_local("errs", "errs.atz")),
        e.let("l", e.call(e.eval_builtin("expr_loc"), e.stage(e.n(0)))),
    ]

    def err(message):
        return e.eresult_err(_box(e), e.v("l"), e.s(message))

    def ok(value):
        return e.eresult_ok(_box(e), e.mb.as_(_n(e, value), _box(e)))

    if mode == ERR_SET:
        x += [
            e.let("c", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
            e.let("w", _wrap(e, "c", ok(1))),
            e.mb.set(e.v("w"), _wrap(e, "c", ok(2))),
        ]
        return x
    if mode == ERR_LEAVE:
        x += [
            e.let("c", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
            e.call(e.fld(e.v("errs"), "add"), e.tup(e.v("c"), err("seven"))),
            e.call(e.fld(e.v("errs"), "leave"), e.v("c")),
        ]
        return x
    assert mode is None, mode
    # `leave` over an empty collector passes.
    x += [
        e.let("c0", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
        e.call(e.fld(e.v("errs"), "add"), e.tup(e.v("c0"), ok(1))),
        e.call(e.fld(e.v("errs"), "leave"), e.v("c0")),
    ]

    # Two failures and a success: the success reads; reading a failure throws both failures' errors.
    x += [
        e.let("c1", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
        e.let(
            "r1",
            _try(
                e,
                _box(e),
                e.let("a", _wrap(e, "c1", err("one"))),
                e.let("b", _wrap(e, "c1", ok(3))),
                e.let("z", _wrap(e, "c1", err("two"))),
                e.let("n", e.mb.as_(e.v("b"), _int(e))),
                e.ret(_okb(e, e.mb.operator_add(e.mb.as_(e.v("a"), _int(e)), e.v("n")))),
            ),
        ),
        _expect_errs(e, e.v("r1"), 2),
    ]
    # An unread failure: `end` throws it.
    x += [
        e.let("c2", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
        e.let(
            "r2",
            _try(
                e,
                _box(e),
                e.let("a2", _wrap(e, "c2", err("three"))),
                _end(e, "c2"),
                e.ret(ok(0)),
            ),
        ),
        _expect_errs(e, e.v("r2"), 1),
    ]
    # Only successes: `end` passes and the value reads.
    x += [
        e.let("c3", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
        e.let(
            "r3",
            _try(
                e,
                _box(e),
                e.let("a3", _wrap(e, "c3", ok(5))),
                e.let("b3", _wrap(e, "c3", ok(6))),
                _end(e, "c3"),
                e.ret(_okb(e, e.mb.operator_add(e.mb.as_(e.v("a3"), _int(e)), e.mb.as_(e.v("b3"), _int(e))))),
            ),
        ),
        _expect_ok(e, e.v("r3"), 11),
    ]
    # A field through the wrapper: a list's `len`, and a failed list's field throwing.
    li = e.list_type(_int(e))
    x += [
        e.let("c4", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
        e.let(
            "r4",
            _try(
                e,
                _box(e),
                e.let("lw", _wrap(e, "c4", e.eresult_ok(li, e.list_new(_int(e), _n(e, 7), _n(e, 8))))),
                e.ret(_okb(e, e.mb.as_(e.fld(e.v("lw"), "len"), _int(e)))),
            ),
        ),
        _expect_ok(e, e.v("r4"), 2),
        e.let("c5", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
        e.let(
            "r5",
            _try(
                e,
                _box(e),
                e.let("lf", _wrap(e, "c5", e.eresult_err(li, e.v("l"), e.s("four")))),
                e.ret(_okb(e, e.mb.as_(e.fld(e.v("lf"), "len"), _int(e)))),
            ),
        ),
        _expect_errs(e, e.v("r5"), 1),
    ]
    # Results in a list: `add` each, `end` throws the failures' errors together.
    eb = e.call(e.mb.types_eresult(), _box(e))
    x += [
        e.let("c6", e.call(e.fld(e.v("errs"), "collector"), e.tup())),
        e.let("rs", e.list_new(eb, err("five"), ok(1), err("six"))),
        e.let(
            "r6",
            _try(
                e,
                _box(e),
                e.foreach(e.v("rs"), "r", e.call(e.fld(e.v("errs"), "add"), e.tup(e.v("c6"), e.v("r")))),
                _end(e, "c6"),
                e.ret(ok(0)),
            ),
        ),
        _expect_errs(e, e.v("r6"), 2),
    ]
    return x
