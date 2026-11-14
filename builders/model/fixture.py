"""The test model the model tests share: shapes (structs, a union, containers, self reference and mutual
recursion), built by `shapes(e, top, tm)` into the binding `m` (the handles bound by name: `point`, `shape`,
`circle`, `polygon`, `node`, `a_`, `b_`; `extra` the field handle of Polygon's last field)."""


class BuilderModel:
    """Statements building a themodel.atz model as `m` into `top` (`tm` the themodel import binding): `declare(name,
    bind)` a type bound as `bind`; `struct(h)`/`union(h)` its kind; `field(h, name, type_)`, `variant(h, name,
    payload)` (None: carrying nothing); `finish()`; refs by `r(tag, arg)`, `int_(signed, bits)`, `f64()`."""

    def __init__(self, e, top, tm):
        self.e = e
        self.top = top
        self.ref = e.fld(e.v(tm), "ref")
        top.append(e.let("m", e.call(e.fld(e.v(tm), "model", "new"), e.tup())))

    def r(self, tag, arg=None):
        return self.e.call(self.e.fld(self.ref, tag), self.e.tup() if arg is None else arg)

    def int_(self, signed, bits):
        e = self.e
        return self.r(
            "int", e.rec(e.p("signed", e.mb.as_(e.b(signed), e.mb.types_bool())), e.p("bits", e.int_of(bits)))
        )

    def f64(self):
        return self.r("float", self.e.rec(self.e.p("bits", self.e.int_of(64))))

    def declare(self, name, bind, description=""):
        e = self.e
        self.top.append(
            e.let(
                bind,
                e.call_m(e.v("m"), "declare", e.rec(e.p("name", e.s(name)), e.p("description", e.s(description)))),
            )
        )

    def struct(self, h):
        self.top.append(self.e.call_m(self.e.v(h), "struct", self.e.tup()))

    def union(self, h):
        self.top.append(self.e.call_m(self.e.v(h), "union", self.e.tup()))

    def field(self, h, name, type_, description="", bind=None):
        e = self.e
        call = e.call_m(
            e.v(h),
            "field",
            e.rec(e.p("name", e.s(name)), e.p("description", e.s(description)), e.p("type", type_)),
        )
        self.top.append(call if bind is None else e.let(bind, call))

    def variant(self, h, name, payload, description=""):
        e = self.e
        opt = e.call(e.mb.types_option(), e.fld(self.ref, "type"))
        payload = e.call_m(opt, "none", e.tup()) if payload is None else e.call_m(opt, "some", payload)
        self.top.append(
            e.call_m(
                e.v(h),
                "variant",
                e.rec(e.p("name", e.s(name)), e.p("description", e.s(description)), e.p("payload", payload)),
            )
        )

    def finish(self):
        self.top.append(self.e.call_m(self.e.v("m"), "finish", self.e.tup()))


def shapes(e, top, tm, unions=True, string_keys=True):
    """Appends to `top` the statements building the shapes model as `m`, `tm` the themodel import binding;
    `unions`: with the Shape union (else the structs alone); `string_keys`: Polygon's `tags` map is keyed by strings
    (else by i32: llvm's byte vec has no hash, so a string cannot key a map there)."""
    b = BuilderModel(e, top, tm)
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
        b.variant("shape", "circle", r("named", e.v("circle")), "round")
        b.variant("shape", "poly", r("named", e.v("polygon")))
        b.variant("shape", "empty", None, "nothing")
    b.field("circle", "center", r("named", e.v("point")))
    b.field("circle", "radius", f64())
    b.field("polygon", "points", r("list", r("named", e.v("point"))))
    b.field("polygon", "name", r("option", r("string")))
    b.field("polygon", "tags", r("map", e.tup(r("string") if string_keys else int_(True, 32), int_(True, 32))))
    b.field("polygon", "raw", r("bytes"))
    b.field("polygon", "flag", r("bool"))
    b.field("polygon", "sizes", r("list", int_(False, 8)))
    b.field("polygon", "extra", r("bool"), bind="extra")
    b.field("node", "value", int_(True, 64))
    b.field("node", "next", r("option", r("named", e.v("node"))))
    b.field("a_", "b", r("option", r("named", e.v("b_"))))
    b.field("b_", "a", r("option", r("named", e.v("a_"))))
    b.finish()
