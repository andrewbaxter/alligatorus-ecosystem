"""iface-test.atz: an llvm app exercising iface-llvm.atz: a `counter` interface (`inc(n)`, `get()`) implemented by two
owned types over a cell (one adds, one multiplies, with destroys counting 1 and 10 into a cell), both used through owned
interface values whose drops run the right destroys, and by a plain pointer type (`c`: the interface value owns nothing,
its drop destroys nothing); each exits with its number of failed checks.
"""

from .. import target_mb as tm

from ..eco_mb import entry
from ..memory import destructor
from ..target_mb import library_function_dependency, convert
from . import iface
from ..llvm.app import AppTest

CELLS = ["counter_cell", "a_cell", "b_cell"]


def module(builder):
    app = AppTest(builder)
    lib = app.lib_v()
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", builder.field(lib, "ptr_cast"))
    app.fn_type("unary_t", ["t_pv"], "t_void")
    app.fn_type("binary_t", ["t_pv", "t_i32"], "t_void")
    app.fn_type("getter_t", ["t_pv"], "t_i32")
    for name in CELLS:
        app.block(name, "t_i32")
    check = app.lower()
    top = app.top
    lo = app.lo

    # The dependencies' bodies lower the top's values.
    def cell(ptr):
        return tm.pointer_at(builder, convert(builder, lo("ptr_cast"), ptr, lo("t_pi32")), builder.number(0))

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        blk = builder.call(lo(name), builder.tuple())
        return convert(builder, lo("ptr_cast"), blk, lo("t_pv"))

    def dep(name, params, ty_, body_):
        library_function_dependency(builder, top, app.lib, name, params, builder.use(ty_), builder.sequence(*body_))

    counter = cell(block("counter_cell"))
    dep(
        "a_destroy",
        ["v"],
        "unary_t",
        [builder.module_builder.set(counter, builder.module_builder.operator_add(counter, builder.number(1)))],
    )
    dep(
        "b_destroy",
        ["v"],
        "unary_t",
        [builder.module_builder.set(counter, builder.module_builder.operator_add(counter, builder.number(10)))],
    )
    dep(
        "a_inc",
        ["v", "n"],
        "binary_t",
        [
            builder.module_builder.set(
                cell(builder.use("v")), builder.module_builder.operator_add(cell(builder.use("v")), builder.use("n"))
            )
        ],
    )
    dep(
        "b_inc",
        ["v", "n"],
        "binary_t",
        [
            builder.module_builder.set(
                cell(builder.use("v")), builder.module_builder.operator_mul(cell(builder.use("v")), builder.use("n"))
            )
        ],
    )
    dep("a_get", ["v"], "getter_t", [builder.return_(cell(builder.use("v")))])

    # The owned types and the interface, declared in the top too (a const function's result is a value of the
    # context it ran in, one stage in, so each composition step is a stage of its own).
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("iface", builder.import_local("iface", iface.FILE)))
    for name, destroy in [("a", "a_destroy"), ("b", "b_destroy")]:
        top.append(
            builder.let(
                name + "_r",
                builder.call(
                    builder.field(builder.use("destructor"), "type"),
                    builder.record(
                        entry("under", builder.use("t_pv")),
                        entry(
                            "destroy",
                            builder.stage(builder.call(builder.lower(builder.use(destroy)), builder.use("self"))),
                        ),
                    ),
                ),
            )
        )
        top.append(builder.let(name + "_t", builder.field(builder.use(name + "_r"), "type")))
        top.append(builder.let(name + "_own", builder.field(builder.use(name + "_r"), "own")))
    top.append(
        builder.let(
            "counter",
            builder.call(
                builder.field(builder.use("iface"), "declare"),
                builder.record(
                    entry(
                        "methods",
                        # `get` is keyed by the integer 0: a method's key is any constkey
                        builder.module_builder.record(
                            [
                                (
                                    builder.string("inc"),
                                    builder.record(
                                        entry("arg", builder.use("t_i32")),
                                        entry("ret", builder.use("t_void")),
                                        entry("self", builder.string("mut")),
                                    ),
                                ),
                                (
                                    builder.number(0),
                                    builder.record(
                                        entry("arg", builder.use("t_void")),
                                        entry("ret", builder.use("t_i32")),
                                        entry("self", builder.string("shared")),
                                    ),
                                ),
                            ]
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("counter_t", builder.field(builder.use("counter"), "type")))

    # The implementations, one stage in: over the declaration's constants; `c` over the plain pointer type.
    for name, selft, inc in [
        ("a", "a_t", "a_inc"),
        ("b", "b_t", "b_inc"),
        ("c", "t_pv", "a_inc"),
    ]:
        top.append(
            builder.let(
                name + "_up",
                builder.field(
                    builder.call(
                        builder.field(builder.use("iface"), "impl"),
                        builder.record(
                            entry("iface", builder.use("counter_t")),
                            entry("self", builder.use(selft)),
                            entry(
                                "methods",
                                builder.module_builder.record(
                                    [
                                        (builder.string("inc"), builder.use(inc)),
                                        (builder.number(0), builder.use("a_get")),
                                    ]
                                ),
                            ),
                        ),
                    ),
                    "upcast",
                ),
            )
        )

    def bcell(name):
        return tm.pointer_at(
            builder,
            convert(builder, lo("ptr_cast"), builder.call(lo(name), builder.tuple()), lo("t_pi32")),
            builder.number(0),
        )

    def method(v, key, *args):
        """The method `key` (a name, or a key expression) of `v` called over `args`."""
        member = (
            builder.field(builder.use(v), key)
            if isinstance(key, str)
            else builder.module_builder.field(builder.use(v), key)
        )
        return builder.call(member, args[0] if len(args) == 1 else builder.tuple(*args))

    return app.finish(
        [
            builder.module_builder.set(bcell("counter_cell"), builder.number(0)),
            builder.module_builder.set(bcell("a_cell"), builder.number(0)),
            builder.module_builder.set(bcell("b_cell"), builder.number(1)),
            builder.sequence(
                builder.let(
                    "a",
                    builder.module_builder.as_(block("a_cell"), lo("a_own")),
                ),
                builder.let(
                    "b",
                    builder.module_builder.as_(block("b_cell"), lo("b_own")),
                ),
                builder.let("x", builder.call(lo("a_up"), builder.use("a"))),
                builder.let("y", builder.call(lo("b_up"), builder.use("b"))),
                method("x", "inc", builder.number(5)),
                method("y", "inc", builder.number(5)),
                method("y", "inc", builder.number(3)),
                check(builder.equal(method("x", builder.number(0), builder.tuple()), builder.number(5))),
                check(builder.equal(method("y", builder.number(0), builder.tuple()), builder.number(15))),
                # nothing destroyed while x and y live
                check(builder.equal(bcell("counter_cell"), builder.number(0))),
            ),
            check(builder.equal(bcell("counter_cell"), builder.number(11))),
            builder.sequence(
                builder.let(
                    "z",
                    builder.call(lo("c_up"), block("a_cell")),
                ),
                method("z", "inc", builder.number(2)),
                check(builder.equal(method("z", builder.number(0), builder.tuple()), builder.number(7))),
            ),
            check(builder.equal(bcell("counter_cell"), builder.number(11))),
        ],
    )
