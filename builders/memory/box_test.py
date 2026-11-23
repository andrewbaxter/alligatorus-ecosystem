"""box-test.atz: an llvm app over box-, shared- and cell-llvm.atz. The element is a
record `{a: block, n: i32}` whose `block` is a destructor.atz type over `ptr(void)` counting its destroys into a
zeroed global. The app exits with 0, else the number of the first check that failed:
- a box of the record: `n` read through `get()` (5), assigned in place and read again (7), the block assigned in
  place (the old one destroyed at once: 1), the box dropped (its record's block: 2);
- a box moved to another binding: dropped once (3);
- a box of an i32: assigned through `get()` and read back (nothing drops);
- a box of a box of the record: the inner record's `n` read through both `get()`s, the outer box dropped (4);
- a shared record cloned twice (one clone dropped early): `n` read through two owners, nothing destroyed while an
  owner lives (4 still), the last owner's drop destroys the block once (5);
- a cell of the record: two readers at once (`n` 3 through both), then a writer assigning `n` (4), then a reader
  seeing it, the cell dropped (6); a reader and a writer one after another in a loop (each guard released at the end
  of its round);
- a shared cell (the editor's state shape): a writer through one owner, a reader through another seeing the write,
  the last owner's drop (7).
`ERRS` must fail to compile; `TRAPS` must trap: a writer while a reader lives (`rw`), a
reader while a writer lives (`wr`), two writers (`ww`).
"""

from .. import target_mb as tm

from ..llvm.app import typed_func_dep
from ..root_mode import APP, platform_let, root_mode_finish

# modules that must fail to compile: a box of a borrow type (`borrow_elem`: a stored reference carries a
# lifetime level), a shared value's element assigned through `get()` (`shared_set`: owners only share it), a box's
# element assigned through a shared borrow of the box (`ref_set`), a cell's element assigned through a reader
# (`reader_set`), a cell moved while a guard over it lives (`guard_move`: the guard holds a loan on it)
ERRS = ["borrow_elem", "shared_set", "ref_set", "reader_set", "guard_move"]
TRAPS = ["rw", "wr", "ww"]


def _lo(builder, name):
    return builder.lower(builder.use(name))


