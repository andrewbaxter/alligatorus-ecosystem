"""The test model the model tests share: shapes (records, a union, containers, self reference and mutual
recursion), built by `shapes(e, top, tm)` into the binding `m` (the handles bound by name: `point`, `shape`,
`circle`, `polygon`, `node`, `a_`, `b_`; `extra` the field handle of Polygon's last field)."""


def shapes(e, top, tm, unions=True):
    """Appends to `top` the statements building the shapes model as `m`, `tm` the themodel import binding;
    `unions`: with the Shape union (else the records alone)."""
    ref = e.fld(e.v(tm), "ref")

    def r(tag, arg=None):
        return e.call(e.fld(ref, tag), e.tup() if arg is None else arg)

    def int_(signed, bits):
        return r("int", e.rec(e.p("signed", e.mb.as_(e.b(signed), e.mb.types_bool())), e.p("bits", e.int_of(bits))))

    def f64():
        return r("float", e.rec(e.p("bits", e.int_of(64))))

    def declare(name, bind, description=""):
        top.append(
            e.let(
                bind,
                e.call_m(e.v("m"), "declare", e.rec(e.p("name", e.s(name)), e.p("description", e.s(description)))),
            )
        )

    def field(h, name, type_, description="", bind=None):
        call = e.call_m(
            e.v(h),
            "field",
            e.rec(e.p("name", e.s(name)), e.p("description", e.s(description)), e.p("type", type_)),
        )
        top.append(call if bind is None else e.let(bind, call))

    def variant(h, name, payload, description=""):
        opt = e.call(e.mb.types_option(), e.fld(ref, "type"))
        payload = e.call_m(opt, "none", e.tup()) if payload is None else e.call_m(opt, "some", payload)
        top.append(
            e.call_m(
                e.v(h),
                "variant",
                e.rec(e.p("name", e.s(name)), e.p("description", e.s(description)), e.p("payload", payload)),
            )
        )

    top.append(e.let("m", e.call(e.fld(e.v(tm), "model", "new"), e.tup())))
    declare("Point", "point", "a position")
    if unions:
        declare("Shape", "shape")
    declare("Circle", "circle")
    declare("Polygon", "polygon")
    declare("Node", "node", "a linked list")
    declare("A", "a_")
    declare("B", "b_")
    for h in ["point", "circle", "polygon", "node", "a_", "b_"]:
        top.append(e.call_m(e.v(h), "record", e.tup()))
    field("point", "x", f64(), "horizontal")
    field("point", "y", f64())
    if unions:
        top.append(e.call_m(e.v("shape"), "union", e.tup()))
        variant("shape", "circle", r("named", e.v("circle")), "round")
        variant("shape", "poly", r("named", e.v("polygon")))
        variant("shape", "empty", None, "nothing")
    field("circle", "center", r("named", e.v("point")))
    field("circle", "radius", f64())
    field("polygon", "points", r("list", r("named", e.v("point"))))
    field("polygon", "name", r("option", r("string")))
    field("polygon", "tags", r("map", e.tup(r("string"), int_(True, 32))))
    field("polygon", "raw", r("bytes"))
    field("polygon", "flag", r("bool"))
    field("polygon", "sizes", r("list", int_(False, 8)))
    field("polygon", "extra", r("bool"), bind="extra")
    field("node", "value", int_(True, 64))
    field("node", "next", r("option", r("named", e.v("node"))))
    field("a_", "b", r("option", r("named", e.v("b_"))))
    field("b_", "a", r("option", r("named", e.v("a_"))))
    top.append(e.call_m(e.v("m"), "finish", e.tup()))
