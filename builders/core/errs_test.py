"""errs-test.atz / errs-test-err-throw.atz: errs.atz on the dynamic target, checked as the module compiles (a failed
check panics, failing the build).

- `add` gathers the errors of failures only: two failures and a success leave two errors in the collector; a
  result with several errors adds all of them; results kept in a list add the same way.

The err module throws, from its top level, a collector holding a failure, which must fail the build."""

ERROR_THROW = "err_throw"


def _box(builder):
    return builder.module_builder.types_int_box()


def _collector(builder):
    return builder.call(builder.field(builder.use("errs"), "collector"), builder.tuple())


def _add(builder, collector, result):
    return builder.call(builder.field(builder.use("errs"), "add"), builder.tuple(builder.use(collector), result))


def _expect_length(builder, collector, count):
    return builder.if_only(
        builder.not_(builder.equal(builder.field(builder.use(collector), "len"), builder.int_of(count))),
        builder.module_builder.panic(builder.string("errs-test: expected " + str(count) + " errors in " + collector)),
    )


def module(builder, mode=None):
    top = [
        builder.let("errs", builder.import_local("errs", "errs.atz")),
        builder.let("l", builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.number(0)))),
    ]

    def error(message):
        return builder.eresult_error(_box(builder), builder.use("l"), builder.string(message))

    def ok(value):
        return builder.eresult_ok(
            _box(builder),
            builder.module_builder.as_(
                builder.module_builder.as_(builder.number(value), builder.module_builder.types_int()), _box(builder)
            ),
        )

    if mode == ERROR_THROW:
        # Module-level code throws the collected errors: its top level declares them.
        top += [
            builder.let("c", _collector(builder)),
            _add(builder, "c", error("seven")),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("c"), "len"), builder.int_of(0))),
                builder.module_builder.throw_(builder.use("c")),
            ),
        ]
        return top
    assert mode is None, mode
    top += [
        builder.let("c1", _collector(builder)),
        _add(builder, "c1", error("one")),
        _add(builder, "c1", ok(3)),
        _add(builder, "c1", error("two")),
        _expect_length(builder, "c1", 2),
        builder.let("c2", _collector(builder)),
        builder.let("many", builder.list_new(builder.module_builder.builtin("types", "expr_err"))),
        *[
            builder.match_eresult(
                error(message),
                "__x",
                builder.sequence(),
                builder.foreach(builder.use("__x"), "__e", builder.push(builder.use("many"), builder.use("__e"))),
            )
            for message in ("three", "four")
        ],
        _add(builder, "c2", builder.eresult_errors(_box(builder), builder.use("many"))),
        builder.let(
            "rs",
            builder.list_new(builder.call(builder.module_builder.types_eresult(), _box(builder)), error("five"), ok(1)),
        ),
        builder.foreach(builder.use("rs"), "r", _add(builder, "c2", builder.use("r"))),
        _expect_length(builder, "c2", 3),
    ]
    return top
