"""iface-test-wasm.atz: a WASI app exercising iface-wasm.atz: a `counter` interface (`inc(n)`, `get()`) implemented
by two owned types over a cell (one adds, one multiplies, with destroys counting 1 and 10 into a cell), both used
through owned interface values whose drops run the right destroys, and by a plain pointer type (`c`: the interface
value owns nothing, its drop destroys nothing); its exit status has a bit per failed check.
"""

from .. import target_mb as tm

from ..eco_mb import p
from ..memory import destructor
from ..target_mb import lib_func_dep, conv
from . import iface_wasm
from ..apps import fails_check, wasi_finish, wasi_proc_exit, wasi_setup

TYPES = [
    "m",
    "proc_exit_fn_t",
    "start_fn_t",
    "t_i32",
    "t_u32",
    "t_void",
    "t_pv",
    "t_pi32",
]
CELLS = ["counter_cell", "a_cell", "b_cell"]
DEPS = ["a_destroy", "b_destroy", "a_inc", "b_inc", "a_get"]
DECLARED = ["a_t", "a_own", "b_t", "b_own", "counter_t", "counter_own"]
IMPLS = ["a_up", "b_up", "c_up"]


def module(e):
    # The top, evaluated before the module: the types, the cells and the dependencies.
    top = []
    wasi_setup(e, top)
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))
    top.append(e.let("t_pi32", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_i32"))))

    def fn_t(params, ret):
        return e.call(
            e.fld(e.v("wasm"), "fn"),
            e.rec(p("params", e.tup(*[e.v(n) for n in params])), p("ret", e.v(ret))),
        )

    top.append(e.let("start_fn_t", fn_t([], "t_void")))
    top.append(e.let("unary_t", fn_t(["t_pv"], "t_void")))
    top.append(e.let("binary_t", fn_t(["t_pv", "t_i32"], "t_void")))
    top.append(e.let("getter_t", fn_t(["t_pv"], "t_i32")))
    for name in CELLS:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "alloc_dep"),
                    e.rec(p("name", e.s(name)), p("size", e.n(4))),
                ),
            )
        )

    # The dependencies' bodies lower the top's values.
    def cell(ptr):
        return tm.ptr_at(e, conv(e, e.lower(e.v("ptr_cast")), ptr, e.lower(e.v("t_pi32"))), e.n(0))

    def block(name):
        return e.mb.as_(e.call(e.lower(e.v(name)), e.tup()), e.lower(e.v("t_pv")))

    def dep(name, params, ty_, body_):
        lib_func_dep(e, top, "wasm", name, params, e.v(ty_), e.seq(*body_))

    counter = cell(block("counter_cell"))
    dep(
        "a_destroy",
        ["v"],
        "unary_t",
        [e.mb.set(counter, e.mb.operator_add(counter, e.n(1)))],
    )
    dep(
        "b_destroy",
        ["v"],
        "unary_t",
        [e.mb.set(counter, e.mb.operator_add(counter, e.n(10)))],
    )
    dep(
        "a_inc",
        ["v", "n"],
        "binary_t",
        [e.mb.set(cell(e.v("v")), e.mb.operator_add(cell(e.v("v")), e.v("n")))],
    )
    dep(
        "b_inc",
        ["v", "n"],
        "binary_t",
        [e.mb.set(cell(e.v("v")), e.mb.operator_mul(cell(e.v("v")), e.v("n")))],
    )
    dep("a_get", ["v"], "getter_t", [e.ret(cell(e.v("v")))])
    # The owned types and the interface, declared in the top too (a const function's result is a value of the
    # context it ran in, one stage in, so each composition step is a stage of its own).
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(e.let("iface", e.import_local("iface", iface_wasm.FILE)))
    for name, destroy in [("a", "a_destroy"), ("b", "b_destroy")]:
        top.append(
            e.let(
                name + "_r",
                e.call(
                    e.fld(e.v("destructor"), "type"),
                    e.rec(
                        p("under", e.v("t_pv")),
                        p(
                            "destroy",
                            e.stage(e.call(e.lower(e.v(destroy)), e.v("self"))),
                        ),
                    ),
                ),
            )
        )
        top.append(e.let(name + "_t", e.fld(e.v(name + "_r"), "type")))
        top.append(e.let(name + "_own", e.fld(e.v(name + "_r"), "own")))
    top.append(
        e.let(
            "counter",
            e.call(
                e.fld(e.v("iface"), "declare"),
                e.rec(
                    p(
                        "methods",
                        # `get` is keyed by the integer 0: a method's key is any constkey
                        e.mb.record(
                            [
                                (
                                    e.s("inc"),
                                    e.rec(
                                        p("arg", e.v("t_i32")),
                                        p("ret", e.v("t_void")),
                                        p("self", e.s("mut")),
                                    ),
                                ),
                                (
                                    e.n(0),
                                    e.rec(
                                        p("arg", e.v("t_void")),
                                        p("ret", e.v("t_i32")),
                                        p("self", e.s("shared")),
                                    ),
                                ),
                            ]
                        ),
                    )
                ),
            ),
        )
    )
    top.append(e.let("counter_t", e.fld(e.v("counter"), "type")))
    top.append(e.let("counter_own", e.fld(e.v("counter"), "own")))

    # The implementations, one stage in: over the declaration's constants; `c` over the plain pointer type.
    for name, selft, inc in [
        ("a", "a_t", "a_inc"),
        ("b", "b_t", "b_inc"),
        ("c", "t_pv", "a_inc"),
    ]:
        top.append(
            e.let(
                name + "_up",
                e.fld(
                    e.call(
                        e.fld(e.v("iface"), "impl"),
                        e.rec(
                            p("iface", e.v("counter_t")),
                            p("self", e.v(selft)),
                            p(
                                "methods",
                                e.mb.record([(e.s("inc"), e.v(inc)), (e.n(0), e.v("a_get"))]),
                            ),
                        ),
                    ),
                    "upcast",
                ),
            )
        )

    # The module.
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))

    wasi_proc_exit(e, top)

    def lo(name):
        return e.lower(e.v(name))

    check = fails_check(e)

    def bcell(name):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo("t_pi32")), e.n(0))

    def method(v, key, *args):
        """The method `key` (a name, or a key expression) of `v` called over `args`."""
        member = e.fld(e.v(v), key) if isinstance(key, str) else e.mb.field(e.v(v), key)
        return e.call(member, args[0] if len(args) == 1 else e.tup(*args))

    wasi_finish(
        e,
        top,
        lo,
        [
            e.mb.set(bcell("counter_cell"), e.n(0)),
            e.mb.set(bcell("a_cell"), e.n(0)),
            e.mb.set(bcell("b_cell"), e.n(1)),
            e.seq(
                e.let(
                    "a",
                    e.mb.as_(e.mb.as_(e.call(lo("a_cell"), e.tup()), lo("t_pv")), lo("a_own")),
                ),
                e.let(
                    "b",
                    e.mb.as_(e.mb.as_(e.call(lo("b_cell"), e.tup()), lo("t_pv")), lo("b_own")),
                ),
                e.let("x", e.call(lo("a_up"), method("a", "forget"))),
                e.let("y", e.call(lo("b_up"), method("b", "forget"))),
                method("x", "inc", e.n(5)),
                method("y", "inc", e.n(5)),
                method("y", "inc", e.n(3)),
                check(e.eq(method("x", e.n(0), e.tup()), e.n(5))),
                check(e.eq(method("y", e.n(0), e.tup()), e.n(15))),
                # nothing destroyed while x and y live
                check(e.eq(bcell("counter_cell"), e.n(0))),
            ),
            check(e.eq(bcell("counter_cell"), e.n(11))),
            e.seq(
                e.let(
                    "z",
                    e.call(lo("c_up"), e.mb.as_(e.call(lo("a_cell"), e.tup()), lo("t_pv"))),
                ),
                method("z", "inc", e.n(2)),
                check(e.eq(method("z", e.n(0), e.tup()), e.n(7))),
            ),
            check(e.eq(bcell("counter_cell"), e.n(11))),
        ],
    )
    return top
