"""raw-place-test.atz: an llvm app over raw places of types whose values drop. The values are built from `blk`, a
destructor.atz type over `ptr(void)` counting its destroys into a zeroed global: `blk` itself (`own`), an option of
one (`option`) and a struct with one beside an i32 (`record`). Each has a zeroed static block of its type, its raw
place the element of the block's pointer (`p.at(0)`). The app exits with 0, else the number of the first check that
failed:
- for each kind, a value put into the empty place (values.atz's `elem_put`), taken out (`elem_take`: the binding owns
  it and drops it at its block's end, one destroy), a second one put and taken out (another): nothing destroys a
  value while it is in the place, and every value put is destroyed once;
- an option binding assigned through a mutable borrow of it: the old value is dropped at the assignment, the new one
  with the binding.

ERR_<kind> builds a plain assignment to such a raw place (`p.at(0) = v`), which the build refuses: nothing tracks
whether the place holds a value, so it could neither drop the old value nor know there is none. `field` assigns the
struct's `blk` field through the raw place of the struct (`p.at(0).a = v`).
"""

from .. import target_mb as tm

from ..llvm.app import typed_func_dep
from ..root_mode import APP, platform_let, root_mode_finish

KINDS = ["own", "option", "record"]
ERRS = KINDS + ["field"]


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, err=None):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    top.append(e.let("heap", e.import_local("libc", "libc-hosted.atz")))
    lib = e.v("llvm")
    for t in ["i32", "void"]:
        top.append(e.let("t_" + t, e.fld(lib, t)))
    top.append(e.let("t_pv", e.call(e.fld(lib, "ptr"), e.v("t_void"))))
    top.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))

    def static(name, ty):
        """A zeroed static block of the type binding `ty`."""
        return e.call(e.fld(lib, "alloc_dep"), e.rec(e.p("name", e.s(name)), e.p("ty", e.v(ty))))

    top.append(e.let("count", static("destroy_count", "t_i32")))

    def at0(block, ptr_t):
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, block), e.tup()), _lo(e, ptr_t)), e.n(0))

    def count():
        return at0("count", "t_pi32")

    top.append(
        typed_func_dep(
            e,
            lib,
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            e.seq(
                e.mb.set(count(), e.mb.operator_add(count(), e.n(1))), e.call(e.fld(_lo(e, "heap"), "free"), e.v("p"))
            ),
        )
    )
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(e.let("values", e.import_local("values", "values.atz")))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.call(e.lower(e.v("destroy")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("ob", e.call(e.fld(e.v("option"), "type"), e.v("blk_type"))))
    top.append(e.let("ob_mut", e.fld(e.v("ob"), "mut")))
    kind_types = {
        "own": e.v("blk_type"),
        "option": e.fld(e.v("ob"), "type"),
        "record": e.call(e.fld(lib, "record"), e.rec(e.p("a", e.v("blk_type")), e.p("n", e.v("t_i32")))),
    }
    for k, t in kind_types.items():
        top.append(e.let("t_" + k, t))
        top.append(e.let("p_" + k, e.call(e.fld(lib, "ptr"), e.v("t_" + k))))
        top.append(e.let("c_" + k, static("cell_" + k, "t_" + k)))

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def block():
        return e.mb.as_(e.call(e.fld(_lo(e, "heap"), "malloc"), e.n(16)), _lo(e, "blk_own"))

    def some(x):
        return e.call(e.lower(e.fld(e.v("ob"), "some")), x)

    def value(k):
        if k == "own":
            return block()
        if k == "option":
            return some(block())
        return e.mb.as_(e.rec(e.p("a", block()), e.p("n", i32(1))), _lo(e, "t_record"))

    def place(k):
        return at0("c_" + k, "p_" + k)

    def values_op(name, arg):
        return e.call(e.lower(e.fld(e.v("values"), name)), arg)

    numbers = iter(range(1, 100))

    def check(cond):
        """The first failed check's number is the status."""
        number = next(numbers)
        return e.if_only(
            e.mb.operator_and(e.not_(cond), e.eq(e.v("fails"), e.n(0))), e.mb.set(e.v("fails"), i32(number))
        )

    def destroyed(n):
        return check(e.eq(count(), e.n(n)))

    stmts = [e.let("fails", i32(0))]
    if err is None:
        destroys = 0
        for k in KINDS:
            for _ in range(2):
                stmts += [
                    values_op("elem_put", e.tup(place(k), value(k))),
                    destroyed(destroys),
                    e.seq(e.let("old", values_op("elem_take", place(k))), destroyed(destroys)),
                ]
                destroys += 1
                stmts.append(destroyed(destroys))
        stmts += [
            e.seq(
                e.let("o", some(block())),
                e.seq(e.let("m", e.mb.as_(e.v("o"), _lo(e, "ob_mut"))), e.mb.set(e.v("m"), some(block()))),
                destroyed(destroys + 1),
            ),
            destroyed(destroys + 2),
        ]
    elif err == "field":
        stmts += [
            values_op("elem_put", e.tup(place("record"), value("record"))),
            e.mb.set(e.fld(place("record"), "a"), block()),
        ]
    else:
        stmts += [values_op("elem_put", e.tup(place(err), value(err))), e.mb.set(place(err), value(err))]
    top.append(e.let("main_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))))))
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(e.seq(*stmts, e.ret(e.v("fails"))))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
