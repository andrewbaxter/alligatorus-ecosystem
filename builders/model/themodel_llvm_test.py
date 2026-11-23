"""themodel-llvm-test.atz: the shapes model's (fixture.py) data structures on the llvm target, an llvm app printing
`fail N` per failed check, exiting with their count (25 checks): a struct of floats made from a record literal (fields
read and assigned), a struct holding another, a struct holding a list of structs, an option of text, bytes, bools, a
list of bytes and a map (its fields owned: the struct's drop frees them), union values made with the graph's
constructors and with `make`, read with `match`, and the recursive types: `Node{value, next: option(Node)}` (self
reference: `Node` is boxed, a chain of two nodes is read through the box and dropped with its root) and `A{b:
option(B)}`, `B{a: option(A)}` (mutual recursion: `A`, implemented first, is boxed; `B` is held by value).

The model is the shared fixture with int map keys (`string_keys=False`): llvm's byte vec has no hash aspect, so a
string cannot key a map there.
"""

from ..llvm.app import AppTest
from ..eco_mb import entry
from . import fixture, themodel, themodel_llvm

HANDLES = ["point", "circle", "polygon", "shape", "node", "a_", "b_"]


def module(builder):
    module_builder = builder.module_builder
    app = AppTest(builder)
    for primitive in ["f64", "u8", "i1", "i32", "i64", "usize"]:
        app.prim(primitive)
    check = app.lower()
    top = app.top
    lower_use = app.lo
    # the model, built one level up (its host objects are constants here)
    block = [builder.let("tm", builder.import_local("tm", themodel.FILE))]
    fixture.shapes(builder, block, "tm", string_keys=False)
    block.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in ["m", *HANDLES]])))
    top.append(builder.let("mk", builder.lower(builder.sequence(*block))))
    for binding_name in ["m", *HANDLES]:
        top.append(builder.let(binding_name, builder.field(builder.use("mk"), binding_name)))
    top.append(builder.let("tml", builder.import_local("tml", themodel_llvm.FILE)))
    top.append(builder.let("g", builder.call(builder.field(builder.use("tml"), "build"), builder.use("m"))))

    def field_ref(handle_name, i):
        return builder.call_method_no_argument(
            builder.call_method(
                builder.call_method_no_argument(builder.use(handle_name), "fields"), "get", builder.int_of(i)
            ),
            "type",
        )

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    for handle_name in ["point", "circle", "polygon", "node", "a_", "b_"]:
        top.append(
            builder.let(handle_name + "_t", builder.call_method(builder.use("g"), "type", builder.use(handle_name)))
        )
    for name, i in [("v_circle", 0), ("v_poly", 1), ("v_empty", 2)]:
        top.append(builder.let(name, variant(i)))
        top.append(builder.let("ctor_" + name[2:], builder.call_method(builder.use("g"), "ctor", builder.use(name))))
    top.append(builder.let("points", builder.call_method(builder.use("g"), "list", field_ref("polygon", 0))))
    top.append(builder.let("name_opt", builder.call_method(builder.use("g"), "option", field_ref("polygon", 1))))
    top.append(builder.let("tags", builder.call_method(builder.use("g"), "map", field_ref("polygon", 2))))
    top.append(builder.let("sizes", builder.call_method(builder.use("g"), "list", field_ref("polygon", 5))))
    top.append(builder.let("bytes", builder.call_method_no_argument(builder.use("g"), "bytes")))
    # the recursive fields: options of a box (Node, A) or of the struct itself (B)
    top.append(builder.let("node_opt", builder.call_method(builder.use("g"), "option", field_ref("node", 1))))
    top.append(builder.let("a_opt", builder.call_method(builder.use("g"), "option", field_ref("b_", 0))))
    top.append(builder.let("b_opt", builder.call_method(builder.use("g"), "option", field_ref("a_", 0))))
    for handle_name in ["node", "a_", "b_"]:
        top.append(
            builder.let(
                "boxed_" + handle_name, builder.call_method(builder.use("g"), "boxed", builder.use(handle_name))
            )
        )
    for info, parts in [
        ("points", ["new"]),
        ("sizes", ["new"]),
        ("tags", ["new"]),
        ("bytes", ["new"]),
        ("name_opt", ["some", "none", "ref"]),
        ("node_opt", ["some", "none", "ref"]),
        ("a_opt", ["some", "none", "ref"]),
        ("b_opt", ["some", "none", "ref"]),
    ]:
        for part in parts:
            top.append(builder.let(info + "_" + part, builder.call_method_no_argument(builder.use(info), part)))

    def f64(value):
        return module_builder.as_(builder.number(value), lower_use("t_f64"))

    def i32(value):
        return module_builder.as_(builder.number(value), lower_use("t_i32"))

    def i64(value):
        return module_builder.as_(builder.number(value), lower_use("t_i64"))

    def usize(value):
        """A usize: the number `v`, or the expression `v` (a length) as one."""
        return module_builder.as_(builder.number(value) if isinstance(value, int) else value, lower_use("t_usize"))

    def i1(value):
        return module_builder.as_(builder.boolean(value), lower_use("t_i1"))

    def method(value, name, *arguments):
        return builder.call(
            builder.field(builder.use(value), name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def new(info):
        return builder.call(lower_use(info + "_new"), builder.tuple())

    def box(handle, value):
        return builder.call(
            builder.lower(builder.field(builder.use("tml"), "box")),
            builder.tuple(lower_use("g"), lower_use(handle), value),
        )

    def tag(value):
        return builder.match_of(
            value, "pl", None, entry("circle", i32(1)), entry("poly", i32(2)), entry("empty", i32(0))
        )

    def present(option_borrow):
        """1 when the option (matched through a borrow) holds a value, else 0."""
        return builder.match_of(option_borrow, "__q", None, entry("some", i32(1)), entry("none", i32(0)))

    checks = [
        builder.let(
            "pt", module_builder.as_(builder.record(entry("x", f64(1.5)), entry("y", f64(2.5))), lower_use("point_t"))
        ),
        check(
            builder.equal(
                module_builder.operator_add(
                    builder.field(builder.use("pt"), "x"), builder.field(builder.use("pt"), "y")
                ),
                f64(4),
            )
        ),
        builder.let(
            "c",
            module_builder.as_(
                builder.record(entry("center", builder.use("pt")), entry("radius", f64(3))), lower_use("circle_t")
            ),
        ),
        module_builder.set(builder.field(builder.use("c"), "radius"), f64(4)),
        check(
            builder.equal(
                module_builder.operator_mul(
                    builder.field(builder.use("c"), "center", "y"), builder.field(builder.use("c"), "radius")
                ),
                f64(10),
            )
        ),
        check(builder.equal(builder.field(builder.use("c"), "center", "x"), f64(1.5))),
        # the polygon's owned fields: made, moved into the struct, read through it
        builder.let("ps", new("points")),
        method("ps", "push", builder.use("pt")),
        method(
            "ps",
            "push",
            module_builder.as_(builder.record(entry("x", f64(7)), entry("y", f64(8))), lower_use("point_t")),
        ),
        builder.let("nm", new("bytes")),
        *[method("nm", "push", builder.number(byte)) for byte in b"tri"],
        builder.let("raw", new("bytes")),
        method("raw", "push", builder.number(1)),
        method("raw", "push", builder.number(255)),
        builder.let("sz", new("sizes")),
        method("sz", "push", builder.number(3)),
        builder.let("tg", new("tags")),
        method("tg", "put", i32(7), i32(70)),
        method("tg", "put", i32(8), i32(80)),
        builder.let(
            "poly",
            module_builder.as_(
                builder.record(
                    entry("points", builder.use("ps")),
                    entry("name", builder.call(lower_use("name_opt_some"), builder.use("nm"))),
                    entry("tags", builder.use("tg")),
                    entry("raw", builder.use("raw")),
                    entry("flag", i1(True)),
                    entry("sizes", builder.use("sz")),
                    entry("extra", i1(False)),
                ),
                lower_use("polygon_t"),
            ),
        ),
        check(builder.equal(builder.field(builder.use("poly"), "points", "len"), builder.number(2))),
        check(
            builder.equal(
                builder.field(builder.call(builder.field(builder.use("poly"), "points", "at"), builder.number(1)), "y"),
                f64(8),
            )
        ),
        check(
            builder.equal(
                # matched through a borrow: a match on the field itself would move its payload out (as in Rust)
                builder.match_of(
                    module_builder.as_(builder.field(builder.use("poly"), "name"), lower_use("name_opt_ref")),
                    "n",
                    None,
                    entry("some", usize(builder.field(builder.use("n"), "len"))),
                    entry("none", usize(0)),
                ),
                builder.number(3),
            )
        ),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("poly"), "raw", "at"), builder.number(1)), builder.number(255)
            )
        ),
        check(builder.field(builder.use("poly"), "flag")),
        check(builder.not_(builder.field(builder.use("poly"), "extra"))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("poly"), "sizes", "at"), builder.number(0)), builder.number(3)
            )
        ),
        check(
            builder.equal(
                builder.match_of(
                    builder.call(builder.field(builder.use("poly"), "tags", "get"), i32(8)),
                    "q",
                    None,
                    entry("some", builder.call(builder.field(builder.use("q"), "at"), builder.number(0))),
                    entry("none", i32(-1)),
                ),
                builder.number(80),
            )
        ),
        check(builder.call(builder.field(builder.use("poly"), "tags", "has"), i32(7))),
        check(builder.not_(builder.call(builder.field(builder.use("poly"), "tags", "has"), i32(9)))),
        # assigning an owned field: the old value is destroyed, the new one held
        builder.let("raw2", new("bytes")),
        method("raw2", "push", builder.number(9)),
        module_builder.set(
            builder.field(builder.use("poly"), "raw"),
            builder.call(builder.field(builder.use("raw2"), "move"), builder.tuple()),
        ),
        check(builder.equal(builder.field(builder.use("poly"), "raw", "len"), builder.number(1))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("poly"), "raw", "at"), builder.number(0)), builder.number(9)
            )
        ),
        # union values: the graph's constructors and `make`
        builder.let("s1", builder.call(lower_use("ctor_circle"), builder.use("c"))),
        builder.let("s2", builder.call(lower_use("ctor_empty"), builder.tuple())),
        builder.let(
            "s3",
            builder.call(
                builder.lower(builder.field(builder.use("tml"), "make")),
                builder.tuple(lower_use("g"), lower_use("v_poly"), builder.use("poly")),
            ),
        ),
        # each union is matched once: a match moves the payload out of a bound union
        check(builder.equal(tag(builder.use("s2")), builder.number(0))),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("s1"),
                    "cc",
                    None,
                    entry("circle", module_builder.as_(builder.field(builder.use("cc"), "radius"), lower_use("t_f64"))),
                    entry("poly", f64(-1)),
                    entry("empty", f64(-1)),
                ),
                f64(4),
            )
        ),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("s3"),
                    "pp",
                    None,
                    entry("circle", usize(0)),
                    entry("poly", usize(builder.field(builder.use("pp"), "points", "len"))),
                    entry("empty", usize(0)),
                ),
                builder.number(2),
            )
        ),
        # recursion: which types are boxed (decided when the graph was built)
        check(module_builder.as_(lower_use("boxed_node"), lower_use("t_i1"))),
        check(module_builder.as_(lower_use("boxed_a_"), lower_use("t_i1"))),
        check(builder.not_(module_builder.as_(lower_use("boxed_b_"), lower_use("t_i1")))),
        # a chain of two nodes: the second boxed into the first's `next`; read through the box (the option's payload,
        # matched through a borrow, is a borrow of the box: `get()` the node's place)
        builder.let(
            "n2",
            module_builder.as_(
                builder.record(
                    entry("value", i64(2)), entry("next", builder.call(lower_use("node_opt_none"), builder.tuple()))
                ),
                lower_use("node_t"),
            ),
        ),
        builder.let(
            "n1",
            module_builder.as_(
                builder.record(
                    entry("value", i64(1)),
                    entry("next", builder.call(lower_use("node_opt_some"), box("node", builder.use("n2")))),
                ),
                lower_use("node_t"),
            ),
        ),
        check(builder.equal(builder.field(builder.use("n1"), "value"), i64(1))),
        check(
            builder.equal(
                builder.match_of(
                    module_builder.as_(builder.field(builder.use("n1"), "next"), lower_use("node_opt_ref")),
                    "bx",
                    None,
                    entry(
                        "some",
                        module_builder.as_(
                            builder.field(
                                builder.call(builder.field(builder.use("bx"), "get"), builder.tuple()), "value"
                            ),
                            lower_use("t_i64"),
                        ),
                    ),
                    entry("none", i64(-1)),
                ),
                i64(2),
            )
        ),
        # mutual recursion: B holds A's box, A holds B by value
        builder.let(
            "b0",
            module_builder.as_(
                builder.record(entry("a", builder.call(lower_use("a_opt_none"), builder.tuple()))), lower_use("b__t")
            ),
        ),
        builder.let(
            "a0",
            module_builder.as_(
                builder.record(entry("b", builder.call(lower_use("b_opt_some"), builder.use("b0")))), lower_use("a__t")
            ),
        ),
        builder.let(
            "b1",
            module_builder.as_(
                builder.record(entry("a", builder.call(lower_use("a_opt_some"), box("a_", builder.use("a0"))))),
                lower_use("b__t"),
            ),
        ),
        check(
            builder.equal(
                present(module_builder.as_(builder.field(builder.use("b1"), "a"), lower_use("a_opt_ref"))),
                builder.number(1),
            )
        ),
        check(
            builder.equal(
                builder.match_of(
                    module_builder.as_(builder.field(builder.use("b1"), "a"), lower_use("a_opt_ref")),
                    "pa",
                    None,
                    entry(
                        "some",
                        present(
                            module_builder.as_(
                                builder.field(
                                    builder.call(builder.field(builder.use("pa"), "get"), builder.tuple()), "b"
                                ),
                                lower_use("b_opt_ref"),
                            )
                        ),
                    ),
                    entry("none", i32(-1)),
                ),
                builder.number(1),
            )
        ),
    ]
    return app.finish([builder.sequence(*checks)])
