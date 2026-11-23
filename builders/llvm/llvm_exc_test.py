"""llvm-exc-test.atz: an app checking exceptions on the llvm target (exc.py): a function declared to throw
(`llvm.fn_throws`) throwing with `llvm.throw`, caught by its caller in a valued `try`; a `finally` on the normal and
the exceptional path; an owned value (destructor.atz) dropped while the exception unwinds through a frame that does
not catch; a callee's exception converted to the caller's wider exception type on its way up; a void throwing
function and a rethrow from a catch; exceptions that drop (an owned block counted into `drops`, a union whose
`Part` payload owns a byte vec): swallowed, caught and read (matched by move), through a caller of the same exception
type, rethrown from a catch, through a `finally` and a frame's owned token, thrown straight to the try's own catch
(the heap balance check of the test platform catches a leak, a double drop crashes); the exit status is the number of
failed checks.

`err_thrown_use`: an owned block thrown (moved into the exception) and caught, then moved again: a build failure.
"""

from .. import target_mb as tm
from .app import fails_check, func, llvm_setup
from ..root_mode import APP, root_mode_finish


def module(builder, mode=APP):
    error_mode = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("t_i64", builder.field(builder.use("llvm"), "i64")))
    top.append(builder.let("t_void", builder.field(builder.use("llvm"), "void")))
    for name, parameter_types, result_type, throws in [
        ("check_fn_t", ["t_i32"], "t_i32", "t_i32"),
        ("wide_fn_t", ["t_i32"], "t_i64", "t_i64"),
        ("vcheck_fn_t", ["t_i32"], "t_void", "t_i32"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "fn_throws"),
                    builder.record(
                        builder.entry(
                            "params",
                            builder.tuple(*[builder.use(parameter_name) for parameter_name in parameter_types]),
                        ),
                        builder.entry("ret", builder.use(result_type)),
                        builder.entry("throws", builder.use(throws)),
                    ),
                ),
            )
        )
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    def throw(value):
        return builder.call(lower_field("llvm", "throw"), value)

    def try_(body_, name, exception_type, catch_body, finally_=None):
        return builder.module_builder.try_catch_finally(body_, (name, exception_type, catch_body), finally_)

    value = builder.use("n")
    # check(n): n, or throws n when n is over 2.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "check",
            ["n"],
            "check_fn_t",
            builder.sequence(
                builder.if_only(builder.module_builder.operator_gt(value, builder.number(2)), throw(value)),
                builder.return_(value),
            ),
        )
    )
    # An owned i32 token whose destroy counts into `drops`.
    top.append(
        builder.let(
            "drops",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("drops")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )

    def drops():
        return tm.pointer_at(builder, builder.call(lower_use("drops"), builder.tuple()), builder.number(0))

    def finally_runs():
        return tm.pointer_at(builder, builder.call(lower_use("fins"), builder.tuple()), builder.number(0))

    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "token_types",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_i32")),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.module_builder.set(
                                drops(), builder.module_builder.operator_add(drops(), builder.number(1))
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("own_token", builder.field(builder.use("token_types"), "own")))
    top.append(
        builder.let(
            "ttok_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn_throws"),
                builder.record(
                    builder.entry(
                        "params", builder.tuple(builder.field(builder.use("token_types"), "type"), builder.use("t_i32"))
                    ),
                    builder.entry("ret", builder.use("t_i32")),
                    builder.entry("throws", builder.use("t_i32")),
                ),
            ),
        )
    )
    # An owned pointer block whose destroy counts into `drops` too and frees it (a union payload needs a zero: pointers
    # have one).
    top.append(builder.let("t_pv", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.use("t_void"))))
    top.append(builder.let("t_i1", builder.field(builder.use("llvm"), "i1")))
    top.append(builder.let("t_usize", builder.field(builder.use("llvm"), "usize")))
    top.append(builder.let("t_i8", builder.field(builder.use("llvm"), "i8")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    drops(), builder.module_builder.operator_add(drops(), builder.number(1))
                                ),
                                builder.call(lower_field("c", "free"), builder.use("self")),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("blk_type", builder.field(builder.use("blk"), "type")))
    top.append(builder.let("blk_own", builder.field(builder.use("blk"), "own")))
    # A union whose `Part` payload is an owned byte vec, a vec of it, and an owned record holding the vec and a block
    # (the element place borrowed shared and matched through the borrow, inside a throwing function taking the record).
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    top.append(builder.let("bv", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_i8"))))
    for field_name in ["type", "new"]:
        top.append(builder.let("bv_" + field_name, builder.field(builder.use("bv"), field_name)))
    top.append(builder.let("union", builder.import_local("union", "union-llvm.atz")))
    top.append(
        builder.let(
            "ud",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("Part"), builder.string("End")),
            ),
        )
    )
    top.append(
        builder.let(
            "ui",
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("ud"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("Part", builder.use("bv_type")),
                            builder.entry("End", builder.field(builder.use("llvm"), "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "u_part",
            builder.call(builder.field(builder.field(builder.use("ui"), "make"), "get"), builder.string("Part")),
        )
    )
    top.append(
        builder.let(
            "u_end", builder.call(builder.field(builder.field(builder.use("ui"), "make"), "get"), builder.string("End"))
        )
    )
    top.append(builder.let("u_t", builder.field(builder.use("ui"), "type")))
    top.append(builder.let("u_ref", builder.field(builder.use("ui"), "ref")))
    top.append(builder.let("uv", builder.call(builder.field(builder.use("vec"), "type"), builder.use("u_t"))))
    for field_name in ["type", "new", "ref"]:
        top.append(builder.let("uv_" + field_name, builder.field(builder.use("uv"), field_name)))
    top.append(
        builder.let(
            "name_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    builder.entry("labels", builder.use("uv_type")), builder.entry("token", builder.use("blk_type"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "tvec_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn_throws"),
                builder.record(
                    builder.entry("params", builder.tuple(builder.use("name_t"), builder.use("t_i32"))),
                    builder.entry("ret", builder.use("t_i32")),
                    builder.entry("throws", builder.use("t_i32")),
                ),
            ),
        )
    )

    def labels_at():
        return builder.module_builder.as_(
            builder.call(builder.field(builder.field(builder.use("v"), "labels"), "at"), builder.use("i")),
            lower_use("u_ref"),
        )

    def i1(value):
        return builder.module_builder.as_(builder.boolean(value), lower_use("t_i1"))

    # tvec(v, n): takes the record; for each label, matched through a shared borrow of its place: whether it is the
    # end (a match with a fallback), then by variant: holding the `Part` payload reference (its fields read), throws
    # n when n is over 2. The record (its vec, the payloads and the block) drops once on either path.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "tvec",
            ["v", "n"],
            "tvec_fn_t",
            builder.sequence(
                builder.let("i", builder.module_builder.as_(builder.number(0), lower_use("t_usize"))),
                builder.let("an", builder.field(builder.field(builder.use("v"), "labels"), "len")),
                builder.module_builder.labeled(
                    "al",
                    builder.foreach(
                        lower_field("llvm", "loop"),
                        "_",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.module_builder.operator_lt(builder.use("i"), builder.use("an"))),
                                builder.module_builder.return_label("al"),
                            ),
                            builder.let(
                                "is_end",
                                builder.match_of(labels_at(), "__lb", i1(False), builder.entry("End", i1(True))),
                            ),
                            builder.match_of(
                                labels_at(),
                                "p",
                                None,
                                builder.entry(
                                    "Part",
                                    builder.sequence(
                                        builder.let("vs", builder.use("p")),
                                        builder.let("sn", builder.field(builder.use("vs"), "len")),
                                        builder.let(
                                            "sd",
                                            builder.field(
                                                builder.call_method(builder.use("vs"), "slice", builder.tuple()), "data"
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.module_builder.operator_gt(value, builder.number(2)), throw(value)
                                        ),
                                    ),
                                ),
                                builder.entry("End", builder.sequence()),
                            ),
                            builder.module_builder.set(
                                builder.use("i"),
                                builder.module_builder.operator_add(builder.use("i"), builder.number(1)),
                            ),
                        ),
                    ),
                ),
                builder.return_(value),
            ),
        )
    )
    top.append(
        builder.let(
            "tvec2_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn_throws"),
                builder.record(
                    builder.entry("params", builder.tuple(builder.use("uv_type"), builder.use("t_i32"))),
                    builder.entry("ret", builder.use("t_i32")),
                    builder.entry("throws", builder.use("t_i32")),
                ),
            ),
        )
    )

    # Functions throwing an owned value: the counted block, the union whose `Part` payload owns a byte vec.
    for name, throws in [("ofn_t", "blk_type"), ("ufn_t", "u_t")]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "fn_throws"),
                    builder.record(
                        builder.entry("params", builder.tuple(builder.use("t_i32"))),
                        builder.entry("ret", builder.use("t_i32")),
                        builder.entry("throws", builder.use(throws)),
                    ),
                ),
            )
        )
    # finally runs, counted
    top.append(
        builder.let(
            "fins",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("fins")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )

    def vector_at():
        return builder.module_builder.as_(
            builder.call(builder.field(builder.use("v"), "at"), builder.use("i")), lower_use("u_ref")
        )

    # tvec2(v, n): the same over the vec itself taken (its elements matched through a borrow of their place).
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "tvec2",
            ["v", "n"],
            "tvec2_fn_t",
            builder.sequence(
                builder.let("i", builder.module_builder.as_(builder.number(0), lower_use("t_usize"))),
                builder.let("an", builder.field(builder.use("v"), "len")),
                builder.module_builder.labeled(
                    "al",
                    builder.foreach(
                        lower_field("llvm", "loop"),
                        "_",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.module_builder.operator_lt(builder.use("i"), builder.use("an"))),
                                builder.module_builder.return_label("al"),
                            ),
                            builder.match_of(
                                vector_at(),
                                "p",
                                None,
                                builder.entry(
                                    "Part",
                                    builder.sequence(
                                        builder.let("vs", builder.use("p")),
                                        builder.let("sn", builder.field(builder.use("vs"), "len")),
                                        builder.if_only(
                                            builder.module_builder.operator_gt(value, builder.number(2)), throw(value)
                                        ),
                                    ),
                                ),
                                builder.entry("End", builder.sequence()),
                            ),
                            builder.module_builder.set(
                                builder.use("i"),
                                builder.module_builder.operator_add(builder.use("i"), builder.number(1)),
                            ),
                        ),
                    ),
                ),
                builder.return_(value),
            ),
        )
    )
    # ttok(t, n): takes the token (dropped once, as it returns or throws); throws n when n is over 2, else n.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "ttok",
            ["t", "n"],
            "ttok_fn_t",
            builder.sequence(
                builder.if_only(builder.module_builder.operator_gt(value, builder.number(2)), throw(value)),
                builder.return_(value),
            ),
        )
    )
    # held(n): a token bound before a try whose body moves it into ttok(t, n); the catch rethrows (the token is
    # ttok's on the exception edge too: no drop here).
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "held",
            ["n"],
            "check_fn_t",
            builder.sequence(
                builder.let("t", builder.module_builder.as_(value, lower_use("own_token"))),
                builder.return_(
                    try_(
                        builder.call(lower_use("ttok"), builder.tuple(builder.use("t"), value)),
                        "err",
                        lower_use("t_i32"),
                        throw(builder.use("err")),
                    )
                ),
            ),
        )
    )
    # mid(n): holds a token while calling check(n) (no catch: the token drops as the exception unwinds); check(n) + 1.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "mid",
            ["n"],
            "check_fn_t",
            builder.sequence(
                builder.let("token", builder.module_builder.as_(value, lower_use("own_token"))),
                builder.return_(
                    builder.module_builder.operator_add(builder.call(lower_use("check"), value), builder.number(1))
                ),
            ),
        )
    )
    # wide(n): check(n) as i64; check's i32 exception converts to wide's i64 one on its way up.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "wide",
            ["n"],
            "wide_fn_t",
            builder.sequence(
                builder.return_(builder.module_builder.as_(builder.call(lower_use("check"), value), lower_use("t_i64")))
            ),
        )
    )
    # vcheck(n): throws n when n is over 2, else nothing.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "vcheck",
            ["n"],
            "vcheck_fn_t",
            builder.if_only(builder.module_builder.operator_gt(value, builder.number(2)), throw(value)),
        )
    )
    # rethrow(n): vcheck(n) then 0, or its exception plus one, thrown again from the catch.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "rethrow",
            ["n"],
            "check_fn_t",
            builder.sequence(
                builder.let(
                    "r",
                    try_(
                        builder.sequence(builder.call(lower_use("vcheck"), value), builder.return_(i32(0))),
                        "err",
                        lower_use("t_i32"),
                        throw(builder.module_builder.operator_add(builder.use("err"), builder.number(1))),
                    ),
                ),
                builder.return_(builder.use("r")),
            ),
        )
    )
    # othrow(n): n, or throws a fresh owned block when n is over 2.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "othrow",
            ["n"],
            "ofn_t",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_gt(value, builder.number(2)),
                    throw(
                        builder.module_builder.as_(
                            builder.call(lower_field("c", "malloc"), builder.number(16)), lower_use("blk_own")
                        )
                    ),
                ),
                builder.return_(value),
            ),
        )
    )
    # opass(n): othrow(n) + 1 (the owned exception passes through unconverted).
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "opass",
            ["n"],
            "ofn_t",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_add(builder.call(lower_use("othrow"), value), builder.number(1))
                )
            ),
        )
    )
    # orethrow(n): othrow(n), its exception caught and thrown again (moved out of the catch binding).
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "orethrow",
            ["n"],
            "ofn_t",
            builder.sequence(
                builder.let(
                    "r",
                    try_(
                        builder.call(lower_use("othrow"), value),
                        "err",
                        lower_use("blk_type"),
                        throw(builder.use("err")),
                    ),
                ),
                builder.return_(builder.use("r")),
            ),
        )
    )
    # uthrow(n): n, or throws `Part` of a byte vec holding n (which the throwing path moves into the exception, the
    # normal path drops) when n is over 2.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "uthrow",
            ["n"],
            "ufn_t",
            builder.sequence(
                builder.let("sb", builder.call(lower_use("bv_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("sb"), "push"),
                    builder.call(builder.field(value, "wrap"), lower_use("t_i8")),
                ),
                builder.if_only(
                    builder.module_builder.operator_gt(value, builder.number(2)),
                    throw(builder.call(lower_use("u_part"), builder.use("sb"))),
                ),
                builder.return_(value),
            ),
        )
    )
    # upass(n): uthrow(n) + 1.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "upass",
            ["n"],
            "ufn_t",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_add(builder.call(lower_use("uthrow"), value), builder.number(1))
                )
            ),
        )
    )
    # ufin(n): holds a token while uthrow(n) runs in a try with only a finally (counting into `fins`): the exception
    # passes through the finally and the token's drop on its way up.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "ufin",
            ["n"],
            "ufn_t",
            builder.sequence(
                builder.let("token", builder.module_builder.as_(value, lower_use("own_token"))),
                builder.let(
                    "r",
                    builder.module_builder.try_catch_finally(
                        builder.call(lower_use("uthrow"), value),
                        None,
                        builder.module_builder.set(
                            finally_runs(), builder.module_builder.operator_add(finally_runs(), builder.number(1))
                        ),
                    ),
                ),
                builder.return_(builder.use("r")),
            ),
        )
    )
    # urethrow(n): uthrow(n), its exception caught and thrown again.
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "urethrow",
            ["n"],
            "ufn_t",
            builder.sequence(
                builder.let(
                    "r",
                    try_(builder.call(lower_use("uthrow"), value), "err", lower_use("u_t"), throw(builder.use("err"))),
                ),
                builder.return_(builder.use("r")),
            ),
        )
    )

    def part_value():
        """The caught union `err` (moved out of the catch binding) matched: `Part`'s vec length * 100 + its first
        byte, `End` 0."""
        payload = builder.use("p")
        return builder.match_of(
            builder.call(builder.field(builder.use("err"), "move"), builder.tuple()),
            "p",
            None,
            builder.entry(
                "Part",
                builder.module_builder.operator_add(
                    builder.module_builder.operator_mul(
                        builder.call(builder.field(builder.field(payload, "len"), "wrap"), lower_use("t_i32")),
                        builder.number(100),
                    ),
                    builder.module_builder.as_(
                        builder.call(builder.field(payload, "at"), builder.number(0)), lower_use("t_i32")
                    ),
                ),
            ),
            builder.entry("End", i32(0)),
        )

    check = fails_check(builder)

    def take_record_call(number):
        """A fresh record holding a vec of one `Part` (a byte vec) and one `End`, and a block, taken by tvec(k) (the
        record bound inside the try body: the catch does not see it)."""
        return builder.module_builder.labeled(
            "tv",
            builder.sequence(
                builder.let("sb", builder.call(lower_use("bv_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("sb"), "push"),
                    builder.module_builder.as_(builder.number(7), lower_use("t_i8")),
                ),
                builder.let("va", builder.call(lower_use("uv_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("va"), "push"), builder.call(lower_use("u_part"), builder.use("sb"))
                ),
                builder.call(
                    builder.field(builder.use("va"), "push"), builder.call(lower_use("u_end"), builder.tuple())
                ),
                builder.let(
                    "nm",
                    builder.module_builder.as_(
                        builder.record(
                            builder.entry("labels", builder.use("va")),
                            builder.entry(
                                "token",
                                builder.module_builder.as_(
                                    builder.call(lower_field("c", "malloc"), builder.number(16)), lower_use("blk_own")
                                ),
                            ),
                        ),
                        lower_use("name_t"),
                    ),
                ),
                builder.module_builder.return_to(
                    "tv", builder.call(lower_use("tvec"), builder.tuple(builder.use("nm"), i32(number)))
                ),
            ),
        )

    def take_vector_call(number):
        return builder.module_builder.labeled(
            "tv2",
            builder.sequence(
                builder.let("sb", builder.call(lower_use("bv_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("sb"), "push"),
                    builder.module_builder.as_(builder.number(7), lower_use("t_i8")),
                ),
                builder.let("va", builder.call(lower_use("uv_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("va"), "push"), builder.call(lower_use("u_part"), builder.use("sb"))
                ),
                builder.call(
                    builder.field(builder.use("va"), "push"), builder.call(lower_use("u_end"), builder.tuple())
                ),
                builder.module_builder.return_to(
                    "tv2", builder.call(lower_use("tvec2"), builder.tuple(builder.use("va"), i32(number)))
                ),
            ),
        )

    def error_steps():
        """`err_thrown_use`: an owned block thrown (moved into the exception) and caught, then moved again: a build
        failure."""
        if error_mode is None:
            return []
        assert error_mode == "thrown_use", error_mode
        return [
            builder.let(
                "ob",
                builder.module_builder.as_(
                    builder.call(lower_field("c", "malloc"), builder.number(16)), lower_use("blk_own")
                ),
            ),
            try_(throw(builder.use("ob")), "err", lower_use("blk_type"), builder.sequence()),
            builder.let("ob2", builder.use("ob")),
        ]

    body = builder.sequence(
        builder.let("fails", i32(0)),
        # A valued try: the body's value, or the catch's.
        builder.let(
            "v1",
            try_(
                builder.call(lower_use("check"), i32(1)),
                "err",
                lower_use("t_i32"),
                builder.module_builder.operator_add(builder.use("err"), builder.number(100)),
            ),
        ),
        check(builder.equal(builder.use("v1"), builder.number(1))),
        builder.let(
            "v2",
            try_(
                builder.call(lower_use("check"), i32(5)),
                "err",
                lower_use("t_i32"),
                builder.module_builder.operator_add(builder.use("err"), builder.number(100)),
            ),
        ),
        check(builder.equal(builder.use("v2"), builder.number(105))),
        # finally runs on the normal path and on the exceptional path.
        builder.let("fin", i32(0)),
        builder.let("caught", i32(0)),
        try_(
            builder.sequence(builder.let("c1", builder.call(lower_use("check"), i32(1)))),
            "err",
            lower_use("t_i32"),
            builder.module_builder.set(
                builder.use("caught"), builder.module_builder.operator_add(builder.use("caught"), builder.number(1))
            ),
            builder.module_builder.set(
                builder.use("fin"), builder.module_builder.operator_add(builder.use("fin"), builder.number(1))
            ),
        ),
        check(builder.equal(builder.use("fin"), builder.number(1))),
        check(builder.equal(builder.use("caught"), builder.number(0))),
        try_(
            builder.sequence(builder.let("c2", builder.call(lower_use("check"), i32(5)))),
            "err",
            lower_use("t_i32"),
            builder.module_builder.set(
                builder.use("caught"), builder.module_builder.operator_add(builder.use("caught"), builder.number(1))
            ),
            builder.module_builder.set(
                builder.use("fin"), builder.module_builder.operator_add(builder.use("fin"), builder.number(1))
            ),
        ),
        check(builder.equal(builder.use("fin"), builder.number(2))),
        check(builder.equal(builder.use("caught"), builder.number(1))),
        # The token mid holds drops once whether check throws (the unwind) or returns (the fallthrough).
        builder.module_builder.set(drops(), i32(0)),
        builder.let("v3", try_(builder.call(lower_use("mid"), i32(9)), "err", lower_use("t_i32"), builder.use("err"))),
        check(builder.equal(builder.use("v3"), builder.number(9))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let("v4", try_(builder.call(lower_use("mid"), i32(1)), "err", lower_use("t_i32"), builder.use("err"))),
        check(builder.equal(builder.use("v4"), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
        # check's i32 exception, widened to wide's i64, reaches the catch as an i64.
        builder.let(
            "v5",
            try_(
                builder.call(lower_use("wide"), i32(4)),
                "err",
                lower_use("t_i64"),
                builder.module_builder.operator_add(builder.use("err"), builder.number(1000)),
            ),
        ),
        check(builder.equal(builder.use("v5"), builder.number(1004))),
        builder.let(
            "v6",
            try_(
                builder.call(lower_use("wide"), i32(2)),
                "err",
                lower_use("t_i64"),
                builder.module_builder.operator_add(builder.use("err"), builder.number(1000)),
            ),
        ),
        check(builder.equal(builder.use("v6"), builder.number(2))),
        # A void throwing function; a throw from a catch leaves the function with the new exception.
        builder.let(
            "v7", try_(builder.call(lower_use("rethrow"), i32(3)), "err", lower_use("t_i32"), builder.use("err"))
        ),
        check(builder.equal(builder.use("v7"), builder.number(4))),
        builder.let(
            "v8", try_(builder.call(lower_use("rethrow"), i32(1)), "err", lower_use("t_i32"), builder.use("err"))
        ),
        check(builder.equal(builder.use("v8"), builder.number(0))),
        # The taken vec of unions drops once (its token with it) whether tvec throws from inside the match arm or not.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("v9", try_(take_record_call(9), "err", lower_use("t_i32"), builder.use("err"))),
        check(builder.equal(builder.use("v9"), builder.number(9))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let("v10", try_(take_record_call(1), "err", lower_use("t_i32"), builder.use("err"))),
        check(builder.equal(builder.use("v10"), builder.number(1))),
        check(builder.equal(drops(), builder.number(2))),
        # A token bound before the try and moved into a throwing call in its body is the callee's on both edges:
        # dropped once (by ttok) whether ttok throws or returns, the catch swallowing or rethrowing.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("t13", builder.module_builder.as_(i32(13), lower_use("own_token"))),
        builder.let(
            "v13",
            try_(
                builder.call(lower_use("ttok"), builder.tuple(builder.use("t13"), i32(13))),
                "err",
                lower_use("t_i32"),
                builder.use("err"),
            ),
        ),
        check(builder.equal(builder.use("v13"), builder.number(13))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let(
            "v14", try_(builder.call(lower_use("held"), i32(14)), "err", lower_use("t_i32"), builder.use("err"))
        ),
        check(builder.equal(builder.use("v14"), builder.number(14))),
        check(builder.equal(drops(), builder.number(2))),
        builder.let(
            "v15", try_(builder.call(lower_use("held"), i32(1)), "err", lower_use("t_i32"), builder.use("err"))
        ),
        check(builder.equal(builder.use("v15"), builder.number(1))),
        check(builder.equal(drops(), builder.number(3))),
        builder.module_builder.set(drops(), i32(0)),
        builder.let("v11", try_(take_vector_call(9), "err", lower_use("t_i32"), builder.use("err"))),
        check(builder.equal(builder.use("v11"), builder.number(9))),
        builder.let("v12", try_(take_vector_call(1), "err", lower_use("t_i32"), builder.use("err"))),
        check(builder.equal(builder.use("v12"), builder.number(1))),
        # An owned block thrown: swallowed by the catch (dropped once at its end), or not thrown.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("o1", try_(builder.call(lower_use("othrow"), i32(5)), "err", lower_use("blk_type"), i32(7))),
        check(builder.equal(builder.use("o1"), builder.number(7))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let("o2", try_(builder.call(lower_use("othrow"), i32(1)), "err", lower_use("blk_type"), i32(7))),
        check(builder.equal(builder.use("o2"), builder.number(1))),
        check(builder.equal(drops(), builder.number(1))),
        # through a caller of the same exception type, and rethrown from a catch: still dropped once
        builder.let("o3", try_(builder.call(lower_use("opass"), i32(5)), "err", lower_use("blk_type"), i32(7))),
        check(builder.equal(builder.use("o3"), builder.number(7))),
        check(builder.equal(drops(), builder.number(2))),
        builder.let("o4", try_(builder.call(lower_use("orethrow"), i32(5)), "err", lower_use("blk_type"), i32(7))),
        check(builder.equal(builder.use("o4"), builder.number(7))),
        check(builder.equal(drops(), builder.number(3))),
        builder.let("o5", try_(builder.call(lower_use("orethrow"), i32(2)), "err", lower_use("blk_type"), i32(7))),
        check(builder.equal(builder.use("o5"), builder.number(2))),
        check(builder.equal(drops(), builder.number(3))),
        # thrown in the try body itself, straight to its catch
        builder.let(
            "o6",
            try_(
                throw(
                    builder.module_builder.as_(
                        builder.call(lower_field("c", "malloc"), builder.number(16)), lower_use("blk_own")
                    )
                ),
                "err",
                lower_use("blk_type"),
                i32(8),
            ),
        ),
        check(builder.equal(builder.use("o6"), builder.number(8))),
        check(builder.equal(drops(), builder.number(4))),
        # An owned union thrown (its payload's vec owned by the exception): caught and read, swallowed, through a
        # caller, rethrown, through a finally; the heap balance check catches a leak, a double drop crashes.
        builder.let("u1", try_(builder.call(lower_use("uthrow"), i32(5)), "err", lower_use("u_t"), part_value())),
        check(builder.equal(builder.use("u1"), builder.number(105))),
        builder.let("u2", try_(builder.call(lower_use("uthrow"), i32(5)), "err", lower_use("u_t"), i32(9))),
        check(builder.equal(builder.use("u2"), builder.number(9))),
        builder.let("u3", try_(builder.call(lower_use("uthrow"), i32(2)), "err", lower_use("u_t"), i32(9))),
        check(builder.equal(builder.use("u3"), builder.number(2))),
        builder.let("u4", try_(builder.call(lower_use("upass"), i32(6)), "err", lower_use("u_t"), part_value())),
        check(builder.equal(builder.use("u4"), builder.number(106))),
        builder.let("u5", try_(builder.call(lower_use("upass"), i32(1)), "err", lower_use("u_t"), part_value())),
        check(builder.equal(builder.use("u5"), builder.number(2))),
        builder.let("u6", try_(builder.call(lower_use("urethrow"), i32(7)), "err", lower_use("u_t"), part_value())),
        check(builder.equal(builder.use("u6"), builder.number(107))),
        builder.let("u7", try_(builder.call(lower_use("urethrow"), i32(7)), "err", lower_use("u_t"), i32(9))),
        check(builder.equal(builder.use("u7"), builder.number(9))),
        builder.module_builder.set(drops(), i32(0)),
        builder.module_builder.set(finally_runs(), i32(0)),
        builder.let("u8", try_(builder.call(lower_use("ufin"), i32(8)), "err", lower_use("u_t"), part_value())),
        check(builder.equal(builder.use("u8"), builder.number(108))),
        check(builder.equal(finally_runs(), builder.number(1))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let("u9", try_(builder.call(lower_use("ufin"), i32(1)), "err", lower_use("u_t"), part_value())),
        check(builder.equal(builder.use("u9"), builder.number(1))),
        check(builder.equal(finally_runs(), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
        *error_steps(),
        builder.return_(builder.use("fails")),
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP if error_mode else mode, builder, builder.use("platform"), builder.use("ll")))
    return top
