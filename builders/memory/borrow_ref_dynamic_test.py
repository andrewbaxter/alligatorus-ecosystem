"""borrow-ref-test-dynamic.atz: lifetimes.atz borrows on the dynamic target (the value model of
docs/borrows-per-target-2026-11-20.md: a reference to an object place is the object, to a slot value the value). The
module's top level runs in the compiler; tests/memory/borrow-ref-test-dynamic.att compares its log:
- `pushed 2`: an owned local list grown by a mutating method called in a function taking a mutable borrow of it;
- `shared 3`: an owned local int read in a function taking a shared borrow of it;
- `level 6`: a list owned through a lifetime set (`lifetimes.own`), an element pushed, read through `L0`.
borrow-ref-test-dynamic-field.atz (its own module: tests/memory/borrow-ref-test-dynamic-field.att) checks `field 5`, an
owned local record's (`destructor.local`) field assigned in a function taking a mutable borrow of it: a kept reference
is a register (`materialize`), and a field written through it reaches the object (the value model).
The `-err` variants are build failures (tests/memory/borrow-ref-test-dynamic-err-*.att): a mutable borrow of a slot
value (an int, a record's int part) cannot be kept (bound, passed, returned) on this target, and a mutable borrow of an
object passed to a function cannot replace the object in the caller: a record through the target's `write` of a kept
reference, an owned handle through the borrow layer's replacement in place (the old value taken out of the place and the
new one put in: refused where the kept reference no longer reaches the place, the aspect's `is_place`).
"""

from ..eco_mb import p
from ..target_mb import a

TEST = "test"
FIELD = "field"
ERR_BIND = "err_bind"
ERR_PASS = "err_pass"
ERR_RET = "err_ret"
ERR_SWAP = "err_swap"
ERR_PART = "err_part"
ERR_SET = "err_set"
_PREFIX = "borrow_ref_dynamic_test."


