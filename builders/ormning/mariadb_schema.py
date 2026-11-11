"""good-ormning-mariadb.atz, schema part: the SQL types and their relations (the crate's `mariadb::types`, plus the
type relations of `mariadb::query::expr` that only look at types: `numeric_class`, `int_width`, `numeric_assignable`,
`check_assignable`), the version builder (tables, fields, indices, constraints, custom types) and the migration
graph nodes (`mariadb::schema`, `mariadb::graph`, the `Version` handles of `mariadb/mod.rs`)."""

from ..eco_mb import p
from . import graphmigrate
from . import schema_common
from .common import contains, find, sorted_put
from .schema_common import GID_CONSTRAINT, GID_FIELD, GID_INDEX, GID_TABLE, check_open, copy_list, gid, version_of

# SimpleSimpleType in the crate's order; the chrono/jiff variants are the time types without the Rust library
# (`date`, `datetime`, `time`: the crate's `DateChrono`, `DatetimeChrono`, `TimeChrono`).
PRIMS = [
    "any_date",
    "any_datetime",
    "any_decimal",
    "any_float",
    "any_int",
    "any_null",
    "any_time",
    "bool",
    "bytes",
    "date",
    "datetime",
    "decimal",
    "f32",
    "f64",
    "i16",
    "i32",
    "i64",
    "i8",
    "string",
    "time",
    "u16",
    "u32",
    "u64",
    "u8",
]


def camel(tag):
    return "".join(x[:1].upper() + x[1:] for x in tag.split("_"))


