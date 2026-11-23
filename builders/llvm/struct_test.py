"""struct-test.atz: an llvm app exercising a composite as a struct in memory through a pointer to it:
`p.name` on a `ptr(record)` is the field's place (load/store with the field type's own instruction, an `i1`
a byte), fields sit at C offsets (by alignment, in canonical key order), a nested record and a tuple field are
places too, and a tuple field assigns whole. The app exits with the number of failed checks (19)."""

from .. import target_mb as tm
from .app import AppTest

BLOCKS = [("sblk", "s_t"), ("nblk", "n_t"), ("tblk", "t_t"), ("cell", "t_i32")]


def _types(builder, app):
    """The record types and the pointer types."""
    lib = app.lib_v()
    app.let("ptr_cast", builder.field(lib, "ptr_cast"))
    app.let(
        "s_t",
        builder.call(
            builder.field(lib, "record"),
            builder.record(
                builder.entry("a", builder.use("t_i1")),
                builder.entry("b", builder.use("t_i32")),
                builder.entry("c", builder.use("t_f64")),
                builder.entry("d", builder.use("t_pi32")),
            ),
        ),
    )
    app.let(
        "n_t",
        builder.call(
            builder.field(lib, "record"),
            builder.record(builder.entry("inner", builder.use("s_t")), builder.entry("z", builder.use("t_i32"))),
        ),
    )
    app.let(
        "pair_t", builder.call(builder.field(lib, "tuple"), builder.tuple(builder.use("t_i32"), builder.use("t_i32")))
    )
    app.let(
        "t_t",
        builder.call(
            builder.field(lib, "record"),
            builder.record(builder.entry("t", builder.use("pair_t")), builder.entry("w", builder.use("t_i32"))),
        ),
    )
    for name in ["s_t", "n_t", "t_t", "f64", "u8"]:
        app.ptr("t_p" + name.replace("_t", ""), name if name.endswith("_t") else "t_" + name)


def _checks(builder, lower_use, check):
    def field_of(base, name):
        return builder.module_builder.field(base, builder.string(name))

    def element_at(base, index):
        return tm.pointer_at(builder, base, builder.number(index))

    def block(name, to):
        return tm.convert(builder, lower_use("ptr_cast"), builder.call(lower_use(name), builder.tuple()), lower_use(to))

    def view(name, to):
        return block(name, to)

    one = builder.use("one")
    return [
        builder.let("one", builder.module_builder.as_(builder.number(1), lower_use("t_i32"))),
        builder.let("p", block("sblk", "t_ps")),
        builder.let("q", block("cell", "t_pi32")),
        # scalar fields through the pointer: each a place with its own load/store
        builder.module_builder.set(field_of(element_at(builder.use("p"), 0), "b"), builder.number(7)),
        builder.module_builder.set(field_of(element_at(builder.use("p"), 0), "c"), builder.number(2.5)),
        builder.module_builder.set(
            field_of(element_at(builder.use("p"), 0), "a"), builder.equal(one, builder.number(1))
        ),
        builder.module_builder.set(field_of(element_at(builder.use("p"), 0), "d"), builder.use("q")),
        check(builder.equal(field_of(element_at(builder.use("p"), 0), "b"), builder.number(7))),
        check(builder.equal(field_of(element_at(builder.use("p"), 0), "c"), builder.number(2.5))),
        check(field_of(element_at(builder.use("p"), 0), "a")),
        check(builder.equal(field_of(element_at(builder.use("p"), 0), "d"), builder.use("q"))),
        # C offsets in canonical key order: a at 0 (one byte), b at 4, c at 8
        check(builder.equal(element_at(view("sblk", "t_pu8"), 0), builder.number(1))),
        check(builder.equal(element_at(view("sblk", "t_pi32"), 1), builder.number(7))),
        check(builder.equal(element_at(view("sblk", "t_pf64"), 1), builder.number(2.5))),
        # writing through the raw view reads back through the field
        builder.module_builder.set(element_at(view("sblk", "t_pi32"), 1), builder.number(11)),
        check(builder.equal(field_of(element_at(builder.use("p"), 0), "b"), builder.number(11))),
        # a nested record: its fields are places inside the outer one; z follows the 24-byte inner at 24
        builder.let("pn", block("nblk", "t_pn")),
        builder.module_builder.set(
            field_of(field_of(element_at(builder.use("pn"), 0), "inner"), "b"), builder.number(3)
        ),
        builder.module_builder.set(
            field_of(field_of(element_at(builder.use("pn"), 0), "inner"), "c"), builder.number(1.5)
        ),
        builder.module_builder.set(field_of(element_at(builder.use("pn"), 0), "z"), builder.number(9)),
        check(builder.equal(field_of(field_of(element_at(builder.use("pn"), 0), "inner"), "b"), builder.number(3))),
        check(builder.equal(field_of(element_at(builder.use("pn"), 0), "z"), builder.number(9))),
        check(builder.equal(element_at(view("nblk", "t_pi32"), 1), builder.number(3))),
        check(builder.equal(element_at(view("nblk", "t_pf64"), 1), builder.number(1.5))),
        check(builder.equal(element_at(view("nblk", "t_pi32"), 6), builder.number(9))),
        # a tuple field: its components are places (t.0 at 0, t.1 at 4, w at 8); assigned whole too
        builder.let("pt", block("tblk", "t_pt")),
        builder.module_builder.set(
            builder.module_builder.field(field_of(element_at(builder.use("pt"), 0), "t"), builder.number(1)),
            builder.number(5),
        ),
        builder.module_builder.set(
            builder.module_builder.field(field_of(element_at(builder.use("pt"), 0), "t"), builder.number(0)),
            builder.number(4),
        ),
        builder.module_builder.set(field_of(element_at(builder.use("pt"), 0), "w"), builder.number(6)),
        check(
            builder.equal(
                builder.module_builder.field(field_of(element_at(builder.use("pt"), 0), "t"), builder.number(1)),
                builder.number(5),
            )
        ),
        check(builder.equal(element_at(view("tblk", "t_pi32"), 0), builder.number(4))),
        check(builder.equal(element_at(view("tblk", "t_pi32"), 1), builder.number(5))),
        check(builder.equal(element_at(view("tblk", "t_pi32"), 2), builder.number(6))),
        builder.module_builder.set(
            field_of(element_at(builder.use("pt"), 0), "t"),
            builder.module_builder.as_(builder.tuple(builder.number(8), builder.number(9)), lower_use("pair_t")),
        ),
        check(builder.equal(element_at(view("tblk", "t_pi32"), 1), builder.number(9))),
        check(builder.equal(field_of(element_at(builder.use("pt"), 0), "w"), builder.number(6))),
    ]


def module(builder):
    app = AppTest(builder)
    for primitive in ["i1", "f64", "u8"]:
        app.prim(primitive)
    app.ptr("t_pi32", "t_i32")
    _types(builder, app)
    for name, type_name in BLOCKS:
        app.block(name, type_name)
    check = app.lower()
    return app.finish(_checks(builder, app.lo, check))