def module(e, kind):
    blk = [
        e.let("lt", e.import_local("lifetimes", "lifetimes.atz")),
        e.let("destructor", e.import_local("destructor", "destructor-sys.atz")),
        e.option_type_let(),
        e.let("d", e.define()),
        e.let("int_t", e.mb.types_int()),
        # a defined record type: an object of the value model (a record type literal is the compiler's constant
        # record, whose places are not referenceable; its defined form is)
        e.let("rec_b", e.call_m(e.v("d"), "record", e.s(_PREFIX + "rec"))),
        e.call_m(e.v("rec_b"), "impl", e.rec(p("n", e.v("int_t")), p("k", e.v("int_t")))),
        e.let("rec_t", e.fld(e.v("rec_b"), "type")),
        e.let("list_t", e.list_type(e.v("int_t"))),
    ]
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name in ["int", "rec", "list"]:
        blk.append(e.let(name + "_own", e.fld(e.call(e.fld(e.v("destructor"), "local"), e.v(name + "_t")), "own")))
    for name, of in [
        ("rec_mut", ("mut_type", "rec_t")),
        ("rec_ref", ("ref_type", "rec_t")),
        ("list_mut", ("mut_type", "list_t")),
        ("int_mut", ("mut_type", "int_t")),
        ("int_ref", ("ref_type", "int_t")),
    ]:
        blk.append(e.let(name, e.call(e.fld(e.v("lt"), of[0]), e.v(of[1]))))
    funcs = []

    def func(name, params, ret, body):
        """A dynamic function `name` over the parameters `params` (name, type variable) returning `ret` (a type
        variable or None), its body staged over `arg`."""
        funcs.append(name)
        blk.append(e.let(name + "_b", e.def_func(e.v("d"), _PREFIX + name)))
        blk.append(
            e.func_impl(
                e.v(name + "_b"),
                e.rec(*[p(pn, e.v(pt)) for pn, pt in params]),
                e.option_type_some(e.v(ret)) if ret is not None else e.option_type_none(),
                e.mb.opt_none_type(),
                e.stage(e.seq(body)),
            )
        )

    func("destroyed", [("k", "int_t")], None, e.call(e.mb.log(), e.cat(e.s("destroyed "), e.to_str(a(e, "k")))))
    # the counted resource of the swap check: an owned handle over a record, logging its mark when destroyed
    blk.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    p("under", e.v("rec_t")),
                    p(
                        "destroy",
                        e.stage(
                            e.call(e.lower(e.fld(e.v("destroyed_b"), "func")), e.rec(p("k", e.fld(e.v("self"), "k"))))
                        ),
                    ),
                ),
            ),
        )
    )
    for f in ["own", "mut"]:
        blk.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    blk.append(e.let("lset", e.call(e.fld(e.v("lt"), "set"), e.rec(p("name", e.s("b")), p("count", e.n(1))))))
    blk.append(e.let("lown", e.call(e.fld(e.v("lt"), "own"), e.rec(p("set", e.v("lset")), p("under", e.v("list_t"))))))
    blk.append(
        e.let(
            "l0",
            e.call(
                e.fld(e.v("lt"), "at"),
                e.rec(p("set", e.v("lset")), p("index", e.n(0)), p("under", e.v("list_t"))),
            ),
        )
    )
    if kind == FIELD:
        func("setn", [("m", "rec_mut"), ("n", "int_t")], None, e.mb.set(e.fld(a(e, "m"), "n"), a(e, "n")))
    func("push", [("m", "list_mut"), ("n", "int_t")], None, e.push(a(e, "m"), a(e, "n")))
    func("geti", [("r", "int_ref")], "int_t", e.ret(a(e, "r")))
    if kind == ERR_PASS:
        # a mutable borrow of an int passed: the callee's slot would be a copy
        func("seti", [("m", "int_mut"), ("n", "int_t")], None, e.mb.set(a(e, "m"), a(e, "n")))
    if kind == ERR_RET:
        # a mutable borrow of an int returned: the result would be a copy
        func("keep", [("m", "int_mut")], "int_mut", e.ret(a(e, "m")))
    if kind == ERR_SET:
        # the record replaced through a mutable borrow of it: the caller's binding would keep the old record
        func("setr", [("m", "rec_mut"), ("v", "rec_t")], None, e.mb.set(a(e, "m"), a(e, "v")))
    if kind == ERR_SWAP:
        # the handle replaced through a mutable borrow of it: the caller's binding would keep the old handle
        func(
            "swap",
            [("b", "blk_mut")],
            None,
            e.seq(
                e.let(
                    "nb",
                    e.mb.as_(
                        e.mb.as_(e.rec(p("n", e.int_of(0)), p("k", e.int_of(42))), e.lower(e.v("rec_t"))),
                        e.lower(e.v("blk_own")),
                    ),
                ),
                e.mb.set(a(e, "b"), e.call(e.fld(e.v("nb"), "move"), e.tup())),
            ),
        )
    blk.append(e.finish(e.v("d")))
    blk.append(
        e.ret(
            e.rec(
                *[p(n, e.fld(e.v(n + "_b"), "func")) for n in funcs],
                *[
                    p(n, e.v(n))
                    for n in ["rec_t", "int_own", "rec_own", "list_own", "int_mut", "blk_own", "lown", "l0"]
                ],
            )
        )
    )
    top = [e.let("k", e.lower(e.seq(*blk)))]

    def k(name):
        return e.fld(e.v("k"), name)

    def log(label, value):
        return e.call(e.mb.log(), e.cat(e.s(label + " "), e.to_str(value)))

    def rec(n, kk, owned):
        return e.mb.as_(e.mb.as_(e.rec(p("n", e.int_of(n)), p("k", e.int_of(kk))), k("rec_t")), k(owned))

    top.append(e.let("r", rec(1, 9, "rec_own")))
    if kind == FIELD:
        top += [e.call(k("setn"), e.rec(p("m", e.v("r")), p("n", e.int_of(5)))), log("field", e.fld(e.v("r"), "n"))]
        return top
    top += [
        e.let("l", e.mb.as_(e.list_new(e.mb.types_int(), e.int_of(1)), k("list_own"))),
        e.call(k("push"), e.rec(p("m", e.v("l")), p("n", e.int_of(7)))),
        log("pushed", e.fld(e.v("l"), "len")),
        e.let("i", e.mb.as_(e.int_of(3), k("int_own"))),
        log("shared", e.call(k("geti"), e.rec(p("r", e.v("i"))))),
    ]
    if kind == ERR_BIND:
        top += [e.let("im", e.mb.as_(e.v("i"), k("int_mut"))), e.mb.set(e.v("im"), e.int_of(2))]
    if kind == ERR_PASS:
        top.append(e.call(k("seti"), e.rec(p("m", e.v("i")), p("n", e.int_of(7)))))
    if kind == ERR_RET:
        top.append(e.call(k("keep"), e.rec(p("m", e.v("i")))))
    if kind == ERR_PART:
        top += [e.let("rm", e.mb.as_(e.fld(e.v("r"), "n"), k("int_mut"))), e.mb.set(e.v("rm"), e.int_of(2))]
    if kind == ERR_SET:
        top += [
            e.call(
                k("setr"),
                e.rec(p("m", e.v("r")), p("v", e.mb.as_(e.rec(p("n", e.int_of(8)), p("k", e.int_of(8))), k("rec_t")))),
            ),
            log("replaced", e.fld(e.v("r"), "n")),
        ]
    if kind == ERR_SWAP:
        top += [
            e.let("b", rec(0, 1, "blk_own")),
            e.call(k("swap"), e.rec(p("b", e.v("b")))),
            log("swapped", e.fld(e.v("b"), "k")),
        ]
    top += [
        e.let("o", e.mb.as_(e.list_new(e.mb.types_int(), e.int_of(1)), k("lown"))),
        e.push(e.v("o"), e.int_of(6)),
        e.let("ol", e.mb.as_(e.v("o"), k("l0"))),
        log("level", e.call_m(e.v("ol"), "get", e.int_of(1))),
    ]
    return top
