"""local-test.atz: an llvm app over the public memory surface checking that borrows come only from owned values: a
plain value lent by reference is made owned first (`destructor.local(T)`, an owned type whose destroy does nothing)
and gets the owned binding's tracking. The exit status is the number of failed checks:
- an owned local i32 assigned through a local mutable borrow of it, then in a function taking a mutable borrow of it
  (`seti`), read through a shared borrow in a function (`geti`), and assigned a plain value computed from its own
  (an owned local reads as a copy of its value and takes a plain value of its under);
- an owned local record {n, k}: a field assigned in a function taking a mutable borrow of the record (`setn`), the
  field itself lent to `seti` (a borrow reached from the owned root), and read in a function taking a shared borrow
  (`getn`).

ERR_MODES each build one use that must fail to compile. Over an owned local: `twice` lends it to both mutable parameters
of one call (`pair`), `outlive` moves it out (its binding ends) while a mutable borrow of it is still used. Over plain
values (no owned type: a plain value never converts to a borrow type): `plain_mut` and `plain_ref` borrow a plain local
mutably and shared, `plain_record` lends a plain record to `setn`, `plain_field` a plain record's field to `seti`, and
`plain_param` a plain parameter to `seti`. Its builder is not one of registry.py's `SYS_IMPORTERS`.
"""

from ..llvm.app import fails_check, func, llvm_setup, main_func
from ..eco_mb import entry
from ..root_mode import APP, root_mode_finish

ERR_MODES = ["twice", "outlive", "plain_mut", "plain_ref", "plain_record", "plain_field", "plain_param"]


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "fn"),
        builder.record(entry("params", builder.tuple(*parameters)), entry("ret", result)),
    )