# The crate's Debug names (with the time library suffix dropped), for messages.
PRIM_DEBUG = {t: camel(t) for t in PRIMS}
TEMPORAL = {
    "any_date": "date",
    "date": "date",
    "any_datetime": "datetime",
    "datetime": "datetime",
    "any_time": "time",
    "time": "time",
}
TEMPORALS = ["date", "datetime", "time"]
INTS = ["any_int", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"]
FLOATS = ["any_float", "f32", "f64"]
DECIMALS = ["any_decimal", "decimal"]
NUMERIC_CLASSES = ["signed", "unsigned", "decimal", "float"]
VARIANTS = [
    "binary",
    "blob",
    "char",
    "medium_blob",
    "medium_text",
    "mediumint",
    "text",
    "timestamp",
    "tiny_blob",
    "tiny_text",
    "year",
]
VARIANT_DEBUG = {v: camel(v) for v in VARIANTS}
VARIANT_DEBUG["mediumint"] = "Mediumint"
FK_ACTIONS = [
    ("cascade", "cascade", "Cascade"),
    ("no_action", "no action", "NoAction"),
    ("restrict", "restrict", "Restrict"),
    ("set_null", "set null", "SetNull"),
]
# The constructible types (`type_<x>`): name -> prim.
TYPE_FNS = {
    "bool": "bool",
    "bytes": "bytes",
    "date": "date",
    "datetime": "datetime",
    "decimal": "decimal",
    "f32": "f32",
    "f64": "f64",
    "i8": "i8",
    "i16": "i16",
    "i32": "i32",
    "i64": "i64",
    "str": "string",
    "time": "time",
    "u8": "u8",
    "u16": "u16",
    "u32": "u32",
    "u64": "u64",
}
# The field types (`field_<x>`): name -> (prim, variant or None).
FIELD_FNS = {
    "binary": ("bytes", "binary"),
    "blob": ("bytes", "blob"),
    "bool": ("bool", None),
    "bytes": ("bytes", None),
    "char": ("string", "char"),
    "date": ("date", None),
    "datetime": ("datetime", None),
    "decimal": ("decimal", None),
    "f32": ("f32", None),
    "f64": ("f64", None),
    "i8": ("i8", None),
    "i16": ("i16", None),
    "i32": ("i32", None),
    "i64": ("i64", None),
    "mediumblob": ("bytes", "medium_blob"),
    "mediumint": ("i32", "mediumint"),
    "mediumint_unsigned": ("u32", "mediumint"),
    "mediumtext": ("string", "medium_text"),
    "str": ("string", None),
    "text": ("string", "text"),
    "time": ("time", None),
    "timestamp": ("datetime", "timestamp"),
    "tinyblob": ("bytes", "tiny_blob"),
    "tinytext": ("string", "tiny_text"),
    "u8": ("u8", None),
    "u16": ("u16", None),
    "u32": ("u32", None),
    "u64": ("u64", None),
    "year": ("u16", "year"),
}

# ---- the type relations, evaluated here over the prim tags and emitted as tables


def py_unify(left, right):
    """The crate's `unify_types`."""
    if left == right:
        return left
    if {left, right} == {"bool", "any_int"}:
        return "bool"
    if left == "any_null":
        return right
    if right == "any_null":
        return left
    if left == "decimal" and (right in INTS or right == "any_decimal"):
        return left
    if right == "decimal" and (left in INTS or left == "any_decimal"):
        return right
    if left == "f32" and right != "f32" and (right in FLOATS or right in DECIMALS or right in INTS):
        return "f64"
    if right == "f32" and left != "f32" and (left in FLOATS or left in DECIMALS or left in INTS):
        return "f64"
    if left == "any_decimal" and (right in FLOATS or right in DECIMALS):
        return right
    if right == "any_decimal" and (left in FLOATS or left in DECIMALS):
        return left
    if left == "any_decimal" and right in INTS:
        return left
    if right == "any_decimal" and left in INTS:
        return right
    tl, tr = TEMPORAL.get(left), TEMPORAL.get(right)
    if tl == "date" and tr == "datetime":
        return right
    if tl == "datetime" and tr == "date":
        return left
    if tl is not None and tr is not None and tl == tr and left not in ("any_date", "any_datetime", "any_time"):
        return left
    for any_, kind in [("any_date", "date"), ("any_datetime", "datetime"), ("any_time", "time")]:
        if left == any_ and tr == kind:
            return right
        if right == any_ and tl == kind:
            return left
    if left == "any_float" and right in FLOATS:
        return right
    if right == "any_float" and left in FLOATS:
        return left
    if left == "any_int" and right in FLOATS:
        return right
    if right == "any_int" and left in FLOATS:
        return left
    widen = {"i8": "i32", "i16": "i32", "u8": "u32", "u16": "u32"}
    if left == "any_int" and right in INTS:
        return widen.get(right, right)
    if right == "any_int" and left in INTS:
        return widen.get(left, left)
    return None


def py_numeric_class(t):
    if t in ("any_int", "bool", "i8", "i16", "i32", "i64"):
        return "signed"
    if t in ("u8", "u16", "u32", "u64"):
        return "unsigned"
    if t in DECIMALS:
        return "decimal"
    if t in FLOATS:
        return "float"
    return None


INT_WIDTH = {
    "bool": (False, 1),
    "i8": (True, 8),
    "i16": (True, 16),
    "i32": (True, 32),
    "i64": (True, 64),
    "u8": (False, 8),
    "u16": (False, 16),
    "u32": (False, 32),
    "u64": (False, 64),
}


def py_numeric_assignable(left, right, computed):
    if right == "any_int":
        return True
    if right == "any_decimal":
        return py_numeric_class(left) not in ("signed", "unsigned")
    if right == "any_float":
        return py_numeric_class(left) == "float"
    if right in INT_WIDTH:
        rs, rb = INT_WIDTH[right]
        if left in INT_WIDTH:
            ls, lb = INT_WIDTH[left]
            lossless = (ls == rs and lb >= rb) or (ls and not rs and lb > rb)
            return lossless or computed
        if left == "decimal":
            return True
        if left == "f32":
            return rb <= 16 or computed
        if left == "f64":
            return rb <= 32 or computed
        return False
    if (left, right) == ("f64", "f32"):
        return True
    if (left, right) == ("f32", "f64"):
        return computed
    if left in ("f32", "f64") and right == "decimal":
        return computed
    if (left, right) == ("decimal", "decimal"):
        return True
    return left == right


def table2(L, a, b, value_of, emit):
    """A nested match over two prims `a`, `b` giving `emit(value_of(x, y))`: per `a`, the most common value is the
    fallback and the others are listed."""
    cases = []
    for x in PRIMS:
        values = [(y, value_of(x, y)) for y in PRIMS]
        counts = {}
        for _, v in values:
            counts[repr(v)] = counts.get(repr(v), 0) + 1
        common = max(counts, key=lambda k: counts[k])
        common_v = next(v for _, v in values if repr(v) == common)
        inner = [(y, emit(v)) for y, v in values if repr(v) != common]
        cases.append((x, L.match(b, "_", inner, emit(common_v)) if inner else emit(common_v)))
    return L.match(a, "_", cases)


def declare(L):
    e = L.e
    L.enum("type_prim", PRIMS)
    L.enum("temporal", TEMPORALS)
    L.enum("numeric_class", NUMERIC_CLASSES)
    L.enum("type_variant", VARIANTS)
    L.enum("fk_action", [t for t, _, _ in FK_ACTIONS])
    L.record("type_simple", [("custom", ("opt", "str")), ("type", "type_prim")])
    L.record("type", [("opt", "bool"), ("type", "type_simple")])
    L.record("int_width", [("signed", "bool"), ("bits", "int")])
    L.record(
        "field_type",
        [
            ("auto_increment", "bool"),
            ("default", ("opt", "expr")),
            ("max_len", ("opt", "uint")),
            ("precision", ("opt", "ubyte")),
            ("scale", ("opt", "ubyte")),
            ("type", "type"),
            ("variant", ("opt", "type_variant")),
        ],
    )

    # ---- types

    L.func(
        "prim_eq",
        ("tup", "type_prim", "type_prim"),
        "bool",
        lambda: [L.ret(L.match(L.a(0), "_", [(t, L.is_tag(L.a(1), [t])) for t in PRIMS]))],
    )
    L.func(
        "prim_debug",
        "type_prim",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(PRIM_DEBUG[t])) for t in PRIMS]))],
    )
    L.func(
        "temporal",
        "type_prim",
        ("opt", "temporal"),
        lambda: [
            L.ret(
                L.match(
                    e.v("arg"),
                    "_",
                    [(t, L.some("temporal", L.var("temporal", TEMPORAL[t]))) for t in TEMPORAL],
                    L.none("temporal"),
                )
            )
        ],
    )
    L.func(
        "variant_debug",
        "type_variant",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(VARIANT_DEBUG[t])) for t in VARIANTS]))],
    )
    L.func(
        "opt_variant_debug",
        ("opt", "type_variant"),
        "str",
        lambda: [
            L.ret(
                L.match(
                    e.v("arg"),
                    "v",
                    [("some", L.cat("Some(", L.call("variant_debug", e.v("v")), ")")), ("none", L.s("None"))],
                )
            )
        ],
    )
    L.func(
        "fk_action_sql",
        "fk_action",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(s)) for t, s, _ in FK_ACTIONS]))],
    )
    L.func(
        "fk_action_eq",
        ("tup", ("opt", "fk_action"), ("opt", "fk_action")),
        "bool",
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "x",
                    [
                        (
                            "some",
                            L.match(
                                L.a(1),
                                "y",
                                [
                                    (
                                        "some",
                                        L.match(
                                            e.v("x"), "_", [(t, L.is_tag(e.v("y"), [t])) for t, _, _ in FK_ACTIONS]
                                        ),
                                    ),
                                    ("none", L.false()),
                                ],
                            ),
                        ),
                        ("none", L.is_tag(L.a(1), ["none"])),
                    ],
                )
            )
        ],
    )
    L.func(
        "unify_types",
        ("tup", "type_prim", "type_prim"),
        ("opt", "type_prim"),
        lambda: [
            L.ret(
                table2(
                    L,
                    L.a(0),
                    L.a(1),
                    py_unify,
                    lambda v: L.none("type_prim") if v is None else L.some("type_prim", L.var("type_prim", v)),
                )
            )
        ],
    )
    L.func(
        "numeric_class",
        "type_prim",
        ("opt", "numeric_class"),
        lambda: [
            L.ret(
                L.match(
                    e.v("arg"),
                    "_",
                    [
                        (t, L.some("numeric_class", L.var("numeric_class", py_numeric_class(t))))
                        for t in PRIMS
                        if py_numeric_class(t) is not None
                    ],
                    L.none("numeric_class"),
                )
            )
        ],
    )
    L.func(
        "int_width",
        "type_prim",
        ("opt", "int_width"),
        lambda: [
            L.ret(
                L.match(
                    e.v("arg"),
                    "_",
                    [
                        (
                            t,
                            L.some(
                                "int_width",
                                L.mk("int_width", p("signed", L.true() if s else L.false()), p("bits", L.int_(b))),
                            ),
                        )
                        for t, (s, b) in INT_WIDTH.items()
                    ],
                    L.none("int_width"),
                )
            )
        ],
    )

    def numeric_assignable_value(v):
        if v == (True, True):
            return L.true()
        if v == (False, False):
            return L.false()
        return L.a(2)

    L.func(
        "numeric_assignable",
        ("tup", "type_prim", "type_prim", "bool"),
        "bool",
        lambda: [
            L.ret(
                table2(
                    L,
                    L.a(0),
                    L.a(1),
                    lambda x, y: (py_numeric_assignable(x, y, True), py_numeric_assignable(x, y, False)),
                    numeric_assignable_value,
                )
            )
        ],
    )

    L.func(
        "opt_str_eq",
        ("tup", ("opt", "str"), ("opt", "str")),
        "bool",
        lambda: [L.ret(schema_common.opt_str_eq(L, L.a(0), L.a(1)))],
    )

    def opt_custom_debug(x):
        return L.match(x, "c", [("some", L.cat("Some(", L.call("str_debug", e.v("c")), ")")), ("none", L.s("None"))])

    def bool_text(x):
        return L.cond(x, L.s("true"), L.s("false"))

    L.func(
        "type_debug",
        "type",
        "str",
        lambda: [
            L.ret(
                L.cat(
                    "Type { opt: ",
                    bool_text(L.arg("opt")),
                    ", type_: SimpleType { custom: ",
                    opt_custom_debug(L.arg("type", "custom")),
                    ", type_: ",
                    L.call("prim_debug", L.arg("type", "type")),
                    " } }",
                )
            )
        ],
    )

    # check_assignable over the facts of the source expression: `computed` (`is_computed`), `literal` (the value of
    # an integer literal), `sql_literal` (`is_sql_literal`); the caller has asserted the expression is a scalar.
    def literal_fits(left, v):
        cases = []
        for t, (signed, bits) in INT_WIDTH.items():
            if bits == 1:
                signed, bits = True, 8
            if signed:
                if bits == 64:
                    fits = L.true()
                else:
                    fits = L.and_(L.not_(L.lt(v, L.long(-(1 << (bits - 1))))), L.lt(v, L.long(1 << (bits - 1))))
            else:
                if bits == 64:
                    fits = L.not_(L.lt(v, L.long(0)))
                else:
                    fits = L.and_(L.not_(L.lt(v, L.long(0))), L.lt(v, L.long(1 << bits)))
            cases.append((t, fits))
        return L.match(left, "_", cases, L.call("numeric_assignable", e.tup(left, e.v("rp"), L.a(4))))

    L.func(
        "check_assignable",
        ("tup", "errs", ("list", "str"), "type", "type", "bool", ("opt", "long"), "bool"),
        None,
        lambda: [
            e.let("lp", e.fld(L.a(2), "type", "type")),
            e.let("rp", e.fld(L.a(3), "type", "type")),
            e.let(
                "assignable",
                L.cond(
                    L.and_(
                        L.is_some(L.call("numeric_class", e.v("lp"))), L.is_some(L.call("numeric_class", e.v("rp")))
                    ),
                    L.match(
                        L.a(5),
                        "lit",
                        [
                            ("some", literal_fits(e.v("lp"), e.v("lit"))),
                            ("none", L.call("numeric_assignable", e.tup(e.v("lp"), e.v("rp"), L.a(4)))),
                        ],
                    ),
                    L.and_(
                        L.is_some(L.call("unify_types", e.tup(e.v("lp"), e.v("rp")))),
                        L.not_(
                            L.and_(
                                L.is_tag(e.v("lp"), [t for t in PRIMS if TEMPORAL.get(t) == "date"]),
                                L.is_tag(e.v("rp"), [t for t in PRIMS if TEMPORAL.get(t) == "datetime"]),
                            )
                        ),
                    ),
                ),
            ),
            L.if_(
                L.not_(e.v("assignable")),
                L.ifel(
                    L.a(4),
                    [
                        L.m(
                            L.a(0),
                            "err",
                            e.tup(
                                L.a(1),
                                L.cat(
                                    "Expression has type ",
                                    L.call("prim_debug", e.v("rp")),
                                    " which is not assignable to ",
                                    L.call("prim_debug", e.v("lp")),
                                    "; use `cast` to convert it",
                                ),
                            ),
                        )
                    ],
                    [
                        L.m(
                            L.a(0),
                            "err",
                            e.tup(
                                L.a(1),
                                L.cat(
                                    "Expression has type ",
                                    L.call("prim_debug", e.v("rp")),
                                    " which is not assignable to ",
                                    L.call("prim_debug", e.v("lp")),
                                    " without losing values",
                                ),
                            ),
                        )
                    ],
                ),
            ),
            L.if_(
                L.and_(
                    L.not_(
                        L.call("opt_str_eq", e.tup(e.fld(L.a(2), "type", "custom"), e.fld(L.a(3), "type", "custom")))
                    ),
                    L.not_(L.is_tag(e.v("rp"), ["any_null"])),
                    L.not_(L.and_(L.is_tag(e.fld(L.a(3), "type", "custom"), ["none"]), L.a(6))),
                ),
                L.m(
                    L.a(0),
                    "err",
                    e.tup(
                        L.a(1),
                        L.cat(
                            "Expression has custom type ",
                            opt_custom_debug(e.fld(L.a(3), "type", "custom")),
                            " which is not assignable to custom type ",
                            opt_custom_debug(e.fld(L.a(2), "type", "custom")),
                        ),
                    ),
                ),
            ),
            L.if_(
                L.and_(L.not_(e.fld(L.a(2), "opt")), e.fld(L.a(3), "opt")),
                L.m(L.a(0), "err", e.tup(L.a(1), L.s("Expression is optional but destination is not"))),
            ),
        ],
    )

    def mk_type(tag, custom=None, opt=False):
        return L.mk(
            "type",
            p("opt", L.true() if opt else L.false()),
            p(
                "type",
                L.mk(
                    "type_simple",
                    p("custom", custom if custom is not None else L.none("str")),
                    p("type", L.var("type_prim", tag)),
                ),
            ),
        )

    L.mk_type = mk_type
    for name, tag in TYPE_FNS.items():
        L.func("type_" + name, "()", "type", lambda tag=tag: [L.ret(mk_type(tag))])
    L.func(
        "type_simple_of",
        "type_prim",
        "type_simple",
        lambda: [L.ret(L.mk("type_simple", p("custom", L.none("str")), p("type", e.v("arg"))))],
    )
    L.func(
        "type_opt",
        "type",
        "type",
        lambda: [L.ret(L.mk("type", p("opt", L.true()), p("type", L.arg("type"))))],
    )

    FT_FIELDS = ["auto_increment", "default", "max_len", "precision", "scale", "type", "variant"]

    def ft(src=None, **values):
        """A field type: the fields of `src` (or the defaults) with `values` replaced."""
        defaults = {
            "auto_increment": L.false(),
            "default": L.none("expr"),
            "max_len": L.none("uint"),
            "precision": L.none("ubyte"),
            "scale": L.none("ubyte"),
            "variant": L.none("type_variant"),
        }
        out = []
        for k in FT_FIELDS:
            if k in values:
                out.append(p(k, values[k]))
            elif src is not None:
                out.append(p(k, e.fld(src, k)))
            else:
                out.append(p(k, defaults[k]))
        return L.mk("field_type", *out)

    L.ft = ft
    for name, (tag, variant) in FIELD_FNS.items():
        L.func(
            "field_" + name,
            "()",
            "field_type",
            lambda tag=tag, variant=variant: [
                L.ret(
                    ft(
                        type=mk_type(tag),
                        **(
                            {"variant": L.some("type_variant", L.var("type_variant", variant))}
                            if variant is not None
                            else {}
                        ),
                    )
                )
            ],
        )
    L.func(
        "field_opt",
        "field_type",
        "field_type",
        lambda: [L.ret(ft(e.v("arg"), type=L.mk("type", p("opt", L.true()), p("type", L.arg("type", "type")))))],
    )
    L.func("field_auto_increment", "field_type", "field_type", lambda: [L.ret(ft(e.v("arg"), auto_increment=L.true()))])
    L.func(
        "field_default",
        ("tup", "field_type", "expr"),
        "field_type",
        lambda: [L.ret(ft(L.a(0), default=L.some("expr", L.a(1))))],
    )
    L.func(
        "field_max_len",
        ("tup", "field_type", "uint"),
        "field_type",
        lambda: [L.ret(ft(L.a(0), max_len=L.some("uint", L.a(1))))],
    )
    L.func(
        "field_precision",
        ("tup", "field_type", "ubyte"),
        "field_type",
        lambda: [L.ret(ft(L.a(0), precision=L.some("ubyte", L.a(1))))],
    )
    L.func(
        "field_scale",
        ("tup", "field_type", "ubyte"),
        "field_type",
        lambda: [L.ret(ft(L.a(0), scale=L.some("ubyte", L.a(1))))],
    )

    def sized(name):
        return L.match(
            L.arg("max_len"), "ml", [("some", L.cat(name + "(", L.to_s(e.v("ml")), ")")), ("none", L.s(name))]
        )

    def prec(name):
        return L.match(
            L.arg("precision"), "pr", [("some", L.cat(name + "(", L.to_s(e.v("pr")), ")")), ("none", L.s(name))]
        )

    def plain_sql(t):
        static = {
            "i8": "tinyint",
            "i16": "smallint",
            "any_null": "int",
            "any_int": "int",
            "i32": "int",
            "i64": "bigint",
            "u8": "tinyint unsigned",
            "u16": "smallint unsigned",
            "u32": "int unsigned",
            "u64": "bigint unsigned",
            "f32": "float",
            "any_float": "double",
            "f64": "double",
            "bool": "boolean",
        }
        if t in static:
            return L.s(static[t])
        if t in DECIMALS:
            return L.match(
                L.arg("precision"),
                "pr",
                [
                    (
                        "some",
                        L.match(
                            L.arg("scale"),
                            "sc",
                            [
                                ("some", L.cat("decimal(", L.to_s(e.v("pr")), ", ", L.to_s(e.v("sc")), ")")),
                                ("none", L.cat("decimal(", L.to_s(e.v("pr")), ")")),
                            ],
                        ),
                    ),
                    ("none", L.s("decimal")),
                ],
            )
        if t == "string":
            return L.match(
                L.arg("max_len"), "ml", [("some", L.cat("varchar(", L.to_s(e.v("ml")), ")")), ("none", L.s("longtext"))]
            )
        if t == "bytes":
            return L.match(
                L.arg("max_len"),
                "ml",
                [("some", L.cat("varbinary(", L.to_s(e.v("ml")), ")")), ("none", L.s("longblob"))],
            )
        kind = TEMPORAL[t]
        if kind == "date":
            return L.s("date")
        if kind == "time":
            return prec("time")
        return prec("datetime")

    def variant_sql(v):
        static = {
            "tiny_text": "tinytext",
            "text": "text",
            "medium_text": "mediumtext",
            "tiny_blob": "tinyblob",
            "blob": "blob",
            "medium_blob": "mediumblob",
            "year": "year",
        }
        if v in static:
            return L.s(static[v])
        if v == "mediumint":
            return L.cond(L.is_tag(L.arg("type", "type", "type"), ["u32"]), L.s("mediumint unsigned"), L.s("mediumint"))
        if v in ("char", "binary"):
            return sized(v)
        return prec("timestamp")

    L.func(
        "to_sql_type",
        "field_type",
        "str",
        lambda: [
            e.let(
                "base",
                L.match(
                    L.arg("variant"),
                    "vr",
                    [
                        ("some", L.match(e.v("vr"), "_", [(v, variant_sql(v)) for v in VARIANTS])),
                        ("none", L.match(L.arg("type", "type", "type"), "_", [(t, plain_sql(t)) for t in PRIMS])),
                    ],
                ),
            ),
            L.ret(L.cond(L.arg("auto_increment"), L.cat(e.v("base"), " auto_increment"), e.v("base"))),
        ],
    )

    # `{:e}` of the float whose host text is `text` (Rust's LowerExp: shortest digits, `d.ddde<exp>`)
    L.func(
        "float_exp",
        "str",
        "str",
        lambda: [
            e.let("fd", L.call("float_digits", e.v("arg"))),
            e.let("sign", L.cond(e.fld(e.v("fd"), "neg"), L.s("-"), L.s(""))),
            L.if_(
                L.not_(L.eq(e.fld(e.v("fd"), "special"), L.s(""))),
                L.ret(L.cat(e.v("sign"), e.fld(e.v("fd"), "special"))),
            ),
            e.let("ds", e.fld(e.v("fd"), "digits")),
            L.if_(L.eq(L.len_(e.v("ds")), L.int_(0)), L.ret(L.cat(e.v("sign"), "0e0"))),
            e.let("out", e.list_new(e.mb.types_byte())),
            L.push(e.v("out"), L.get(e.v("ds"), L.int_(0))),
            L.if_(
                L.lt(L.int_(1), L.len_(e.v("ds"))),
                L.each(e.call(e.mb.eval_str_utf8(), L.s(".")), "pc", L.push(e.v("out"), e.v("pc"))),
                L.range_(
                    L.sub(L.len_(e.v("ds")), L.int_(1)),
                    "di",
                    L.push(e.v("out"), L.get(e.v("ds"), L.add(e.v("di"), L.int_(1)))),
                ),
            ),
            L.ret(
                L.cat(e.v("sign"), L.call("utf8", e.v("out")), "e", L.to_s(L.sub(e.fld(e.v("fd"), "point"), L.int_(1))))
            ),
        ],
    )

    # ---- schema

    L.record("pk", [("fields", ("list", "str"))])
    L.record(
        "fk",
        [
            ("fields", ("list", ("tup", "str", "str"))),
            ("on_delete", ("opt", "fk_action")),
            ("on_update", ("opt", "fk_action")),
            ("remote_table", "str"),
        ],
    )
    L.union("ctype", [("foreign_key", "fk"), ("primary_key", "pk")])
    L.obj(
        "version",
        [("tables", ("list", "table")), ("custom_types", ("list", "custom_type")), ("built", "bool")],
        getters=["tables", "custom_types", "built"],
    )
    L.obj(
        "table",
        [
            ("version", "version"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("fields", ("list", "field")),
            ("indices", ("list", "index")),
            ("constraints", ("list", "constraint")),
        ],
    )
    L.obj("field", [("table", "table"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "field_type")])
    L.obj(
        "index",
        [
            ("table", "table"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("fields", ("list", "str")),
            ("unique", "bool"),
        ],
    )
    L.obj("constraint", [("table", "table"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "ctype")])
    L.obj(
        "custom_type",
        [
            ("version", "version"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("rust_type", "str"),
            ("base", "type"),
        ],
    )

    L.func(
        "version_new",
        "()",
        "version",
        lambda: [
            L.ret(
                L.new(
                    "version",
                    p("tables", L.new_list("table")),
                    p("custom_types", L.new_list("custom_type")),
                    p("built", L.false()),
                )
            )
        ],
    )
    L.func(
        "version_table",
        ("tup", "version", "str"),
        "table",
        lambda: [
            check_open(L, L.a(0)),
            L.if_(
                contains(L, L.g(L.a(0), "tables"), lambda t: L.g(t, "id"), L.a(1)),
                L.panic("Table ", L.a(1), " already exists"),
            ),
            e.let(
                "t",
                L.new(
                    "table",
                    p("version", L.a(0)),
                    p("id", L.a(1)),
                    p("renamed_from", L.none("str")),
                    p("fields", L.new_list("field")),
                    p("indices", L.new_list("index")),
                    p("constraints", L.new_list("constraint")),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "tables"), e.v("t"), lambda t: L.g(t, "id")),
            L.ret(e.v("t")),
        ],
    )
    # `version.custom_type(id).rust_type(rust_type).base_type(base)`
    L.func(
        "version_custom_type",
        ("tup", "version", "str", "str", "type"),
        "custom_type",
        lambda: [
            check_open(L, L.a(0)),
            e.let(
                "c",
                L.new(
                    "custom_type",
                    p("version", L.a(0)),
                    p("id", L.a(1)),
                    p("renamed_from", L.none("str")),
                    p("rust_type", L.a(2)),
                    p("base", L.a(3)),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "custom_types"), e.v("c"), lambda c: L.g(c, "id")),
            L.ret(e.v("c")),
        ],
    )
    L.method("version", "seal", "()", None, lambda: [e.mb.set(L.inner("built"), L.true())])
    # The crate's `build` marks the version built and doesn't refuse a second call.
    L.func("version_build", "version", None, lambda: [L.m(e.v("arg"), "seal")])
    for obj in ["table", "field", "index", "constraint", "custom_type"]:
        L.method(
            obj, "set_renamed_from", "str", None, lambda: [e.mb.set(L.inner("renamed_from"), L.some("str", e.v("arg")))]
        )
    L.method("constraint", "set_type", "ctype", None, lambda: [e.mb.set(L.inner("type"), e.v("arg"))])

    for obj in ["table", "field", "index", "constraint", "custom_type"]:
        L.func(
            obj + "_renamed_from",
            ("tup", obj, "str"),
            None,
            lambda obj=obj: [check_open(L, version_of(L, obj, L.a(0))), L.m(L.a(0), "set_renamed_from", L.a(1))],
        )
    for which in ["on_delete", "on_update"]:

        def set_action(which=which):
            def fk_with(x):
                vals = {k: e.fld(x, k) for k in ["fields", "on_delete", "on_update", "remote_table"]}
                vals[which] = L.some("fk_action", L.a(1))
                return L.mk("fk", *[p(k, v) for k, v in vals.items()])

            return [
                check_open(L, version_of(L, "constraint", L.a(0))),
                e.match_of(
                    L.g(L.a(0), "type"),
                    "ct",
                    e.seq(),
                    ("foreign_key", L.m(L.a(0), "set_type", L.var("ctype", "foreign_key", fk_with(e.v("ct"))))),
                ),
            ]

        L.func("constraint_" + which, ("tup", "constraint", "fk_action"), None, set_action)
    L.func(
        "custom_type_field_type",
        "custom_type",
        "field_type",
        lambda: [
            e.let("base", L.g(e.v("arg"), "base")),
            L.ret(
                ft(
                    type=L.mk(
                        "type",
                        p("opt", e.fld(e.v("base"), "opt")),
                        p(
                            "type",
                            L.mk(
                                "type_simple",
                                p("custom", L.some("str", L.g(e.v("arg"), "rust_type"))),
                                p("type", e.fld(e.v("base"), "type", "type")),
                            ),
                        ),
                    )
                )
            ),
        ],
    )
    L.func(
        "table_field",
        ("tup", "table", "str", "field_type"),
        "field",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            L.if_(
                contains(L, L.g(L.a(0), "fields"), lambda f: L.g(f, "id"), L.a(1)),
                L.panic("Field ", L.a(1), " already exists on table ", L.g(L.a(0), "id")),
            ),
            e.let(
                "f",
                L.new(
                    "field", p("table", L.a(0)), p("id", L.a(1)), p("renamed_from", L.none("str")), p("type", L.a(2))
                ),
            ),
            sorted_put(L, L.g(L.a(0), "fields"), e.v("f"), lambda f: L.g(f, "id")),
            L.ret(e.v("f")),
        ],
    )

    def field_ids(fields):
        return [
            e.let("ids", L.new_list("str")),
            L.each(fields, "f", L.push(e.v("ids"), L.g(e.v("f"), "id"))),
        ]

    for name, unique in [("index", False), ("unique_index", True)]:
        L.func(
            "table_" + name,
            ("tup", "table", "str", ("list", "field")),
            "index",
            lambda unique=unique: [
                check_open(L, L.g(L.a(0), "version")),
                *field_ids(L.a(2)),
                e.let(
                    "i",
                    L.new(
                        "index",
                        p("table", L.a(0)),
                        p("id", L.a(1)),
                        p("renamed_from", L.none("str")),
                        p("fields", e.v("ids")),
                        p("unique", L.true() if unique else L.false()),
                    ),
                ),
                sorted_put(L, L.g(L.a(0), "indices"), e.v("i"), lambda i: L.g(i, "id")),
                L.ret(e.v("i")),
            ],
        )

    def put_constraint(id_, type_):
        return schema_common.put_constraint(L, lambda: id_, type_)

    # The primary key is always named `PRIMARY` (MariaDB's name for it).
    L.func(
        "table_primary_key",
        ("tup", "table", ("list", "field")),
        "constraint",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            *field_ids(L.a(1)),
            *put_constraint(L.s("PRIMARY"), L.var("ctype", "primary_key", L.mk("pk", p("fields", e.v("ids"))))),
        ],
    )
    L.func(
        "table_foreign_key",
        ("tup", "table", "str", ("list", ("tup", "field", "field"))),
        "constraint",
        lambda: [
            e.let("remote", L.g(L.g(L.at(L.get(L.a(2), L.int_(0)), 1), "table"), "id")),
            check_open(L, L.g(L.a(0), "version")),
            e.let("pairs", L.new_list(("tup", "str", "str"))),
            L.each(
                L.a(2),
                "pr",
                L.push(e.v("pairs"), e.tup(L.g(L.at(e.v("pr"), 0), "id"), L.g(L.at(e.v("pr"), 1), "id"))),
            ),
            *put_constraint(
                L.a(1),
                L.var(
                    "ctype",
                    "foreign_key",
                    L.mk(
                        "fk",
                        p("fields", e.v("pairs")),
                        p("on_delete", L.none("fk_action")),
                        p("on_update", L.none("fk_action")),
                        p("remote_table", e.v("remote")),
                    ),
                ),
            ),
        ],
    )

    # ---- migration nodes

    L.obj(
        "node_table",
        [
            ("def", "table"),
            ("table_id", "str"),
            ("constraints", ("list", "constraint")),
            ("indices", ("list", "index")),
        ],
    )
    L.record("node_field", [("def", "field"), ("table_id", "str"), ("table_renamed_from", ("opt", "str"))])
    L.record(
        "node_index",
        [
            ("def", "index"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("fields_old_ids", ("list", "str")),
        ],
    )
    L.record(
        "node_constraint",
        [
            ("def", "constraint"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("type_old_ids", "ctype"),
            ("remote_keys", ("list", "str")),
            ("column_types", ("list", "str")),
        ],
    )
    L.union(
        "node",
        [("constraint", "node_constraint"), ("field", "node_field"), ("index", "node_index"), ("table", "node_table")],
    )
    L.method(
        "node_table",
        "put_constraint",
        "constraint",
        None,
        lambda: [sorted_put(L, L.inner("constraints"), e.v("arg"), lambda c: L.g(c, "id"))],
    )
    L.method(
        "node_table",
        "put_index",
        "index",
        None,
        lambda: [sorted_put(L, L.inner("indices"), e.v("arg"), lambda i: L.g(i, "id"))],
    )
    L.obj(
        "migrate_ctx",
        [
            ("errs", "errs"),
            ("statements", ("list", "str")),
            ("table_sql_names", ("map", "str", "str")),
            ("version", "version"),
        ],
    )
    graphmigrate.declare(L, ordering=True)

    L.func(
        "node_table_new",
        "table",
        "node_table",
        lambda: [
            *copy_list(L, "constraint", L.g(e.v("arg"), "constraints"), "cs"),
            *copy_list(L, "index", L.g(e.v("arg"), "indices"), "is"),
            L.ret(
                L.new(
                    "node_table",
                    p("def", e.v("arg")),
                    p("table_id", L.g(e.v("arg"), "id")),
                    p("constraints", e.v("cs")),
                    p("indices", e.v("is")),
                )
            ),
        ],
    )
    L.func(
        "node_clone",
        "node",
        "node",
        lambda: [
            L.ret(
                L.match(
                    e.v("arg"),
                    "n",
                    [
                        (
                            "table",
                            L.val(
                                *copy_list(L, "constraint", L.g(e.v("n"), "constraints"), "cs"),
                                *copy_list(L, "index", L.g(e.v("n"), "indices"), "is"),
                                L.var(
                                    "node",
                                    "table",
                                    L.new(
                                        "node_table",
                                        p("def", L.g(e.v("n"), "def")),
                                        p("table_id", L.g(e.v("n"), "table_id")),
                                        p("constraints", e.v("cs")),
                                        p("indices", e.v("is")),
                                    ),
                                ),
                            ),
                        ),
                        ("field", L.var("node", "field", e.v("n"))),
                        ("index", L.var("node", "index", e.v("n"))),
                        ("constraint", L.var("node", "constraint", e.v("n"))),
                    ],
                )
            )
        ],
    )

    def field_of(table, fid):
        return L.unwrap(find(L, L.g(table, "fields"), lambda f: L.g(f, "id"), fid, "field"), "field missing")

    def old_field_id(table, fid):
        """The pre-rename id of the field `fid` of `table`."""
        return L.opt_or(L.g(field_of(table, fid), "renamed_from"), "ofr", fid)

    L.func(
        "strs_set_eq",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            L.each(L.a(0), "x", L.if_(L.not_(contains(L, L.a(1), lambda y: y, e.v("x"))), L.ret(L.false()))),
            L.each(L.a(1), "x", L.if_(L.not_(contains(L, L.a(0), lambda y: y, e.v("x"))), L.ret(L.false()))),
            L.ret(L.true()),
        ],
    )
    # the field's SQL type, without auto increment
    L.func(
        "column_type",
        ("tup", "table", "str"),
        "str",
        lambda: [L.ret(L.call("to_sql_type", ft(L.g(field_of(L.a(0), L.a(1)), "type"), auto_increment=L.false())))],
    )

    def entry(key, deps, tag, body):
        return sorted_put(
            L,
            e.v("out"),
            L.mk("gentry", p("key", key), p("deps", deps), p("body", L.var("node", tag, body))),
            lambda x: e.fld(x, "key"),
        )

    def fk_case():
        ct = e.v("ct")
        return L.val(
            e.let("rt_key", e.fld(ct, "remote_table")),
            L.push(e.v("deps"), gid(L, GID_TABLE, e.v("rt_key"))),
            L.each(
                e.fld(ct, "fields"),
                "pr",
                L.push(e.v("deps"), gid(L, GID_FIELD, e.v("tid"), L.at(e.v("pr"), 0))),
                L.push(e.v("deps"), gid(L, GID_FIELD, e.v("rt_key"), L.at(e.v("pr"), 1))),
            ),
            e.let(
                "remote",
                L.unwrap(
                    find(L, L.g(e.v("arg"), "tables"), lambda t: L.g(t, "id"), e.v("rt_key"), "table"),
                    "remote table missing",
                ),
            ),
            e.let("remote_fields", L.new_list("str")),
            L.each(e.fld(ct, "fields"), "pr", L.push(e.v("remote_fields"), L.at(e.v("pr"), 1))),
            L.each(
                L.g(e.v("remote"), "constraints"),
                "rc",
                e.match_of(
                    L.g(e.v("rc"), "type"),
                    "rpk",
                    e.seq(),
                    (
                        "primary_key",
                        L.if_(
                            L.call("strs_set_eq", e.tup(e.fld(e.v("rpk"), "fields"), e.v("remote_fields"))),
                            L.push(e.v("remote_keys"), gid(L, GID_CONSTRAINT, e.v("rt_key"), L.g(e.v("rc"), "id"))),
                        ),
                    ),
                ),
            ),
            L.each(
                L.g(e.v("remote"), "indices"),
                "ri",
                L.if_(
                    L.and_(
                        L.g(e.v("ri"), "unique"),
                        L.call("strs_set_eq", e.tup(L.g(e.v("ri"), "fields"), e.v("remote_fields"))),
                    ),
                    L.push(e.v("remote_keys"), gid(L, GID_INDEX, e.v("rt_key"), L.g(e.v("ri"), "id"))),
                ),
            ),
            L.each(e.v("remote_keys"), "rk", L.push(e.v("deps"), e.v("rk"))),
            L.each(
                e.fld(ct, "fields"),
                "pr",
                L.push(e.v("column_types"), L.call("column_type", e.tup(e.v("t"), L.at(e.v("pr"), 0)))),
                L.push(e.v("column_types"), L.call("column_type", e.tup(e.v("remote"), L.at(e.v("pr"), 1)))),
            ),
            e.let("old_pairs", L.new_list(("tup", "str", "str"))),
            L.each(
                e.fld(ct, "fields"),
                "pr",
                L.push(
                    e.v("old_pairs"),
                    e.tup(old_field_id(e.v("t"), L.at(e.v("pr"), 0)), old_field_id(e.v("remote"), L.at(e.v("pr"), 1))),
                ),
            ),
            L.var(
                "ctype",
                "foreign_key",
                L.mk(
                    "fk",
                    p("fields", e.v("old_pairs")),
                    p("on_delete", e.fld(ct, "on_delete")),
                    p("on_update", e.fld(ct, "on_update")),
                    p("remote_table", L.opt_or(L.g(e.v("remote"), "renamed_from"), "rrf", e.v("rt_key"))),
                ),
            ),
        )

    L.func(
        "to_migrate_nodes",
        "version",
        ("list", "gentry"),
        lambda: [
            e.let("out", L.new_list("gentry")),
            L.each(
                L.g(e.v("arg"), "tables"),
                "t",
                e.let("tid", L.g(e.v("t"), "id")),
                e.let("tkey", gid(L, GID_TABLE, e.v("tid"))),
                e.let("trf", L.g(e.v("t"), "renamed_from")),
                entry(e.v("tkey"), L.new_list("str"), "table", L.call("node_table_new", e.v("t"))),
                L.each(
                    L.g(e.v("t"), "fields"),
                    "f",
                    entry(
                        gid(L, GID_FIELD, e.v("tid"), L.g(e.v("f"), "id")),
                        L.new_list("str", e.v("tkey")),
                        "field",
                        L.mk(
                            "node_field",
                            p("def", e.v("f")),
                            p("table_id", e.v("tid")),
                            p("table_renamed_from", e.v("trf")),
                        ),
                    ),
                ),
                L.each(
                    L.g(e.v("t"), "indices"),
                    "ix",
                    e.let("deps", L.new_list("str", e.v("tkey"))),
                    e.let("old_ids", L.new_list("str")),
                    L.each(
                        L.g(e.v("ix"), "fields"),
                        "fk",
                        L.push(e.v("deps"), gid(L, GID_FIELD, e.v("tid"), e.v("fk"))),
                        L.push(e.v("old_ids"), old_field_id(e.v("t"), e.v("fk"))),
                    ),
                    entry(
                        gid(L, GID_INDEX, e.v("tid"), L.g(e.v("ix"), "id")),
                        e.v("deps"),
                        "index",
                        L.mk(
                            "node_index",
                            p("def", e.v("ix")),
                            p("table_id", e.v("tid")),
                            p("table_renamed_from", e.v("trf")),
                            p("fields_old_ids", e.v("old_ids")),
                        ),
                    ),
                ),
                L.each(
                    L.g(e.v("t"), "constraints"),
                    "c",
                    e.let("deps", L.new_list("str", e.v("tkey"))),
                    e.let("remote_keys", L.new_list("str")),
                    e.let("column_types", L.new_list("str")),
                    e.let(
                        "old_type",
                        L.match(
                            L.g(e.v("c"), "type"),
                            "ct",
                            [
                                (
                                    "primary_key",
                                    L.val(
                                        e.let("old_ids", L.new_list("str")),
                                        L.each(
                                            e.fld(e.v("ct"), "fields"),
                                            "fk",
                                            L.push(e.v("deps"), gid(L, GID_FIELD, e.v("tid"), e.v("fk"))),
                                            L.push(e.v("old_ids"), old_field_id(e.v("t"), e.v("fk"))),
                                        ),
                                        L.var("ctype", "primary_key", L.mk("pk", p("fields", e.v("old_ids")))),
                                    ),
                                ),
                                ("foreign_key", fk_case()),
                            ],
                        ),
                    ),
                    entry(
                        gid(L, GID_CONSTRAINT, e.v("tid"), L.g(e.v("c"), "id")),
                        e.v("deps"),
                        "constraint",
                        L.mk(
                            "node_constraint",
                            p("def", e.v("c")),
                            p("table_id", e.v("tid")),
                            p("table_renamed_from", e.v("trf")),
                            p("type_old_ids", e.v("old_type")),
                            p("remote_keys", e.v("remote_keys")),
                            p("column_types", e.v("column_types")),
                        ),
                    ),
                ),
            ),
            L.ret(e.v("out")),
        ],
    )
