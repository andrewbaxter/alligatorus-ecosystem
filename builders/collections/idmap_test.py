"""idmap-test-llvm.atz: an llvm app (built for Linux and WASI, a file per triple) exercising idmap-llvm.atz (`fail N`
printed per failed check) with i32 values and with owned values (vec(i32)), through owners, borrows and a record field
(an idmap stored in a record's layout); its exit status is the number of failed checks."""

from .. import target_mb as tm
from ..llvm.app import llvm_check, llvm_finish, llvm_setup, llvm_top, opt_ptr_value
from .idmap import FILE

# got_len's length of an absent value: no stored vec is that long
ABSENT_LEN = 1000


def module(e):
    setup = []
    llvm_setup(e, setup)
    setup.append(e.let("t_i1", e.fld(e.v("llvm"), "i1")))
    setup.append(e.let("t_usize", e.fld(e.v("llvm"), "usize")))
    setup.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )
    # the owned value type, a constant for the idmap over it
    setup.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    setup.append(e.let("ints", e.call(e.fld(e.v("vec"), "type"), e.v("t_i32"))))
    setup.append(e.let("ints_t", e.fld(e.v("ints"), "type")))
    setup.append(e.let("ints_new", e.fld(e.v("ints"), "new")))

    top = []
    printf = llvm_top(e, top, setup)
    top.append(e.let("idmap", e.import_local("idmap", FILE)))
    top.append(e.let("im", e.call(e.fld(e.v("idmap"), "type"), e.v("t_i32"))))
    top.append(e.let("im_new", e.fld(e.v("im"), "new")))
    top.append(e.let("vm", e.call(e.fld(e.v("idmap"), "type"), e.v("ints_t"))))
    top.append(e.let("vm_new", e.fld(e.v("vm"), "new")))
    top.append(e.let("vm_ref", e.fld(e.v("vm"), "ref")))
    top.append(e.let("vm_mut", e.fld(e.v("vm"), "mut")))
    # a record holding an idmap of owned values
    top.append(e.let("record", e.import_local("record", "record-llvm.atz")))
    top.append(
        e.let(
            "hr",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(e.p("fields", e.rec(e.p("m", e.fld(e.v("vm"), "type"))))),
            ),
        )
    )
    top.append(e.let("hr_new", e.fld(e.v("hr"), "new")))

    def lo(name):
        return e.lower(e.v(name))

    check = llvm_check(e, printf, lo)

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def got(v, id_):
        return opt_ptr_value(e, lo, method(v, "get", e.n(id_)))

    def got_len(v, id_):
        return e.match_of(
            method(v, "get", e.n(id_)),
            "p",
            None,
            e.p(
                "some",
                e.mb.as_(e.fld(tm.ptr_at(e, e.v("p"), e.n(0)), "len"), lo("t_usize")),
            ),
            e.p("none", e.mb.as_(e.n(ABSENT_LEN), lo("t_usize"))),
        )

    def at(m, id_, index):
        """Whether `index_of(id_)` is `some(index)`."""
        return e.match_of(
            method(m, "index_of", e.n(id_)),
            "i",
            None,
            e.p("some", e.eq(e.v("i"), e.n(index))),
            e.p("none", i1(False)),
        )

    def absent(m, id_):
        return e.match_of(
            method(m, "index_of", e.n(id_)),
            "i",
            None,
            e.p("some", i1(False)),
            e.p("none", i1(True)),
        )

    def i1(b):
        return e.mb.as_(e.b(b), lo("t_i1"))

    checks = [
        e.seq(
            e.let("a", e.call(lo("im_new"), e.tup())),
            check(e.eq(e.fld(e.v("a"), "len"), e.n(0))),
            check(absent("a", 5)),
            method("a", "put", e.n(30), e.n(300)),
            method("a", "put", e.n(10), e.n(100)),
            method("a", "put", e.n(20), e.n(200)),
            check(e.eq(e.fld(e.v("a"), "len"), e.n(3))),
            check(e.eq(method("a", "id_at", e.n(0)), e.n(10))),
            check(e.eq(method("a", "id_at", e.n(1)), e.n(20))),
            check(e.eq(method("a", "id_at", e.n(2)), e.n(30))),
            check(at("a", 20, 1)),
            check(absent("a", 25)),
            check(absent("a", 5)),
            check(e.eq(got("a", 20), e.n(200))),
            check(e.eq(got("a", 25), e.n(-1))),
            # an overwrite keeps one id
            method("a", "put", e.n(20), e.n(201)),
            check(e.eq(e.fld(e.v("a"), "len"), e.n(3))),
            check(e.eq(got("a", 20), e.n(201))),
            check(method("a", "remove", e.n(20))),
            check(e.not_(method("a", "remove", e.n(20)))),
            check(e.eq(e.fld(e.v("a"), "len"), e.n(2))),
            check(e.eq(method("a", "id_at", e.n(1)), e.n(30))),
            check(e.eq(got("a", 20), e.n(-1))),
            # owned values: taken by put, borrowed by get, dropped with the map
            e.let("b", e.call(lo("vm_new"), e.tup())),
            e.let("x", e.call(lo("ints_new"), e.tup())),
            method("x", "push", e.n(1)),
            method("x", "push", e.n(2)),
            method("b", "put", e.n(7), e.call(e.fld(e.v("x"), "move"), e.tup())),
            method("b", "put", e.n(3), e.call(lo("ints_new"), e.tup())),
            check(e.eq(e.fld(e.v("b"), "len"), e.n(2))),
            check(e.eq(method("b", "id_at", e.n(0)), e.n(3))),
            check(e.eq(got_len("b", 7), e.n(2))),
            check(e.eq(got_len("b", 3), e.n(0))),
            check(method("b", "remove", e.n(3))),
            check(e.eq(e.fld(e.v("b"), "len"), e.n(1))),
            # through borrows: mutable ones put and remove, a shared one reads
            e.call(e.fld(e.mb.as_(e.v("b"), lo("vm_mut")), "put"), e.tup(e.n(5), e.call(lo("ints_new"), e.tup()))),
            check(e.eq(e.fld(e.mb.as_(e.v("b"), lo("vm_mut")), "len"), e.n(2))),
            check(e.eq(e.call(e.fld(e.mb.as_(e.v("b"), lo("vm_mut")), "id_at"), e.n(0)), e.n(5))),
            check(e.call(e.fld(e.mb.as_(e.v("b"), lo("vm_mut")), "remove"), e.n(5))),
            e.let("br", e.mb.as_(e.v("b"), lo("vm_ref"))),
            check(e.eq(e.fld(e.v("br"), "len"), e.n(1))),
            check(at("br", 7, 0)),
            check(e.eq(got_len("br", 7), e.n(2))),
            # an idmap in a record field: its in-place use
            e.let("h", e.call(lo("hr_new"), e.rec(e.p("m", e.call(lo("vm_new"), e.tup()))))),
            e.call(e.fld(e.fld(e.v("h"), "m"), "put"), e.tup(e.n(4), e.call(lo("ints_new"), e.tup()))),
            check(e.eq(e.fld(e.fld(e.v("h"), "m"), "len"), e.n(1))),
            check(e.eq(e.call(e.fld(e.fld(e.v("h"), "m"), "id_at"), e.n(0)), e.n(4))),
        )
    ]
    llvm_finish(e, top, checks)
    return top
