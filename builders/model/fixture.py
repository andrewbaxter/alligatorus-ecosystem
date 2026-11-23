"""The test model the model tests share: shapes (structs, a union, containers, self reference and mutual
recursion), built by `shapes(e, top, tm)` into the binding `m` (the handles bound by name: `point`, `shape`,
`circle`, `polygon`, `node`, `a_`, `b_`; `extra` the field handle of Polygon's last field)."""


class BuilderModel:
    """Statements building a themodel.atz model as `m` into `top` (`tm` the themodel import binding): `declare(name,
    bind)` a type bound as `bind`; `struct(h)`/`union(h)` its kind; `field(h, name, type_)`, `variant(h, name,
    payload)` (None: carrying nothing); `finish()`; refs by `r(tag, arg)`, `int_(signed, bits)`, `f64()`."""

    def __init__(self, builder, top, tm):
        self.builder = builder
        self.top = top
        self.ref = builder.field(builder.use(tm), "ref")
        top.append(builder.let("m", builder.call(builder.field(builder.use(tm), "model", "new"), builder.tuple())))

    def r(self, tag, arg=None):
        return self.builder.call(self.builder.field(self.ref, tag), self.builder.tuple() if arg is None else arg)

    def int_(self, signed, bits):
        builder = self.builder
        return self.r(
            "int",
            builder.record(
                builder.entry(
                    "signed", builder.module_builder.as_(builder.boolean(signed), builder.module_builder.types_bool())
                ),
                builder.entry("bits", builder.int_of(bits)),
            ),
        )

    def f64(self):
        return self.r("float", self.builder.record(self.builder.entry("bits", self.builder.int_of(64))))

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

    def struct(self, h):
        self.top.append(self.builder.call_method(self.builder.use(h), "struct", self.builder.tuple()))

    def union(self, h):
        self.top.append(self.builder.call_method(self.builder.use(h), "union", self.builder.tuple()))

    def field(self, h, name, type_, description="", bind=None):
        builder = self.builder
        call = builder.call_method(
            builder.use(h),
            "field",
            builder.record(
                builder.entry("name", builder.string(name)),
                builder.entry("description", builder.string(description)),
                builder.entry("type", type_),
            ),
        )
        self.top.append(call if bind is None else builder.let(bind, call))

    def variant(self, h, name, payload, description=""):
        builder = self.builder
        opt = builder.call(builder.module_builder.types_option(), builder.field(self.ref, "type"))
        payload = (
            builder.call_method(opt, "none", builder.tuple())
            if payload is None
            else builder.call_method(opt, "some", payload)
        )
        self.top.append(
            builder.call_method(
                builder.use(h),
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


def shapes(builder, top, tm, unions=True, string_keys=True):
    """Appends to `top` the statements building the shapes model as `m`, `tm` the themodel import binding;
    `unions`: with the Shape union (else the structs alone); `string_keys`: Polygon's `tags` map is keyed by strings
    (else by i32: llvm's byte vec has no hash, so a string cannot key a map there)."""
    b = BuilderModel(builder, top, tm)
    r, int_, f64 = b.r, b.int_, b.f64
    b.declare("Point", "point", "a position")
    if unions:
        b.declare("Shape", "shape")
    b.declare("Circle", "circle")
    b.declare("Polygon", "polygon")
    b.declare("Node", "node", "a linked list")
    b.declare("A", "a_")
    b.declare("B", "b_")
    for h in ["point", "circle", "polygon", "node", "a_", "b_"]:
        b.struct(h)
    b.field("point", "x", f64(), "horizontal")
    b.field("point", "y", f64())
    if unions:
        b.union("shape")
        b.variant("shape", "circle", r("named", builder.use("circle")), "round")
        b.variant("shape", "poly", r("named", builder.use("polygon")))
        b.variant("shape", "empty", None, "nothing")
    b.field("circle", "center", r("named", builder.use("point")))
    b.field("circle", "radius", f64())
    b.field("polygon", "points", r("list", r("named", builder.use("point"))))
    b.field("polygon", "name", r("option", r("string")))
    b.field("polygon", "tags", r("map", builder.tuple(r("string") if string_keys else int_(True, 32), int_(True, 32))))
    b.field("polygon", "raw", r("bytes"))
    b.field("polygon", "flag", r("bool"))
    b.field("polygon", "sizes", r("list", int_(False, 8)))
    b.field("polygon", "extra", r("bool"), bind="extra")
    b.field("node", "value", int_(True, 64))
    b.field("node", "next", r("option", r("named", builder.use("node"))))
    b.field("a_", "b", r("option", r("named", builder.use("b_"))))
    b.field("b_", "a", r("option", r("named", builder.use("a_"))))
    b.finish()
