"""idmap-test.atz: an llvm app (built for Linux and WASI, a file per triple) exercising idmap-llvm.atz (`fail N`
printed per failed check) with i32 values and with owned values (vec(i32)), through owners, borrows and a record field
(an idmap stored in a record's layout); its exit status is the number of failed checks."""

from .. import target_mb as tm
from ..llvm.app import llvm_check, llvm_finish, llvm_setup, llvm_top, opt_ptr_value
from .idmap import FILE

# got_len's length of an absent value: no stored vec is that long
ABSENT_LENGTH = 1000


def module(builder):
    setup = []
    llvm_setup(builder, setup)
    setup.append(builder.let("t_i1", builder.field(builder.use("llvm"), "i1")))
    setup.append(builder.let("t_usize", builder.field(builder.use("llvm"), "usize")))
    setup.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    # the owned value type, a constant for the idmap over it
    setup.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    setup.append(builder.let("ints", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_i32"))))
    setup.append(builder.let("ints_t", builder.field(builder.use("ints"), "type")))
    setup.append(builder.let("ints_new", builder.field(builder.use("ints"), "new")))

    top = []
    printf = llvm_top(builder, top, setup)
    top.append(builder.let("idmap", builder.import_local("idmap", FILE)))
    top.append(builder.let("im", builder.call(builder.field(builder.use("idmap"), "type"), builder.use("t_i32"))))
    top.append(builder.let("im_new", builder.field(builder.use("im"), "new")))
    top.append(builder.let("vm", builder.call(builder.field(builder.use("idmap"), "type"), builder.use("ints_t"))))
    top.append(builder.let("vm_new", builder.field(builder.use("vm"), "new")))
    top.append(builder.let("vm_ref", builder.field(builder.use("vm"), "ref")))
    top.append(builder.let("vm_mut", builder.field(builder.use("vm"), "mut")))
    # a record holding an idmap of owned values
    top.append(builder.let("record", builder.import_local("record", "record-llvm.atz")))
    top.append(
        builder.let(
            "hr",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields", builder.record(builder.entry("m", builder.field(builder.use("vm"), "type")))
                    )
                ),
            ),
        )
    )
    top.append(builder.let("hr_new", builder.field(builder.use("hr"), "new")))

    def lower_use(name):
        return builder.lower(builder.use(name))

    check = llvm_check(builder, printf, lower_use)

    def method(binding, name, *arguments):
        return builder.call(
            builder.field(builder.use(binding), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def got(binding, id_):
        return opt_ptr_value(builder, lower_use, method(binding, "get", builder.number(id_)))

    def got_length(binding, id_):
        return builder.match_of(
            method(binding, "get", builder.number(id_)),
            "p",
            None,
            builder.entry(
                "some",
                builder.module_builder.as_(
                    builder.field(tm.pointer_at(builder, builder.use("p"), builder.number(0)), "len"),
                    lower_use("t_usize"),
                ),
            ),
            builder.entry("none", builder.module_builder.as_(builder.number(ABSENT_LENGTH), lower_use("t_usize"))),
        )

    def at(binding, id_, index):
        """Whether `index_of(id_)` is `some(index)`."""
        return builder.match_of(
            method(binding, "index_of", builder.number(id_)),
            "i",
            None,
            builder.entry("some", builder.equal(builder.use("i"), builder.number(index))),
            builder.entry("none", i1(False)),
        )

    def absent(binding, id_):
        return builder.match_of(
            method(binding, "index_of", builder.number(id_)),
            "i",
            None,
            builder.entry("some", i1(False)),
            builder.entry("none", i1(True)),
        )

    def i1(flag):
        return builder.module_builder.as_(builder.boolean(flag), lower_use("t_i1"))

    checks = [
        builder.sequence(
            builder.let("a", builder.call(lower_use("im_new"), builder.tuple())),
            check(builder.equal(builder.field(builder.use("a"), "len"), builder.number(0))),
            check(absent("a", 5)),
            method("a", "put", builder.number(30), builder.number(300)),
            method("a", "put", builder.number(10), builder.number(100)),
            method("a", "put", builder.number(20), builder.number(200)),
            check(builder.equal(builder.field(builder.use("a"), "len"), builder.number(3))),
            check(builder.equal(method("a", "id_at", builder.number(0)), builder.number(10))),
            check(builder.equal(method("a", "id_at", builder.number(1)), builder.number(20))),
            check(builder.equal(method("a", "id_at", builder.number(2)), builder.number(30))),
            check(at("a", 20, 1)),
            check(absent("a", 25)),
            check(absent("a", 5)),
            check(builder.equal(got("a", 20), builder.number(200))),
            check(builder.equal(got("a", 25), builder.number(-1))),
            # an overwrite keeps one id
            method("a", "put", builder.number(20), builder.number(201)),
            check(builder.equal(builder.field(builder.use("a"), "len"), builder.number(3))),
            check(builder.equal(got("a", 20), builder.number(201))),
            check(method("a", "remove", builder.number(20))),
            check(builder.not_(method("a", "remove", builder.number(20)))),
            check(builder.equal(builder.field(builder.use("a"), "len"), builder.number(2))),
            check(builder.equal(method("a", "id_at", builder.number(1)), builder.number(30))),
            check(builder.equal(got("a", 20), builder.number(-1))),
            # owned values: taken by put, borrowed by get, dropped with the map
            builder.let("b", builder.call(lower_use("vm_new"), builder.tuple())),
            builder.let("x", builder.call(lower_use("ints_new"), builder.tuple())),
            method("x", "push", builder.number(1)),
            method("x", "push", builder.number(2)),
            method(
                "b", "put", builder.number(7), builder.call(builder.field(builder.use("x"), "move"), builder.tuple())
            ),
            method("b", "put", builder.number(3), builder.call(lower_use("ints_new"), builder.tuple())),
            check(builder.equal(builder.field(builder.use("b"), "len"), builder.number(2))),
            check(builder.equal(method("b", "id_at", builder.number(0)), builder.number(3))),
            check(builder.equal(got_length("b", 7), builder.number(2))),
            check(builder.equal(got_length("b", 3), builder.number(0))),
            check(method("b", "remove", builder.number(3))),
            check(builder.equal(builder.field(builder.use("b"), "len"), builder.number(1))),
            # through borrows: mutable ones put and remove, a shared one reads
            builder.call(
                builder.field(builder.module_builder.as_(builder.use("b"), lower_use("vm_mut")), "put"),
                builder.tuple(builder.number(5), builder.call(lower_use("ints_new"), builder.tuple())),
            ),
            check(
                builder.equal(
                    builder.field(builder.module_builder.as_(builder.use("b"), lower_use("vm_mut")), "len"),
                    builder.number(2),
                )
            ),
            check(
                builder.equal(
                    builder.call(
                        builder.field(builder.module_builder.as_(builder.use("b"), lower_use("vm_mut")), "id_at"),
                        builder.number(0),
                    ),
                    builder.number(5),
                )
            ),
            check(
                builder.call(
                    builder.field(builder.module_builder.as_(builder.use("b"), lower_use("vm_mut")), "remove"),
                    builder.number(5),
                )
            ),
            builder.let("br", builder.module_builder.as_(builder.use("b"), lower_use("vm_ref"))),
            check(builder.equal(builder.field(builder.use("br"), "len"), builder.number(1))),
            check(at("br", 7, 0)),
            check(builder.equal(got_length("br", 7), builder.number(2))),
            # an idmap in a record field: its in-place use
            builder.let(
                "h",
                builder.call(
                    lower_use("hr_new"),
                    builder.record(builder.entry("m", builder.call(lower_use("vm_new"), builder.tuple()))),
                ),
            ),
            builder.call(
                builder.field(builder.field(builder.use("h"), "m"), "put"),
                builder.tuple(builder.number(4), builder.call(lower_use("ints_new"), builder.tuple())),
            ),
            check(builder.equal(builder.field(builder.field(builder.use("h"), "m"), "len"), builder.number(1))),
            check(
                builder.equal(
                    builder.call(builder.field(builder.field(builder.use("h"), "m"), "id_at"), builder.number(0)),
                    builder.number(4),
                )
            ),
        )
    ]
    llvm_finish(builder, top, checks)
    return top
