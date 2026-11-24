"""The test model the model tests share: shapes (structs, a union, containers, self reference and mutual
recursion), built by `shapes(builder, top, themodel_binding)` into the binding `m` (the handles bound by name:
`point`, `shape`, `circle`, `polygon`, `node`, `a_`, `b_`; `extra` the field handle of Polygon's last field)."""


class BuilderModel:
    """Statements building a themodel.atz model as `m` into `top` (`themodel_binding` the themodel import binding):
    `declare(name, bind)` a type bound as `bind`; `struct(handle)`/`union(handle)` its kind; `field(handle, name,
    type_)`, `variant(handle, name, payload)` (None: carrying nothing); `finish()`; refs by `make_ref(tag, argument)`,
    `int_(signed, bits)`, `f64()`."""

    def __init__(self, builder, top, themodel_binding):
        self.builder = builder
        self.top = top
        self.ref = builder.field(builder.use(themodel_binding), "ref")
        top.append(
            builder.let(
                "m", builder.call(builder.field(builder.use(themodel_binding), "model", "new"), builder.tuple())
            )
        )

    def make_ref(self, tag, argument=None):
        return self.builder.call(
            self.builder.field(self.ref, tag), self.builder.tuple() if argument is None else argument
        )

    def int_(self, signed, bits):
        builder = self.builder
        return self.make_ref(
            "int",
            builder.record(
                builder.entry(
                    "signed", builder.module_builder.as_(builder.boolean(signed), builder.module_builder.types_bool())
                ),
                builder.entry("bits", builder.int_of(bits)),
            ),
        )

    def f64(self):
        return self.make_ref("float", self.builder.record(self.builder.entry("bits", self.builder.int_of(64))))

    def declare(self, name, bind, description=""):
        builder = self.builder
        self.top.append(
            builder.let(
                bind,
                builder.call_method(
                    builder.use("m"),
                    "declare",
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("description", builder.string(description)),
                    ),
                ),
            )
        )

    def struct(self, handle):
        self.top.append(self.builder.call_method(self.builder.use(handle), "struct", self.builder.tuple()))

    def union(self, handle):
        self.top.append(self.builder.call_method(self.builder.use(handle), "union", self.builder.tuple()))

    def field(self, handle, name, type_, description="", bind=None):
        builder = self.builder
        call = builder.call_method(
            builder.use(handle),
            "field",
            builder.record(
                builder.entry("name", builder.string(name)),
                builder.entry("description", builder.string(description)),
                builder.entry("type", type_),
            ),
        )
        self.top.append(call if bind is None else builder.let(bind, call))

    def variant(self, handle, name, payload, description=""):
        builder = self.builder
        option_type = builder.call(builder.module_builder.types_option(), builder.field(self.ref, "type"))
        payload = (
            builder.call_method(option_type, "none", builder.tuple())
            if payload is None
            else builder.call_method(option_type, "some", payload)
        )
        self.top.append(
            builder.call_method(
                builder.use(handle),
                "variant",
                builder.record(
                    builder.entry("name", builder.string(name)),
                    builder.entry("description", builder.string(description)),
                    builder.entry("payload", payload),
                ),
            )
        )

    def finish(self):
        self.top.append(self.builder.call_method(self.builder.use("m"), "finish", self.builder.tuple()))


def shapes(builder, top, themodel_binding, unions=True, string_keys=True):
    """Appends to `top` the statements building the shapes model as `m`, `themodel_binding` the themodel import binding;
    `unions`: with the Shape union (else the structs alone); `string_keys`: Polygon's `tags` map is keyed by strings
    (else by i32: llvm's byte vec has no hash, so a string cannot key a map there)."""
    model = BuilderModel(builder, top, themodel_binding)
    ref, int_, f64 = model.make_ref, model.int_, model.f64
    model.declare("Point", "point", "a position")
    if unions:
        model.declare("Shape", "shape")
    model.declare("Circle", "circle")
    model.declare("Polygon", "polygon")
    model.declare("Node", "node", "a linked list")
    model.declare("A", "a_")
    model.declare("B", "b_")
    for handle in ["point", "circle", "polygon", "node", "a_", "b_"]:
        model.struct(handle)
    model.field("point", "x", f64(), "horizontal")
    model.field("point", "y", f64())
    if unions:
        model.union("shape")
        model.variant("shape", "circle", ref("named", builder.use("circle")), "round")
        model.variant("shape", "poly", ref("named", builder.use("polygon")))
        model.variant("shape", "empty", None, "nothing")
    model.field("circle", "center", ref("named", builder.use("point")))
    model.field("circle", "radius", f64())
    model.field("polygon", "points", ref("list", ref("named", builder.use("point"))))
    model.field("polygon", "name", ref("option", ref("string")))
    model.field(
        "polygon", "tags", ref("map", builder.tuple(ref("string") if string_keys else int_(True, 32), int_(True, 32)))
    )
    model.field("polygon", "raw", ref("bytes"))
    model.field("polygon", "flag", ref("bool"))
    model.field("polygon", "sizes", ref("list", int_(False, 8)))
    model.field("polygon", "extra", ref("bool"), bind="extra")
    model.field("node", "value", int_(True, 64))
    model.field("node", "next", ref("option", ref("named", builder.use("node"))))
    model.field("a_", "b", ref("option", ref("named", builder.use("b_"))))
    model.field("b_", "a", ref("option", ref("named", builder.use("a_"))))
    model.finish()
