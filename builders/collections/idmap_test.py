"""idmap_test.atz: an llvm app (built for Linux and WASI, a file per triple) exercising idmap_llvm.atz (`fail N`
printed per failed check) with i32 values and with owned values (vec(i32)), through owners, borrows and a record field
(an idmap stored in a record's layout); its exit status is the number of failed checks."""

from .. import target_builder
from ..llvm.app import llvm_check, llvm_finish, llvm_setup, llvm_top_start, option_pointer_value
from .idmap import FILE

# got_len's length of an absent value: no stored vec is that long
ABSENT_LENGTH = 1000


def module(builder):
    setup = []
    llvm_setup(builder, setup)
    setup.append(builder.let("type_i1", builder.field(builder.use("llvm"), "i1")))
    setup.append(builder.let("type_usize", builder.field(builder.use("llvm"), "usize")))
    setup.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    # the owned value type, a constant for the idmap over it
    setup.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    setup.append(builder.let("ints", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_i32"))))
    setup.append(builder.let("ints_type", builder.field(builder.use("ints"), "type")))
    setup.append(builder.let("ints_new", builder.field(builder.use("ints"), "new")))

    top = []
    printf = llvm_top_start(builder, top, setup)
    top.append(builder.let("idmap", builder.import_local("idmap", FILE)))
    top.append(
        builder.let("number_map", builder.call(builder.field(builder.use("idmap"), "type"), builder.use("type_i32")))
    )
    top.append(builder.let("number_map_new", builder.field(builder.use("number_map"), "new")))
    top.append(
        builder.let("vector_map", builder.call(builder.field(builder.use("idmap"), "type"), builder.use("ints_type")))
    )
    top.append(builder.let("vector_map_new", builder.field(builder.use("vector_map"), "new")))
    top.append(builder.let("vector_map_ref", builder.field(builder.use("vector_map"), "ref")))
    top.append(builder.let("vector_map_mut", builder.field(builder.use("vector_map"), "mut")))
    # a record holding an idmap of owned values
    top.append(builder.let("record", builder.import_local("record", "record_llvm.atz")))
    top.append(
        builder.let(
            "holder_record",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields", builder.record(builder.entry("map", builder.field(builder.use("vector_map"), "type")))
                    )
                ),
            ),
        )
    )
    top.append(builder.let("holder_record_new", builder.field(builder.use("holder_record"), "new")))

    def lower_use(name):
        return builder.lower(builder.use(name))

    check = llvm_check(builder, printf, lower_use)

    def method(binding, name, *arguments):
        return builder.call(
            builder.field(builder.use(binding), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def got(binding, id_):
        return option_pointer_value(builder, lower_use, method(binding, "get", builder.number(id_)))

    def got_length(binding, id_):
        return builder.match_of(
            method(binding, "get", builder.number(id_)),
            "pointer",
            None,
            builder.entry(
                "some",
                builder.module_builder.as_(
                    builder.field(target_builder.pointer_at(builder, builder.use("pointer"), builder.number(0)), "len"),
                    lower_use("type_usize"),
                ),
            ),
            builder.entry("none", builder.module_builder.as_(builder.number(ABSENT_LENGTH), lower_use("type_usize"))),
        )

    def at(binding, id_, index):
        """Whether `index_of(id_)` is `some(index)`."""
        return builder.match_of(
            method(binding, "index_of", builder.number(id_)),
            "index",
            None,
            builder.entry("some", builder.equal(builder.use("index"), builder.number(index))),
            builder.entry("none", i1(False)),
        )

    def absent(binding, id_):
        return builder.match_of(
            method(binding, "index_of", builder.number(id_)),
            "index",
            None,
            builder.entry("some", i1(False)),
            builder.entry("none", i1(True)),
        )

    def i1(flag):
        return builder.module_builder.as_(builder.boolean(flag), lower_use("type_i1"))

    checks = [
        builder.sequence(
            builder.let("numbers", builder.call(lower_use("number_map_new"), builder.tuple())),
            check(builder.equal(builder.field(builder.use("numbers"), "len"), builder.number(0))),
            check(absent("numbers", 5)),
            method("numbers", "put", builder.number(30), builder.number(300)),
            method("numbers", "put", builder.number(10), builder.number(100)),
            method("numbers", "put", builder.number(20), builder.number(200)),
            check(builder.equal(builder.field(builder.use("numbers"), "len"), builder.number(3))),
            check(builder.equal(method("numbers", "id_at", builder.number(0)), builder.number(10))),
            check(builder.equal(method("numbers", "id_at", builder.number(1)), builder.number(20))),
            check(builder.equal(method("numbers", "id_at", builder.number(2)), builder.number(30))),
            check(at("numbers", 20, 1)),
            check(absent("numbers", 25)),
            check(absent("numbers", 5)),
            check(builder.equal(got("numbers", 20), builder.number(200))),
            check(builder.equal(got("numbers", 25), builder.number(-1))),
            # an overwrite keeps one id
            method("numbers", "put", builder.number(20), builder.number(201)),
            check(builder.equal(builder.field(builder.use("numbers"), "len"), builder.number(3))),
            check(builder.equal(got("numbers", 20), builder.number(201))),
            check(method("numbers", "remove", builder.number(20))),
            check(builder.not_(method("numbers", "remove", builder.number(20)))),
            check(builder.equal(builder.field(builder.use("numbers"), "len"), builder.number(2))),
            check(builder.equal(method("numbers", "id_at", builder.number(1)), builder.number(30))),
            check(builder.equal(got("numbers", 20), builder.number(-1))),
            # owned values: taken by put, borrowed by get, dropped with the map
            builder.let("vectors", builder.call(lower_use("vector_map_new"), builder.tuple())),
            builder.let("vector", builder.call(lower_use("ints_new"), builder.tuple())),
            method("vector", "push", builder.number(1)),
            method("vector", "push", builder.number(2)),
            method(
                "vectors",
                "put",
                builder.number(7),
                builder.call(builder.field(builder.use("vector"), "move"), builder.tuple()),
            ),
            method("vectors", "put", builder.number(3), builder.call(lower_use("ints_new"), builder.tuple())),
            check(builder.equal(builder.field(builder.use("vectors"), "len"), builder.number(2))),
            check(builder.equal(method("vectors", "id_at", builder.number(0)), builder.number(3))),
            check(builder.equal(got_length("vectors", 7), builder.number(2))),
            check(builder.equal(got_length("vectors", 3), builder.number(0))),
            check(method("vectors", "remove", builder.number(3))),
            check(builder.equal(builder.field(builder.use("vectors"), "len"), builder.number(1))),
            # through borrows: mutable ones put and remove, a shared one reads
            builder.call(
                builder.field(builder.module_builder.as_(builder.use("vectors"), lower_use("vector_map_mut")), "put"),
                builder.tuple(builder.number(5), builder.call(lower_use("ints_new"), builder.tuple())),
            ),
            check(
                builder.equal(
                    builder.field(
                        builder.module_builder.as_(builder.use("vectors"), lower_use("vector_map_mut")), "len"
                    ),
                    builder.number(2),
                )
            ),
            check(
                builder.equal(
                    builder.call(
                        builder.field(
                            builder.module_builder.as_(builder.use("vectors"), lower_use("vector_map_mut")), "id_at"
                        ),
                        builder.number(0),
                    ),
                    builder.number(5),
                )
            ),
            check(
                builder.call(
                    builder.field(
                        builder.module_builder.as_(builder.use("vectors"), lower_use("vector_map_mut")), "remove"
                    ),
                    builder.number(5),
                )
            ),
            builder.let(
                "vectors_borrow", builder.module_builder.as_(builder.use("vectors"), lower_use("vector_map_ref"))
            ),
            check(builder.equal(builder.field(builder.use("vectors_borrow"), "len"), builder.number(1))),
            check(at("vectors_borrow", 7, 0)),
            check(builder.equal(got_length("vectors_borrow", 7), builder.number(2))),
            # an idmap in a record field: its in-place use
            builder.let(
                "holder",
                builder.call(
                    lower_use("holder_record_new"),
                    builder.record(builder.entry("map", builder.call(lower_use("vector_map_new"), builder.tuple()))),
                ),
            ),
            builder.call(
                builder.field(builder.field(builder.use("holder"), "map"), "put"),
                builder.tuple(builder.number(4), builder.call(lower_use("ints_new"), builder.tuple())),
            ),
            check(builder.equal(builder.field(builder.field(builder.use("holder"), "map"), "len"), builder.number(1))),
            check(
                builder.equal(
                    builder.call(
                        builder.field(builder.field(builder.use("holder"), "map"), "id_at"), builder.number(0)
                    ),
                    builder.number(4),
                )
            ),
        )
    ]
    llvm_finish(builder, top, checks)
    return top
