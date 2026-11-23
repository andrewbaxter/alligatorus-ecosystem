"""escape-test.atz: an llvm app checking that a borrow never outlives the binding it is rooted at, whatever its type
is spelled as. The exit status is the number of failed checks; the controls:
- `mk(n)` returns an owned block (destructor.atz, freed when it drops) it marks `n`: the value moves out to the
  caller, which reads the mark back;
- a labeled block's result borrowing an owned local i32 (`destructor.local`) bound outside the block, assigned
  through after the block; the same over an owned block, its mark assigned through the block's mutable borrow;
- reborrows: a reference loaded through a borrow binding that has an origin is rooted at that origin (the binding
  holds its own stake on the place and is no root), so it outlives the binding: a labeled block binding `b = x as
  mut` of an owned local `x` outside it and yielding `b as mut`, assigned through after the block; a lifetime
  function (`lifetimes.input/output`, `rbf(r)`) binding `b = r as mut` of its borrowed record parameter and yielding
  `b.n as mut` out of its labeled body, assigned through by the caller.

ERR_MODES each build one function that must fail to compile. Returns: a function returning a borrow of its own owned
local i32 typed as the plain `lifetimes.ref(i32)` (`ret_local_ref`) or `lifetimes.mut(i32)` (`ret_local_mut`), and
of its own owned block typed as the plain `lifetimes.ref/mut` of the block's under pointer (`ret_owned_ref`,
`ret_owned_mut`); a borrow of a field of its own owned local record typed as the plain `lifetimes.mut(i32)`
(`ret_field`); a reborrow of its own owned local through a borrow binding of it (`ret_through_owned`: the owner
dies with the function); a reborrow through a borrow binding of its plain borrow parameter (`ret_through_param`: a
parameter binding is a root, nothing past it is known). Blocks: a labeled block's result borrowing a binding of
that block (dropped at its end), an owned local i32 (`block_local`), an owned block (`block_owned`), a field of an
owned local record (`block_field`), a reborrow through a borrow binding of the block's owned local
(`block_through_owned`).
"""

from ..eco_mb import entry
from ..llvm.app import fails_check, func, lifetime_func_deps, llvm_setup, main_func
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

ERR_MODES = [
    "ret_local_ref",
    "ret_local_mut",
    "ret_owned_ref",
    "ret_owned_mut",
    "ret_field",
    "ret_through_owned",
    "ret_through_param",
    "block_local",
    "block_owned",
    "block_field",
    "block_through_owned",
]


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "fn"),
        builder.record(entry("params", builder.tuple(*parameters)), entry("ret", result)),
    )


