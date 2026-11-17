"""iface-test-wasm.atz / iface-test.atz: apps exercising iface-<kind>.atz (a WASI app, an llvm app): a `counter`
interface (`inc(n)`, `get()`) implemented by two owned types over a cell (one adds, one multiplies, with destroys
counting 1 and 10 into a cell), both used through owned interface values whose drops run the right destroys, and by
a plain pointer type (`c`: the interface value owns nothing, its drop destroys nothing); each exits with its number
of failed checks.
"""

from .. import target_mb as tm

from ..eco_mb import p
from ..memory import destructor
from ..target_mb import lib_func_dep, conv
from . import iface_wasm
from ..apps import AppTest

WASM = "wasm"
LLVM = "llvm"
FILES = {WASM: "iface-test-wasm.atz", LLVM: "iface-test.atz"}
CELLS = ["counter_cell", "a_cell", "b_cell"]


def module(e, kind):
    app = AppTest(e, kind)
    lib = app.lib_v()
    if kind == LLVM:
        app.prim("void")
        app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(lib, "ptr_cast"))
    app.fn_type("unary_t", ["t_pv"], "t_void")
    app.fn_type("binary_t", ["t_pv", "t_i32"], "t_void")
    app.fn_type("getter_t", ["t_pv"], "t_i32")
    for name in CELLS:
        app.block(name, "t_i32", 4)
    check = app.lower()
    top = app.top
    lo = app.lo

    # The dependencies' bodies lower the top's values.
    def cell(ptr):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), ptr, lo("t_pi32")), e.n(0))

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        blk = e.call(lo(name), e.tup())
        if kind == WASM:
            return e.mb.as_(blk, lo("t_pv"))
        return conv(e, lo("ptr_cast"), blk, lo("t_pv"))

    def dep(name, params, ty_, body_):
        lib_func_dep(e, top, app.lib, name, params, e.v(ty_), e.seq(*body_))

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
    top.append(e.let("iface", e.import_local("iface", iface_wasm.FILES[kind])))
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

    def bcell(name):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo("t_pi32")), e.n(0))

    def method(v, key, *args):
        """The method `key` (a name, or a key expression) of `v` called over `args`."""
        member = e.fld(e.v(v), key) if isinstance(key, str) else e.mb.field(e.v(v), key)
        return e.call(member, args[0] if len(args) == 1 else e.tup(*args))

    return app.finish(
        [
            e.mb.set(bcell("counter_cell"), e.n(0)),
            e.mb.set(bcell("a_cell"), e.n(0)),
            e.mb.set(bcell("b_cell"), e.n(1)),
            e.seq(
                e.let(
                    "a",
                    e.mb.as_(block("a_cell"), lo("a_own")),
                ),
                e.let(
                    "b",
                    e.mb.as_(block("b_cell"), lo("b_own")),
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
                    e.call(lo("c_up"), block("a_cell")),
                ),
                method("z", "inc", e.n(2)),
                check(e.eq(method("z", e.n(0), e.tup()), e.n(7))),
            ),
            check(e.eq(bcell("counter_cell"), e.n(11))),
        ],
    )
