"""struct-decl-test.atz / struct-decl-err.atz: llvm apps exercising declared records (`record_declare` then
`record_impl`): a linked node whose field is a pointer to its own type, two mutually referencing records, and (the
err module) a field read on a record declared but not implemented, the build error. The app exits with the number of
failed checks (7)."""

from .. import target_mb as tm
from .app import AppTest

ERR = "err"
BLOCKS = [("n1", "node"), ("n2", "node"), ("ba", "ra"), ("bb", "rb")]


def _types(builder, app, implement):
    """The declared records and their pointer types; `implement` gives them their fields (the err module skips
    `node`'s)."""
    lib = app.lib_v()
    app.let("ptr_cast", builder.field(lib, "ptr_cast"))
    for name in ["node", "ra", "rb"]:
        app.let(name, builder.call(builder.field(lib, "record_declare"), builder.string(name)))
        app.ptr("t_p" + name, name)

    def impl(name, fields):
        app.setup.append(
            builder.call(
                builder.field(lib, "record_impl"),
                builder.record(
                    builder.entry("rec", builder.use(name)), builder.entry("fields", builder.record(*fields))
                ),
            )
        )

    if implement:
        impl("node", [builder.entry("next", builder.use("t_pnode")), builder.entry("v", builder.use("t_i32"))])
    impl("ra", [builder.entry("pb", builder.use("t_prb")), builder.entry("x", builder.use("t_i32"))])
    impl("rb", [builder.entry("pa", builder.use("t_pra")), builder.entry("y", builder.use("t_i32"))])


def _checks(builder, lo, check, err):
    def fld(ptr, name):
        """Field `name` of the record the pointer `ptr` points at (its element 0)."""
        return builder.module_builder.field(tm.pointer_at(builder, ptr, builder.number(0)), builder.string(name))

    def block(name, to):
        return tm.convert(builder, lo("ptr_cast"), builder.call(lo(name), builder.tuple()), lo(to))

    p1, p2, pa, pb = builder.use("p1"), builder.use("p2"), builder.use("pa"), builder.use("pb")
    if err:
        return [builder.let("p1", block("n1", "t_pnode")), check(builder.equal(fld(p1, "v"), builder.number(1)))]
    return [
        builder.let("p1", block("n1", "t_pnode")),
        builder.let("p2", block("n2", "t_pnode")),
        # a self-referencing record: the pointer field is a place, and the pointee is read through it
        builder.module_builder.set(fld(p1, "v"), builder.number(1)),
        builder.module_builder.set(fld(p1, "next"), p2),
        builder.module_builder.set(fld(p2, "v"), builder.number(2)),
        builder.module_builder.set(fld(p2, "next"), p1),
        check(builder.equal(fld(p1, "next"), p2)),
        check(builder.equal(fld(fld(p1, "next"), "v"), builder.number(2))),
        check(builder.equal(fld(fld(fld(p1, "next"), "next"), "v"), builder.number(1))),
        check(builder.equal(fld(fld(p2, "next"), "v"), builder.number(1))),
        # two mutually referencing records
        builder.let("pa", block("ba", "t_pra")),
        builder.let("pb", block("bb", "t_prb")),
        builder.module_builder.set(fld(pa, "x"), builder.number(10)),
        builder.module_builder.set(fld(pa, "pb"), pb),
        builder.module_builder.set(fld(pb, "y"), builder.number(20)),
        builder.module_builder.set(fld(pb, "pa"), pa),
        check(builder.equal(fld(fld(pa, "pb"), "y"), builder.number(20))),
        check(builder.equal(fld(fld(pb, "pa"), "x"), builder.number(10))),
        check(builder.equal(fld(fld(fld(pa, "pb"), "pa"), "x"), builder.number(10))),
    ]


def module(builder, mode=None):
    app = AppTest(builder)
    _types(builder, app, mode != ERR)
    for name, ty_ in BLOCKS:
        app.block(name, ty_)
    check = app.lower()
    return app.finish(_checks(builder, app.lo, check, mode == ERR))
