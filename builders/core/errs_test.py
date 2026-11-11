"""errs-test.atz / errs-test-err-leave.atz: errs.atz on the dynamic target, checked as the module compiles (a failed
check panics, failing the build).

- `add` gathers the errors of failures only: two failures and a success leave two errors in the collector; a
  result with several errors adds all of them; results kept in a list add the same way.
- `leave` over a collector holding nothing passes.

The err module `leave`s a collector holding a failure, which must fail to compile."""

from ..eco_mb import p

ERR_LEAVE = "err_leave"


def _box(e):
    return e.mb.types_int_box()


def _collector(e):
    return e.call(e.fld(e.v("errs"), "collector"), e.tup())


def _add(e, c, res):
    return e.call(e.fld(e.v("errs"), "add"), e.tup(e.v(c), res))


def _expect_len(e, c, count):
    return e.if_only(
        e.not_(e.eq(e.fld(e.v(c), "len"), e.int_of(count))),
        e.mb.panic(e.s("errs-test: expected " + str(count) + " errors in " + c)),
    )


def module(e, mode=None):
    x = [
        e.let("errs", e.import_local("errs", "errs.atz")),
        e.let("l", e.call(e.eval_builtin("expr_loc"), e.stage(e.n(0)))),
    ]

    def err(message):
        return e.eresult_err(_box(e), e.v("l"), e.s(message))

    def ok(value):
        return e.eresult_ok(_box(e), e.mb.as_(e.mb.as_(e.n(value), e.mb.types_int()), _box(e)))

    if mode == ERR_LEAVE:
        x += [
            e.let("c", _collector(e)),
            _add(e, "c", err("seven")),
            e.call(e.fld(e.v("errs"), "leave"), e.v("c")),
        ]
        return x
    assert mode is None, mode
    x += [
        e.let("c1", _collector(e)),
        _add(e, "c1", err("one")),
        _add(e, "c1", ok(3)),
        _add(e, "c1", err("two")),
        _expect_len(e, "c1", 2),
        e.let("c2", _collector(e)),
        e.let("many", e.list_new(e.mb.builtin("types", "expr_err"))),
        *[
            e.match_of(
                err(m),
                "__x",
                None,
                p("ok", e.seq()),
                p("errs", e.foreach(e.v("__x"), "__e", e.push(e.v("many"), e.v("__e")))),
            )
            for m in ("three", "four")
        ],
        _add(e, "c2", e.eresult_errs(_box(e), e.v("many"))),
        e.let("rs", e.list_new(e.call(e.mb.types_eresult(), _box(e)), err("five"), ok(1))),
        e.foreach(e.v("rs"), "r", _add(e, "c2", e.v("r"))),
        _expect_len(e, "c2", 3),
        e.let("c0", _collector(e)),
        _add(e, "c0", ok(1)),
        e.call(e.fld(e.v("errs"), "leave"), e.v("c0")),
    ]
    return x