def module(builder, mode=APP):
    error = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "t_pv", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.field(builder.use("llvm"), "void"))
        )
    )
    top.append(builder.let("t_pi32", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(builder.use("llvm"), "ptr_cast")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("t_pv")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(builder.lower(builder.field(builder.use("c"), "free")), builder.use("self"))
                        ),
                    ),
                ),
            ),
        )
    )
    for field in ["type", "own", "mut"]:
        top.append(builder.let("blk_" + field, builder.field(builder.use("blk"), field)))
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
        top.append(
            builder.let(
                name + "_own",
                builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of)), "own"),
            )
        )
    for name, function, of in [
        ("i32_ref", "ref_type", "t_i32"),
        ("i32_mut", "mut_type", "t_i32"),
        ("pv_ref", "ref_type", "t_pv"),
        ("pv_mut", "mut_type", "t_pv"),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lt"), function), builder.use(of))))
    top.append(builder.let("rec_mut", builder.call(builder.field(builder.use("lt"), "mut_type"), builder.use("rec_t"))))
    top.append(builder.let("mk_fn_t", _function_type(builder, [builder.use("t_i32")], builder.use("blk_type"))))
    top.append(builder.let("main_fn_t", _function_type(builder, [], builder.use("t_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    def plain(name, parameters, function_type, *statements):
        top.append(func(builder, "llvm", "ll", name, parameters, function_type, builder.sequence(*statements)))

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def marker(block):
        return block_marker(builder, lower_use, block)

    def block(name, mark):
        return marked_block(builder, lower_use, name, mark)

    def local(name, value):
        return builder.let(name, builder.module_builder.as_(value, lower_use("i32_l_own")))

    def rec_local(name):
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.module_builder.as_(builder.record(entry("n", i32(1)), entry("k", i32(2))), lower_use("rec_t")),
                lower_use("rec_l_own"),
            ),
        )

    def yielded(label, *statements):
        """A labeled block running `stmts`, the last of which is its result."""
        return builder.module_builder.labeled(
            label, builder.sequence(*statements[:-1], builder.module_builder.return_to(label, statements[-1]))
        )

    def as_mut(value, type_name="i32_mut"):
        return builder.module_builder.as_(value, lower_use(type_name))

    plain("mk", ["n"], "mk_fn_t", *block("b", builder.use("n")), builder.return_(builder.use("b")))
    if error is None:
        # the reborrow `b.n as mut` leaves the labeled body through its landing and the output's cast: rooted at the
        # parameter `r` (the binding `b` holds its own stake on it until the body ends), carrying its level
        top.extend(
            lifetime_func_deps(
                builder,
                builder.use("llvm"),
                builder.use("lt"),
                "rbf",
                ["r"],
                ["rec_mut"],
                "i32_mut",
                builder.module_builder.labeled(
                    "fn",
                    builder.sequence(
                        builder.let("b", as_mut(builder.use("r"), "rec_mut")),
                        builder.module_builder.return_to("fn", as_mut(builder.field(builder.use("b"), "n"))),
                    ),
                ),
            )
        )
        check = fails_check(builder)
        checks = [
            builder.let("fails", i32(0)),
            builder.sequence(
                builder.let("m", plain_call("mk", i32(7))),
                check(builder.equal(marker(builder.use("m")), builder.number(7))),
            ),
            builder.sequence(
                local("x", i32(1)),
                builder.sequence(
                    builder.let(
                        "m",
                        yielded(
                            "lb",
                            builder.let("z", i32(4)),
                            builder.module_builder.as_(builder.use("x"), lower_use("i32_mut")),
                        ),
                    ),
                    builder.module_builder.set(builder.use("m"), i32(3)),
                ),
                check(builder.equal(builder.use("x"), builder.number(3))),
            ),
            builder.sequence(
                *block("b", i32(1)),
                builder.sequence(
                    builder.let(
                        "m",
                        yielded(
                            "lb", local("z", i32(4)), builder.module_builder.as_(builder.use("b"), lower_use("blk_mut"))
                        ),
                    ),
                    builder.module_builder.set(marker(builder.use("m")), i32(5)),
                ),
                check(builder.equal(marker(builder.use("b")), builder.number(5))),
            ),
            builder.sequence(
                local("x", i32(1)),
                builder.sequence(
                    builder.let(
                        "m", yielded("lb", builder.let("b", as_mut(builder.use("x"))), as_mut(builder.use("b")))
                    ),
                    builder.module_builder.set(builder.use("m"), i32(6)),
                ),
                check(builder.equal(builder.use("x"), builder.number(6))),
            ),
            builder.sequence(
                rec_local("r"),
                builder.sequence(
                    builder.let("m", plain_call("rbf", as_mut(builder.use("r"), "rec_mut"))),
                    builder.module_builder.set(builder.use("m"), i32(9)),
                ),
                check(builder.equal(builder.field(builder.use("r"), "n"), builder.number(9))),
            ),
            builder.return_(builder.use("fails")),
        ]
    elif error.startswith("ret_"):
        result_type, statements = {
            "ret_local_ref": (
                "i32_ref",
                [
                    local("x", builder.use("n")),
                    builder.return_(builder.module_builder.as_(builder.use("x"), lower_use("i32_ref"))),
                ],
            ),
            "ret_local_mut": (
                "i32_mut",
                [
                    local("x", builder.use("n")),
                    builder.return_(builder.module_builder.as_(builder.use("x"), lower_use("i32_mut"))),
                ],
            ),
            "ret_owned_ref": (
                "pv_ref",
                [
                    *block("b", builder.use("n")),
                    builder.return_(builder.module_builder.as_(builder.use("b"), lower_use("pv_ref"))),
                ],
            ),
            "ret_owned_mut": (
                "pv_mut",
                [
                    *block("b", builder.use("n")),
                    builder.return_(builder.module_builder.as_(builder.use("b"), lower_use("pv_mut"))),
                ],
            ),
            "ret_field": (
                "i32_mut",
                [
                    rec_local("r"),
                    builder.return_(
                        builder.module_builder.as_(builder.field(builder.use("r"), "n"), lower_use("i32_mut"))
                    ),
                ],
            ),
            "ret_through_owned": (
                "i32_mut",
                [
                    local("x", builder.use("n")),
                    builder.let("b", as_mut(builder.use("x"))),
                    builder.return_(as_mut(builder.use("b"))),
                ],
            ),
            "ret_through_param": (
                "i32_mut",
                [builder.let("q", as_mut(builder.use("n"))), builder.return_(as_mut(builder.use("q")))],
            ),
        }[error]
        parameter_type = "i32_mut" if error == "ret_through_param" else "t_i32"
        top.append(
            builder.let("bad_fn_t", _function_type(builder, [builder.use(parameter_type)], builder.use(result_type)))
        )
        plain("bad", ["n"], "bad_fn_t", *statements)
        argument = (
            builder.sequence(local("x", i32(1)), as_mut(builder.use("x"))) if error == "ret_through_param" else i32(1)
        )
        checks = [builder.let("q", plain_call("bad", argument)), builder.return_(i32(0))]
    else:
        result = {
            "block_local": [
                local("y", builder.use("n")),
                builder.module_builder.as_(builder.use("y"), lower_use("i32_mut")),
            ],
            "block_owned": [
                *block("y", builder.use("n")),
                builder.module_builder.as_(builder.use("y"), lower_use("blk_mut")),
            ],
            "block_field": [
                rec_local("y"),
                builder.module_builder.as_(builder.field(builder.use("y"), "n"), lower_use("i32_mut")),
            ],
            "block_through_owned": [
                local("y", builder.use("n")),
                builder.let("b", as_mut(builder.use("y"))),
                as_mut(builder.use("b")),
            ],
        }[error]
        top.append(builder.let("bad_fn_t", _function_type(builder, [builder.use("t_i32")], builder.use("t_i32"))))
        plain("bad", ["n"], "bad_fn_t", builder.let("m", yielded("lb", *result)), builder.return_(builder.use("n")))
        checks = [builder.return_(plain_call("bad", i32(1)))]
    top.append(main_func(builder, "ll", "main_fn_t", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