def module(builder, mode=APP):
    error = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor.atz")))
    top.append(builder.let("t_void", builder.field(builder.use("llvm"), "void")))
    top.append(
        builder.let(
            "rec_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("n", builder.use("t_i32")), entry("k", builder.use("t_i32"))),
            ),
        )
    )
    for name, of in [("i32_l", "t_i32"), ("rec_l", "rec_t")]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of))))
        top.append(builder.let(name + "_own", builder.field(builder.use(name), "own")))
    for name, of in [
        ("i32_mut", ("mut_type", "t_i32")),
        ("i32_ref", ("ref_type", "t_i32")),
        ("rec_mut", ("mut_type", "rec_t")),
        ("rec_ref", ("ref_type", "rec_t")),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lt"), of[0]), builder.use(of[1]))))
    top.append(
        builder.let(
            "seti_fn_t", _function_type(builder, [builder.use("i32_mut"), builder.use("t_i32")], builder.use("t_void"))
        )
    )
    top.append(builder.let("geti_fn_t", _function_type(builder, [builder.use("i32_ref")], builder.use("t_i32"))))
    top.append(
        builder.let(
            "setn_fn_t", _function_type(builder, [builder.use("rec_mut"), builder.use("t_i32")], builder.use("t_void"))
        )
    )
    top.append(builder.let("getn_fn_t", _function_type(builder, [builder.use("rec_ref")], builder.use("t_i32"))))
    top.append(
        builder.let(
            "pair_fn_t",
            _function_type(builder, [builder.use("i32_mut"), builder.use("i32_mut")], builder.use("t_void")),
        )
    )
    top.append(builder.let("i32_fn_t", _function_type(builder, [builder.use("t_i32")], builder.use("t_i32"))))
    top.append(builder.let("main_fn_t", _function_type(builder, [], builder.use("t_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    def record_value(first, second):
        return builder.record(entry("n", i32(first)), entry("k", i32(second)))

    def plain(name, parameters, function_type, *statements):
        top.append(func(builder, "llvm", "ll", name, parameters, function_type, builder.sequence(*statements)))

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    plain("seti", ["m", "n"], "seti_fn_t", builder.module_builder.set(builder.use("m"), builder.use("n")))
    plain(
        "geti",
        ["m"],
        "geti_fn_t",
        builder.return_(builder.module_builder.operator_add(builder.use("m"), builder.number(0))),
    )
    plain(
        "setn",
        ["m", "n"],
        "setn_fn_t",
        builder.module_builder.set(builder.field(builder.use("m"), "n"), builder.use("n")),
    )
    plain("getn", ["m"], "getn_fn_t", builder.return_(builder.field(builder.use("m"), "n")))
    plain(
        "pair",
        ["a", "b"],
        "pair_fn_t",
        builder.module_builder.set(
            builder.use("a"), builder.module_builder.operator_add(builder.use("a"), builder.number(1))
        ),
        builder.module_builder.set(
            builder.use("b"), builder.module_builder.operator_add(builder.use("b"), builder.number(1))
        ),
    )
    if error is None:
        check = fails_check(builder)
        checks = [
            builder.let("fails", i32(0)),
            builder.sequence(
                builder.let("x", builder.module_builder.as_(i32(1), lower_use("i32_l_own"))),
                builder.sequence(
                    builder.let("xm", builder.module_builder.as_(builder.use("x"), lower_use("i32_mut"))),
                    builder.module_builder.set(builder.use("xm"), i32(2)),
                ),
                check(builder.equal(builder.use("x"), builder.number(2))),
                plain_call("seti", builder.use("x"), i32(7)),
                check(builder.equal(builder.use("x"), builder.number(7))),
                check(builder.equal(plain_call("geti", builder.use("x")), builder.number(7))),
                builder.module_builder.set(
                    builder.use("x"), builder.module_builder.operator_add(builder.use("x"), builder.number(2))
                ),
                check(builder.equal(builder.use("x"), builder.number(9))),
            ),
            builder.sequence(
                builder.let(
                    "r",
                    builder.module_builder.as_(
                        builder.module_builder.as_(record_value(1, 9), lower_use("rec_t")), lower_use("rec_l_own")
                    ),
                ),
                plain_call("setn", builder.use("r"), i32(5)),
                check(builder.equal(builder.field(builder.use("r"), "n"), builder.number(5))),
                plain_call("seti", builder.field(builder.use("r"), "k"), i32(3)),
                check(builder.equal(builder.field(builder.use("r"), "k"), builder.number(3))),
                check(builder.equal(plain_call("getn", builder.use("r")), builder.number(5))),
            ),
            builder.return_(builder.use("fails")),
        ]
    else:
        bodies = {
            "twice": [
                builder.let("x", builder.module_builder.as_(builder.use("n"), lower_use("i32_l_own"))),
                plain_call("pair", builder.use("x"), builder.use("x")),
            ],
            "outlive": [
                builder.let("x", builder.module_builder.as_(builder.use("n"), lower_use("i32_l_own"))),
                builder.let("m", builder.module_builder.as_(builder.use("x"), lower_use("i32_mut"))),
                builder.let("z", builder.call(builder.field(builder.use("x"), "move"), builder.tuple())),
                plain_call("seti", builder.use("m"), i32(2)),
            ],
            "plain_mut": [
                builder.let("q", builder.module_builder.operator_add(builder.use("n"), builder.number(0))),
                builder.let("qm", builder.module_builder.as_(builder.use("q"), lower_use("i32_mut"))),
                builder.module_builder.set(builder.use("qm"), i32(2)),
            ],
            "plain_ref": [
                builder.let("q", builder.module_builder.operator_add(builder.use("n"), builder.number(0))),
                builder.let("qr", builder.module_builder.as_(builder.use("q"), lower_use("i32_ref"))),
                builder.module_builder.set(builder.use("n"), builder.use("qr")),
            ],
            "plain_record": [
                builder.let("s", builder.module_builder.as_(record_value(1, 2), lower_use("rec_t"))),
                plain_call("setn", builder.use("s"), i32(5)),
            ],
            "plain_field": [
                builder.let("s", builder.module_builder.as_(record_value(1, 2), lower_use("rec_t"))),
                plain_call("seti", builder.field(builder.use("s"), "n"), i32(5)),
            ],
            "plain_param": [plain_call("seti", builder.use("n"), i32(5))],
        }
        plain("bad", ["n"], "i32_fn_t", *bodies[error], builder.return_(builder.use("n")))
        checks = [builder.return_(plain_call("bad", i32(1)))]
    top.append(main_func(builder, "ll", "main_fn_t", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
