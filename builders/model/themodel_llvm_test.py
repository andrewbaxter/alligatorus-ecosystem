"""themodel_llvm_test.atz: the shapes model's (fixture.py) data structures on the llvm target, an llvm app printing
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
from ..source_builder import entry
from . import fixture, themodel, themodel_llvm

HANDLES = ["point", "circle", "polygon", "shape", "node", "a_", "b_"]


def module(builder):
    module_builder = builder.module_builder
    app = AppTest(builder)
    for primitive in ["f64", "u8", "i1", "i32", "i64", "usize"]:
        app.primitive(primitive)
    check = app.top_start()
    top = app.top
    lower_use = app.lower_use
    # the model, built one level up (its host objects are constants here)
    block = [builder.let("themodel", builder.import_local("themodel", themodel.FILE))]
    fixture.shapes(builder, block, "themodel", string_keys=False)
    block.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in ["m", *HANDLES]])))
    top.append(builder.let("model_constants", builder.lower(builder.sequence(*block))))
    for binding_name in ["m", *HANDLES]:
        top.append(builder.let(binding_name, builder.field(builder.use("model_constants"), binding_name)))
    top.append(builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)))
    top.append(
        builder.let("graph", builder.call(builder.field(builder.use("themodel_llvm"), "build"), builder.use("m")))
    )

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
            builder.let(
                handle_name + "_type", builder.call_method(builder.use("graph"), "type", builder.use(handle_name))
            )
        )
    for name, i in [("variant_circle", 0), ("variant_poly", 1), ("variant_empty", 2)]:
        top.append(builder.let(name, variant(i)))
        top.append(
            builder.let(
                "constructor_" + name.removeprefix("variant_"),
                builder.call_method(builder.use("graph"), "constructor", builder.use(name)),
            )
        )
    top.append(builder.let("points", builder.call_method(builder.use("graph"), "list", field_ref("polygon", 0))))
    top.append(builder.let("name_option", builder.call_method(builder.use("graph"), "option", field_ref("polygon", 1))))
    top.append(builder.let("tags", builder.call_method(builder.use("graph"), "map", field_ref("polygon", 2))))
    top.append(builder.let("sizes", builder.call_method(builder.use("graph"), "list", field_ref("polygon", 5))))
    top.append(builder.let("bytes", builder.call_method_no_argument(builder.use("graph"), "bytes")))
    # the recursive fields: options of a box (Node, A) or of the struct itself (B)
    top.append(builder.let("node_option", builder.call_method(builder.use("graph"), "option", field_ref("node", 1))))
    top.append(builder.let("a_option", builder.call_method(builder.use("graph"), "option", field_ref("b_", 0))))
    top.append(builder.let("b_option", builder.call_method(builder.use("graph"), "option", field_ref("a_", 0))))
    for handle_name in ["node", "a_", "b_"]:
        top.append(
            builder.let(
                "boxed_" + handle_name, builder.call_method(builder.use("graph"), "boxed", builder.use(handle_name))
            )
        )
    for information, parts in [
        ("points", ["new"]),
        ("sizes", ["new"]),
        ("tags", ["new"]),
        ("bytes", ["new"]),
        ("name_option", ["some", "none", "ref"]),
        ("node_option", ["some", "none", "ref"]),
        ("a_option", ["some", "none", "ref"]),
        ("b_option", ["some", "none", "ref"]),
    ]:
        for part in parts:
            top.append(
                builder.let(information + "_" + part, builder.call_method_no_argument(builder.use(information), part))
            )

    def f64(value):
        return module_builder.as_(builder.number(value), lower_use("type_f64"))

    def i32(value):
        return module_builder.as_(builder.number(value), lower_use("type_i32"))

    def i64(value):
        return module_builder.as_(builder.number(value), lower_use("type_i64"))

    def usize(value):
        """A usize: the number `value`, or the expression `value` (a length) as one."""
        return module_builder.as_(builder.number(value) if isinstance(value, int) else value, lower_use("type_usize"))

    def i1(value):
        return module_builder.as_(builder.boolean(value), lower_use("type_i1"))

    def method(value, name, *arguments):
        return builder.call(
            builder.field(builder.use(value), name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def new(information):
        return builder.call(lower_use(information + "_new"), builder.tuple())

    def box(handle, value):
        return builder.call(
            builder.lower(builder.field(builder.use("themodel_llvm"), "box")),
            builder.tuple(lower_use("graph"), lower_use(handle), value),
        )

    def tag(value):
        return builder.match_of(
            value, "payload", None, entry("circle", i32(1)), entry("poly", i32(2)), entry("empty", i32(0))
        )

    def present(option_borrow):
        """1 when the option (matched through a borrow) holds a value, else 0."""
        return builder.match_of(option_borrow, "__held_value", None, entry("some", i32(1)), entry("none", i32(0)))

    checks = [
        builder.let(
            "point_value",
            module_builder.as_(builder.record(entry("x", f64(1.5)), entry("y", f64(2.5))), lower_use("point_type")),
        ),
        check(
            builder.equal(
                module_builder.operator_add(
                    builder.field(builder.use("point_value"), "x"), builder.field(builder.use("point_value"), "y")
                ),
                f64(4),
            )
        ),
        builder.let(
            "circle_value",
            module_builder.as_(
                builder.record(entry("center", builder.use("point_value")), entry("radius", f64(3))),
                lower_use("circle_type"),
            ),
        ),
        module_builder.set(builder.field(builder.use("circle_value"), "radius"), f64(4)),
        check(
            builder.equal(
                module_builder.operator_mul(
                    builder.field(builder.use("circle_value"), "center", "y"),
                    builder.field(builder.use("circle_value"), "radius"),
                ),
                f64(10),
            )
        ),
        check(builder.equal(builder.field(builder.use("circle_value"), "center", "x"), f64(1.5))),
        # the polygon's owned fields: made, moved into the struct, read through it
        builder.let("points_value", new("points")),
        method("points_value", "push", builder.use("point_value")),
        method(
            "points_value",
            "push",
            module_builder.as_(builder.record(entry("x", f64(7)), entry("y", f64(8))), lower_use("point_type")),
        ),
        builder.let("name_bytes", new("bytes")),
        *[method("name_bytes", "push", builder.number(byte)) for byte in b"tri"],
        builder.let("raw", new("bytes")),
        method("raw", "push", builder.number(1)),
        method("raw", "push", builder.number(255)),
        builder.let("sizes_value", new("sizes")),
        method("sizes_value", "push", builder.number(3)),
        builder.let("tags_value", new("tags")),
        method("tags_value", "put", i32(7), i32(70)),
        method("tags_value", "put", i32(8), i32(80)),
        builder.let(
            "polygon_value",
            module_builder.as_(
                builder.record(
                    entry("points", builder.use("points_value")),
                    entry("name", builder.call(lower_use("name_option_some"), builder.use("name_bytes"))),
                    entry("tags", builder.use("tags_value")),
                    entry("raw", builder.use("raw")),
                    entry("flag", i1(True)),
                    entry("sizes", builder.use("sizes_value")),
                    entry("extra", i1(False)),
                ),
                lower_use("polygon_type"),
            ),
        ),
        check(builder.equal(builder.field(builder.use("polygon_value"), "points", "len"), builder.number(2))),
        check(
            builder.equal(
                builder.field(
                    builder.call(builder.field(builder.use("polygon_value"), "points", "at"), builder.number(1)), "y"
                ),
                f64(8),
            )
        ),
        check(
            builder.equal(
                # matched through a borrow: a match on the field itself would move its payload out (as in Rust)
                builder.match_of(
                    module_builder.as_(
                        builder.field(builder.use("polygon_value"), "name"), lower_use("name_option_ref")
                    ),
                    "name_value",
                    None,
                    entry("some", usize(builder.field(builder.use("name_value"), "len"))),
                    entry("none", usize(0)),
                ),
                builder.number(3),
            )
        ),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("polygon_value"), "raw", "at"), builder.number(1)),
                builder.number(255),
            )
        ),
        check(builder.field(builder.use("polygon_value"), "flag")),
        check(builder.not_(builder.field(builder.use("polygon_value"), "extra"))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("polygon_value"), "sizes", "at"), builder.number(0)),
                builder.number(3),
            )
        ),
        check(
            builder.equal(
                builder.match_of(
                    builder.call(builder.field(builder.use("polygon_value"), "tags", "get"), i32(8)),
                    "found_value",
                    None,
                    entry("some", builder.call(builder.field(builder.use("found_value"), "at"), builder.number(0))),
                    entry("none", i32(-1)),
                ),
                builder.number(80),
            )
        ),
        check(builder.call(builder.field(builder.use("polygon_value"), "tags", "has"), i32(7))),
        check(builder.not_(builder.call(builder.field(builder.use("polygon_value"), "tags", "has"), i32(9)))),
        # assigning an owned field: the old value is destroyed, the new one held
        builder.let("raw_replacement", new("bytes")),
        method("raw_replacement", "push", builder.number(9)),
        module_builder.set(
            builder.field(builder.use("polygon_value"), "raw"),
            builder.call(builder.field(builder.use("raw_replacement"), "move"), builder.tuple()),
        ),
        check(builder.equal(builder.field(builder.use("polygon_value"), "raw", "len"), builder.number(1))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("polygon_value"), "raw", "at"), builder.number(0)),
                builder.number(9),
            )
        ),
        # union values: the graph's constructors and `make`
        builder.let("shape_1", builder.call(lower_use("constructor_circle"), builder.use("circle_value"))),
        builder.let("shape_2", builder.call(lower_use("constructor_empty"), builder.tuple())),
        builder.let(
            "shape_3",
            builder.call(
                builder.lower(builder.field(builder.use("themodel_llvm"), "make")),
                builder.tuple(lower_use("graph"), lower_use("variant_poly"), builder.use("polygon_value")),
            ),
        ),
        # each union is matched once: a match moves the payload out of a bound union
        check(builder.equal(tag(builder.use("shape_2")), builder.number(0))),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("shape_1"),
                    "circle_payload",
                    None,
                    entry(
                        "circle",
                        module_builder.as_(
                            builder.field(builder.use("circle_payload"), "radius"), lower_use("type_f64")
                        ),
                    ),
                    entry("poly", f64(-1)),
                    entry("empty", f64(-1)),
                ),
                f64(4),
            )
        ),
        check(
            builder.equal(
                builder.match_of(
                    builder.use("shape_3"),
                    "polygon_payload",
                    None,
                    entry("circle", usize(0)),
                    entry("poly", usize(builder.field(builder.use("polygon_payload"), "points", "len"))),
                    entry("empty", usize(0)),
                ),
                builder.number(2),
            )
        ),
        # recursion: which types are boxed (decided when the graph was built)
        check(module_builder.as_(lower_use("boxed_node"), lower_use("type_i1"))),
        check(module_builder.as_(lower_use("boxed_a_"), lower_use("type_i1"))),
        check(builder.not_(module_builder.as_(lower_use("boxed_b_"), lower_use("type_i1")))),
        # a chain of two nodes: the second boxed into the first's `next`; read through the box (the option's payload,
        # matched through a borrow, is a borrow of the box: `get()` the node's place)
        builder.let(
            "node_2",
            module_builder.as_(
                builder.record(
                    entry("value", i64(2)), entry("next", builder.call(lower_use("node_option_none"), builder.tuple()))
                ),
                lower_use("node_type"),
            ),
        ),
        builder.let(
            "node_1",
            module_builder.as_(
                builder.record(
                    entry("value", i64(1)),
                    entry("next", builder.call(lower_use("node_option_some"), box("node", builder.use("node_2")))),
                ),
                lower_use("node_type"),
            ),
        ),
        check(builder.equal(builder.field(builder.use("node_1"), "value"), i64(1))),
        check(
            builder.equal(
                builder.match_of(
                    module_builder.as_(builder.field(builder.use("node_1"), "next"), lower_use("node_option_ref")),
                    "next_box",
                    None,
                    entry(
                        "some",
                        module_builder.as_(
                            builder.field(
                                builder.call(builder.field(builder.use("next_box"), "get"), builder.tuple()), "value"
                            ),
                            lower_use("type_i64"),
                        ),
                    ),
                    entry("none", i64(-1)),
                ),
                i64(2),
            )
        ),
        # mutual recursion: B holds A's box, A holds B by value
        builder.let(
            "b_empty",
            module_builder.as_(
                builder.record(entry("a", builder.call(lower_use("a_option_none"), builder.tuple()))),
                lower_use("b__type"),
            ),
        ),
        builder.let(
            "a_holding_b",
            module_builder.as_(
                builder.record(entry("b", builder.call(lower_use("b_option_some"), builder.use("b_empty")))),
                lower_use("a__type"),
            ),
        ),
        builder.let(
            "b_holding_a",
            module_builder.as_(
                builder.record(
                    entry("a", builder.call(lower_use("a_option_some"), box("a_", builder.use("a_holding_b"))))
                ),
                lower_use("b__type"),
            ),
        ),
        check(
            builder.equal(
                present(module_builder.as_(builder.field(builder.use("b_holding_a"), "a"), lower_use("a_option_ref"))),
                builder.number(1),
            )
        ),
        check(
            builder.equal(
                builder.match_of(
                    module_builder.as_(builder.field(builder.use("b_holding_a"), "a"), lower_use("a_option_ref")),
                    "a_box",
                    None,
                    entry(
                        "some",
                        present(
                            module_builder.as_(
                                builder.field(
                                    builder.call(builder.field(builder.use("a_box"), "get"), builder.tuple()), "b"
                                ),
                                lower_use("b_option_ref"),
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