def module(builder, err=None):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("heap", builder.import_local("libc", "libc-hosted.atz")))
    lib = builder.use("llvm")
    for t in ["i32", "void"]:
        top.append(builder.let("t_" + t, builder.field(lib, t)))
    top.append(builder.let("t_pv", builder.call(builder.field(lib, "ptr"), builder.use("t_void"))))
    top.append(builder.let("t_pi32", builder.call(builder.field(lib, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(lib, "ptr_cast")))
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(lib, "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder,
                _lo(builder, "ptr_cast"),
                builder.call(_lo(builder, "count"), builder.tuple()),
                _lo(builder, "t_pi32"),
            ),
            builder.number(0),
        )

    top.append(
        typed_func_dep(
            builder,
            lib,
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lo(builder, "heap"), "free"), builder.use("p")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for f in ["type", "own", "ref"]:
        top.append(builder.let("blk_" + f, builder.field(builder.use("blk"), f)))
    top.append(
        builder.let(
            "rec_t",
            builder.call(
                builder.field(lib, "record"),
                builder.record(builder.entry("a", builder.use("blk_type")), builder.entry("n", builder.use("t_i32"))),
            ),
        )
    )
    top.append(builder.let("box", builder.import_local("box", "box-llvm.atz")))
    top.append(builder.let("br", builder.call(builder.field(builder.use("box"), "type"), builder.use("rec_t"))))
    top.append(builder.let("bi", builder.call(builder.field(builder.use("box"), "type"), builder.use("t_i32"))))
    top.append(
        builder.let(
            "bb", builder.call(builder.field(builder.use("box"), "type"), builder.field(builder.use("br"), "type"))
        )
    )
    top.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    top.append(builder.let("sr", builder.call(builder.field(builder.use("shared"), "type"), builder.use("rec_t"))))
    top.append(builder.let("cellm", builder.import_local("cell", "cell-llvm.atz")))
    top.append(builder.let("cr", builder.call(builder.field(builder.use("cellm"), "type"), builder.use("rec_t"))))
    top.append(
        builder.let(
            "sc", builder.call(builder.field(builder.use("shared"), "type"), builder.field(builder.use("cr"), "type"))
        )
    )
    if err == "borrow_elem":
        top.append(builder.let("bad", builder.call(builder.field(builder.use("box"), "type"), builder.use("blk_ref"))))

    def i32(n):
        return builder.module_builder.as_(builder.number(n), _lo(builder, "t_i32"))

    def block():
        # the test's counted resource: a block adopted by the destructor type under test
        return builder.module_builder.as_(
            builder.call(builder.field(_lo(builder, "heap"), "malloc"), builder.number(16)), _lo(builder, "blk_own")
        )

    def row(n):
        return builder.module_builder.as_(
            builder.record(builder.entry("a", block()), builder.entry("n", i32(n))), _lo(builder, "rec_t")
        )

    def new(lib_, x):
        return builder.call(builder.lower(builder.field(builder.use(lib_), "new")), x)

    def get(v):
        return builder.call(builder.field(v, "get"), builder.tuple())

    numbers = iter(range(1, 100))

    def check(cond):
        """The first failed check's number is the status."""
        number = next(numbers)
        return builder.if_only(
            builder.module_builder.operator_and(
                builder.not_(cond), builder.equal(builder.use("fails"), builder.number(0))
            ),
            builder.module_builder.set(builder.use("fails"), i32(number)),
        )

    def destroyed(n):
        return check(builder.equal(cell(), builder.number(n)))

    stmts = [
        builder.let("fails", i32(0)),
        builder.sequence(
            builder.let("b", new("br", row(5))),
            check(builder.equal(builder.field(get(builder.use("b")), "n"), builder.number(5))),
            builder.module_builder.set(builder.field(get(builder.use("b")), "n"), i32(7)),
            check(builder.equal(builder.field(get(builder.use("b")), "n"), builder.number(7))),
            destroyed(0),
            builder.module_builder.set(builder.field(get(builder.use("b")), "a"), block()),
            destroyed(1),
        ),
        destroyed(2),
        builder.sequence(
            builder.let("b", new("br", row(1))),
            builder.let("m", builder.call(builder.field(builder.use("b"), "move"), builder.tuple())),
        ),
        destroyed(3),
        builder.sequence(
            builder.let("i", new("bi", i32(5))),
            builder.module_builder.set(get(builder.use("i")), i32(6)),
            check(builder.equal(get(builder.use("i")), builder.number(6))),
        ),
        destroyed(3),
        builder.sequence(
            builder.let("o", new("bb", new("br", row(4)))),
            check(builder.equal(builder.field(get(get(builder.use("o"))), "n"), builder.number(4))),
        ),
        destroyed(4),
    ]

    def clone(lib_, r):
        return builder.call(builder.lower(builder.field(builder.use(lib_), "clone")), r)

    def guard(kind, c):
        return builder.call(builder.lower(builder.field(builder.use("cr"), kind)), c)

    loop = builder.lower(builder.field(lib, "loop"))
    stmts += [
        builder.sequence(
            builder.let("s", new("sr", row(9))),
            builder.let("s2", clone("sr", builder.use("s"))),
            builder.sequence(builder.let("s3", clone("sr", builder.use("s2")))),
            check(builder.equal(builder.field(get(builder.use("s")), "n"), builder.number(9))),
            check(builder.equal(builder.field(get(builder.use("s2")), "n"), builder.number(9))),
            destroyed(4),
        ),
        destroyed(5),
        builder.sequence(
            builder.let("c", new("cr", row(3))),
            builder.sequence(
                builder.let("r1", guard("read", builder.use("c"))),
                builder.let("r2", guard("read", builder.use("c"))),
                check(builder.equal(builder.field(get(builder.use("r1")), "n"), builder.number(3))),
                check(builder.equal(builder.field(get(builder.use("r2")), "n"), builder.number(3))),
            ),
            builder.sequence(
                builder.let("w", guard("write", builder.use("c"))),
                builder.module_builder.set(builder.field(get(builder.use("w")), "n"), i32(4)),
            ),
            builder.sequence(
                builder.let("r", guard("read", builder.use("c"))),
                check(builder.equal(builder.field(get(builder.use("r")), "n"), builder.number(4))),
            ),
            builder.let("i", i32(0)),
            builder.module_builder.labeled(
                "rounds",
                builder.foreach(
                    loop,
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.equal(builder.use("i"), builder.number(3)),
                            builder.module_builder.return_label("rounds"),
                        ),
                        builder.sequence(
                            builder.let("r", guard("read", builder.use("c"))),
                            check(builder.equal(builder.field(get(builder.use("r")), "n"), builder.number(4))),
                        ),
                        builder.sequence(
                            builder.let("w", guard("write", builder.use("c"))),
                            builder.module_builder.set(builder.field(get(builder.use("w")), "n"), i32(4)),
                        ),
                        builder.module_builder.set(
                            builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                        ),
                    ),
                ),
            ),
            destroyed(5),
        ),
        destroyed(6),
        builder.sequence(
            builder.let("t", new("sc", new("cr", row(1)))),
            builder.let("t2", clone("sc", builder.use("t"))),
            builder.sequence(
                builder.let("w", guard("write", get(builder.use("t2")))),
                builder.module_builder.set(builder.field(get(builder.use("w")), "n"), i32(8)),
            ),
            builder.sequence(
                builder.let("r", guard("read", get(builder.use("t")))),
                check(builder.equal(builder.field(get(builder.use("r")), "n"), builder.number(8))),
            ),
            destroyed(6),
        ),
        destroyed(7),
    ]
    if err in TRAPS:
        first, second = {"rw": ("read", "write"), "wr": ("write", "read"), "ww": ("write", "write")}[err]
        stmts = [
            builder.let("fails", i32(0)),
            builder.let("c", new("cr", row(1))),
            builder.let("g1", guard(first, builder.use("c"))),
            builder.let("g2", guard(second, builder.use("c"))),
        ]
    if err == "reader_set":
        stmts = [
            builder.let("fails", i32(0)),
            builder.let("c", new("cr", row(1))),
            builder.let("r", guard("read", builder.use("c"))),
            builder.module_builder.set(builder.field(get(builder.use("r")), "n"), i32(2)),
        ]
    if err == "guard_move":
        stmts = [
            builder.let("fails", i32(0)),
            builder.let("c", new("cr", row(1))),
            builder.let("r", guard("read", builder.use("c"))),
            builder.let("m", builder.call(builder.field(builder.use("c"), "move"), builder.tuple())),
            check(builder.equal(builder.field(get(builder.use("r")), "n"), builder.number(1))),
        ]
    if err == "shared_set":
        stmts = [
            builder.let("fails", i32(0)),
            builder.let("s", new("sr", row(1))),
            builder.module_builder.set(builder.field(get(builder.use("s")), "n"), i32(2)),
        ]
    if err == "ref_set":
        stmts = [
            builder.let("fails", i32(0)),
            builder.let("b", new("br", row(1))),
            builder.let("r", builder.module_builder.as_(builder.use("b"), builder.field(_lo(builder, "br"), "ref"))),
            builder.module_builder.set(builder.field(get(builder.use("r")), "n"), i32(2)),
        ]
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(lib, "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry(
                        "body", builder.stage(builder.sequence(*stmts, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
