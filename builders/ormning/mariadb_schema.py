"""good-ormning-mariadb.atz, schema part: the SQL types and their relations (the crate's `mariadb::types`, plus the
type relations of `mariadb::query::expr` that only look at types: `numeric_class`, `int_width`, `numeric_assignable`,
`check_assignable`), the version builder (tables, fields, indices, constraints, custom types) and the migration
graph nodes (`mariadb::schema`, `mariadb::graph`, the `Version` handles of `mariadb/mod.rs`)."""

from ..eco_mb import entry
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
    builder = L.builder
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
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(PRIM_DEBUG[t])) for t in PRIMS]))],
    )
    L.func(
        "temporal",
        "type_prim",
        ("opt", "temporal"),
        lambda: [
            L.ret(
                L.match(
                    builder.use("arg"),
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
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(VARIANT_DEBUG[t])) for t in VARIANTS]))],
    )
    L.func(
        "opt_variant_debug",
        ("opt", "type_variant"),
        "str",
        lambda: [
            L.ret(
                L.match(
                    builder.use("arg"),
                    "v",
                    [("some", L.cat("Some(", L.call("variant_debug", builder.use("v")), ")")), ("none", L.s("None"))],
                )
            )
        ],
    )
    L.func(
        "fk_action_sql",
        "fk_action",
        "str",
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(s)) for t, s, _ in FK_ACTIONS]))],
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
                                            builder.use("x"),
                                            "_",
                                            [(t, L.is_tag(builder.use("y"), [t])) for t, _, _ in FK_ACTIONS],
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
                    builder.use("arg"),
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
                    builder.use("arg"),
                    "_",
                    [
                        (
                            t,
                            L.some(
                                "int_width",
                                L.mk(
                                    "int_width", entry("signed", L.true() if s else L.false()), entry("bits", L.int_(b))
                                ),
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
        return L.match(
            x, "c", [("some", L.cat("Some(", L.call("str_debug", builder.use("c")), ")")), ("none", L.s("None"))]
        )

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
        return L.match(left, "_", cases, L.call("numeric_assignable", builder.tuple(left, builder.use("rp"), L.a(4))))

    L.func(
        "check_assignable",
        ("tup", "errs", ("list", "str"), "type", "type", "bool", ("opt", "long"), "bool"),
        None,
        lambda: [
            builder.let("lp", builder.field(L.a(2), "type", "type")),
            builder.let("rp", builder.field(L.a(3), "type", "type")),
            builder.let(
                "assignable",
                L.cond(
                    L.and_(
                        L.is_some(L.call("numeric_class", builder.use("lp"))),
                        L.is_some(L.call("numeric_class", builder.use("rp"))),
                    ),
                    L.match(
                        L.a(5),
                        "lit",
                        [
                            ("some", literal_fits(builder.use("lp"), builder.use("lit"))),
                            (
                                "none",
                                L.call(
                                    "numeric_assignable", builder.tuple(builder.use("lp"), builder.use("rp"), L.a(4))
                                ),
                            ),
                        ],
                    ),
                    L.and_(
                        L.is_some(L.call("unify_types", builder.tuple(builder.use("lp"), builder.use("rp")))),
                        L.not_(
                            L.and_(
                                L.is_tag(builder.use("lp"), [t for t in PRIMS if TEMPORAL.get(t) == "date"]),
                                L.is_tag(builder.use("rp"), [t for t in PRIMS if TEMPORAL.get(t) == "datetime"]),
                            )
                        ),
                    ),
                ),
            ),
            L.if_(
                L.not_(builder.use("assignable")),
                L.ifel(
                    L.a(4),
                    [
                        L.m(
                            L.a(0),
                            "err",
                            builder.tuple(
                                L.a(1),
                                L.cat(
                                    "Expression has type ",
                                    L.call("prim_debug", builder.use("rp")),
                                    " which is not assignable to ",
                                    L.call("prim_debug", builder.use("lp")),
                                    "; use `cast` to convert it",
                                ),
                            ),
                        )
                    ],
                    [
                        L.m(
                            L.a(0),
                            "err",
                            builder.tuple(
                                L.a(1),
                                L.cat(
                                    "Expression has type ",
                                    L.call("prim_debug", builder.use("rp")),
                                    " which is not assignable to ",
                                    L.call("prim_debug", builder.use("lp")),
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
                        L.call(
                            "opt_str_eq",
                            builder.tuple(
                                builder.field(L.a(2), "type", "custom"), builder.field(L.a(3), "type", "custom")
                            ),
                        )
                    ),
                    L.not_(L.is_tag(builder.use("rp"), ["any_null"])),
                    L.not_(L.and_(L.is_tag(builder.field(L.a(3), "type", "custom"), ["none"]), L.a(6))),
                ),
                L.m(
                    L.a(0),
                    "err",
                    builder.tuple(
                        L.a(1),
                        L.cat(
                            "Expression has custom type ",
                            opt_custom_debug(builder.field(L.a(3), "type", "custom")),
                            " which is not assignable to custom type ",
                            opt_custom_debug(builder.field(L.a(2), "type", "custom")),
                        ),
                    ),
                ),
            ),
            L.if_(
                L.and_(L.not_(builder.field(L.a(2), "opt")), builder.field(L.a(3), "opt")),
                L.m(L.a(0), "err", builder.tuple(L.a(1), L.s("Expression is optional but destination is not"))),
            ),
        ],
    )

    def mk_type(tag, custom=None, opt=False):
        return L.mk(
            "type",
            entry("opt", L.true() if opt else L.false()),
            entry(
                "type",
                L.mk(
                    "type_simple",
                    entry("custom", custom if custom is not None else L.none("str")),
                    entry("type", L.var("type_prim", tag)),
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
        lambda: [L.ret(L.mk("type_simple", entry("custom", L.none("str")), entry("type", builder.use("arg"))))],
    )
    L.func(
        "type_opt",
        "type",
        "type",
        lambda: [L.ret(L.mk("type", entry("opt", L.true()), entry("type", L.arg("type"))))],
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
                out.append(entry(k, values[k]))
            elif src is not None:
                out.append(entry(k, builder.field(src, k)))
            else:
                out.append(entry(k, defaults[k]))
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
        lambda: [
            L.ret(
                ft(builder.use("arg"), type=L.mk("type", entry("opt", L.true()), entry("type", L.arg("type", "type"))))
            )
        ],
    )
    L.func(
        "field_auto_increment",
        "field_type",
        "field_type",
        lambda: [L.ret(ft(builder.use("arg"), auto_increment=L.true()))],
    )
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
            L.arg("max_len"), "ml", [("some", L.cat(name + "(", L.to_s(builder.use("ml")), ")")), ("none", L.s(name))]
        )

    def prec(name):
        return L.match(
            L.arg("precision"), "pr", [("some", L.cat(name + "(", L.to_s(builder.use("pr")), ")")), ("none", L.s(name))]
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
                                (
                                    "some",
                                    L.cat("decimal(", L.to_s(builder.use("pr")), ", ", L.to_s(builder.use("sc")), ")"),
                                ),
                                ("none", L.cat("decimal(", L.to_s(builder.use("pr")), ")")),
                            ],
                        ),
                    ),
                    ("none", L.s("decimal")),
                ],
            )
        if t == "string":
            return L.match(
                L.arg("max_len"),
                "ml",
                [("some", L.cat("varchar(", L.to_s(builder.use("ml")), ")")), ("none", L.s("longtext"))],
            )
        if t == "bytes":
            return L.match(
                L.arg("max_len"),
                "ml",
                [("some", L.cat("varbinary(", L.to_s(builder.use("ml")), ")")), ("none", L.s("longblob"))],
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
            builder.let(
                "base",
                L.match(
                    L.arg("variant"),
                    "vr",
                    [
                        ("some", L.match(builder.use("vr"), "_", [(v, variant_sql(v)) for v in VARIANTS])),
                        ("none", L.match(L.arg("type", "type", "type"), "_", [(t, plain_sql(t)) for t in PRIMS])),
                    ],
                ),
            ),
            L.ret(L.cond(L.arg("auto_increment"), L.cat(builder.use("base"), " auto_increment"), builder.use("base"))),
        ],
    )

    # `{:e}` of the float whose host text is `text` (Rust's LowerExp: shortest digits, `d.ddde<exp>`)
    L.func(
        "float_exp",
        "str",
        "str",
        lambda: [
            builder.let("fd", L.call("float_digits", builder.use("arg"))),
            builder.let("sign", L.cond(builder.field(builder.use("fd"), "neg"), L.s("-"), L.s(""))),
            L.if_(
                L.not_(L.eq(builder.field(builder.use("fd"), "special"), L.s(""))),
                L.ret(L.cat(builder.use("sign"), builder.field(builder.use("fd"), "special"))),
            ),
            builder.let("ds", builder.field(builder.use("fd"), "digits")),
            L.if_(L.eq(L.len_(builder.use("ds")), L.int_(0)), L.ret(L.cat(builder.use("sign"), "0e0"))),
            builder.let("out", builder.list_new(builder.module_builder.types_byte())),
            L.push(builder.use("out"), L.get(builder.use("ds"), L.int_(0))),
            L.if_(
                L.lt(L.int_(1), L.len_(builder.use("ds"))),
                L.each(
                    builder.call(builder.module_builder.eval_str_utf8(), L.s(".")),
                    "pc",
                    L.push(builder.use("out"), builder.use("pc")),
                ),
                L.range_(
                    L.sub(L.len_(builder.use("ds")), L.int_(1)),
                    "di",
                    L.push(builder.use("out"), L.get(builder.use("ds"), L.add(builder.use("di"), L.int_(1)))),
                ),
            ),
            L.ret(
                L.cat(
                    builder.use("sign"),
                    L.call("utf8", builder.use("out")),
                    "e",
                    L.to_s(L.sub(builder.field(builder.use("fd"), "point"), L.int_(1))),
                )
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
                    entry("tables", L.new_list("table")),
                    entry("custom_types", L.new_list("custom_type")),
                    entry("built", L.false()),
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
            builder.let(
                "t",
                L.new(
                    "table",
                    entry("version", L.a(0)),
                    entry("id", L.a(1)),
                    entry("renamed_from", L.none("str")),
                    entry("fields", L.new_list("field")),
                    entry("indices", L.new_list("index")),
                    entry("constraints", L.new_list("constraint")),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "tables"), builder.use("t"), lambda t: L.g(t, "id")),
            L.ret(builder.use("t")),
        ],
    )
    # `version.custom_type(id).rust_type(rust_type).base_type(base)`
    L.func(
        "version_custom_type",
        ("tup", "version", "str", "str", "type"),
        "custom_type",
        lambda: [
            check_open(L, L.a(0)),
            builder.let(
                "c",
                L.new(
                    "custom_type",
                    entry("version", L.a(0)),
                    entry("id", L.a(1)),
                    entry("renamed_from", L.none("str")),
                    entry("rust_type", L.a(2)),
                    entry("base", L.a(3)),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "custom_types"), builder.use("c"), lambda c: L.g(c, "id")),
            L.ret(builder.use("c")),
        ],
    )
    L.method("version", "seal", "()", None, lambda: [builder.module_builder.set(L.inner("built"), L.true())])
    # The crate's `build` marks the version built and doesn't refuse a second call.
    L.func("version_build", "version", None, lambda: [L.m(builder.use("arg"), "seal")])
    for obj in ["table", "field", "index", "constraint", "custom_type"]:
        L.method(
            obj,
            "set_renamed_from",
            "str",
            None,
            lambda: [builder.module_builder.set(L.inner("renamed_from"), L.some("str", builder.use("arg")))],
        )
    L.method(
        "constraint",
        "set_type",
        "ctype",
        None,
        lambda: [builder.module_builder.set(L.inner("type"), builder.use("arg"))],
    )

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
                vals = {k: builder.field(x, k) for k in ["fields", "on_delete", "on_update", "remote_table"]}
                vals[which] = L.some("fk_action", L.a(1))
                return L.mk("fk", *[entry(k, v) for k, v in vals.items()])

            return [
                check_open(L, version_of(L, "constraint", L.a(0))),
                builder.match_of(
                    L.g(L.a(0), "type"),
                    "ct",
                    builder.sequence(),
                    ("foreign_key", L.m(L.a(0), "set_type", L.var("ctype", "foreign_key", fk_with(builder.use("ct"))))),
                ),
            ]

        L.func("constraint_" + which, ("tup", "constraint", "fk_action"), None, set_action)
    L.func(
        "custom_type_field_type",
        "custom_type",
        "field_type",
        lambda: [
            builder.let("base", L.g(builder.use("arg"), "base")),
            L.ret(
                ft(
                    type=L.mk(
                        "type",
                        entry("opt", builder.field(builder.use("base"), "opt")),
                        entry(
                            "type",
                            L.mk(
                                "type_simple",
                                entry("custom", L.some("str", L.g(builder.use("arg"), "rust_type"))),
                                entry("type", builder.field(builder.use("base"), "type", "type")),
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
            builder.let(
                "f",
                L.new(
                    "field",
                    entry("table", L.a(0)),
                    entry("id", L.a(1)),
                    entry("renamed_from", L.none("str")),
                    entry("type", L.a(2)),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "fields"), builder.use("f"), lambda f: L.g(f, "id")),
            L.ret(builder.use("f")),
        ],
    )

    def field_ids(fields):
        return [
            builder.let("ids", L.new_list("str")),
            L.each(fields, "f", L.push(builder.use("ids"), L.g(builder.use("f"), "id"))),
        ]

    for name, unique in [("index", False), ("unique_index", True)]:
        L.func(
            "table_" + name,
            ("tup", "table", "str", ("list", "field")),
            "index",
            lambda unique=unique: [
                check_open(L, L.g(L.a(0), "version")),
                *field_ids(L.a(2)),
                builder.let(
                    "i",
                    L.new(
                        "index",
                        entry("table", L.a(0)),
                        entry("id", L.a(1)),
                        entry("renamed_from", L.none("str")),
                        entry("fields", builder.use("ids")),
                        entry("unique", L.true() if unique else L.false()),
                    ),
                ),
                sorted_put(L, L.g(L.a(0), "indices"), builder.use("i"), lambda i: L.g(i, "id")),
                L.ret(builder.use("i")),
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
            *put_constraint(
                L.s("PRIMARY"), L.var("ctype", "primary_key", L.mk("pk", entry("fields", builder.use("ids"))))
            ),
        ],
    )
    L.func(
        "table_foreign_key",
        ("tup", "table", "str", ("list", ("tup", "field", "field"))),
        "constraint",
        lambda: [
            builder.let("remote", L.g(L.g(L.at(L.get(L.a(2), L.int_(0)), 1), "table"), "id")),
            check_open(L, L.g(L.a(0), "version")),
            builder.let("pairs", L.new_list(("tup", "str", "str"))),
            L.each(
                L.a(2),
                "pr",
                L.push(
                    builder.use("pairs"),
                    builder.tuple(L.g(L.at(builder.use("pr"), 0), "id"), L.g(L.at(builder.use("pr"), 1), "id")),
                ),
            ),
            *put_constraint(
                L.a(1),
                L.var(
                    "ctype",
                    "foreign_key",
                    L.mk(
                        "fk",
                        entry("fields", builder.use("pairs")),
                        entry("on_delete", L.none("fk_action")),
                        entry("on_update", L.none("fk_action")),
                        entry("remote_table", builder.use("remote")),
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
        lambda: [sorted_put(L, L.inner("constraints"), builder.use("arg"), lambda c: L.g(c, "id"))],
    )
    L.method(
        "node_table",
        "put_index",
        "index",
        None,
        lambda: [sorted_put(L, L.inner("indices"), builder.use("arg"), lambda i: L.g(i, "id"))],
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
            *copy_list(L, "constraint", L.g(builder.use("arg"), "constraints"), "cs"),
            *copy_list(L, "index", L.g(builder.use("arg"), "indices"), "is"),
            L.ret(
                L.new(
                    "node_table",
                    entry("def", builder.use("arg")),
                    entry("table_id", L.g(builder.use("arg"), "id")),
                    entry("constraints", builder.use("cs")),
                    entry("indices", builder.use("is")),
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
                    builder.use("arg"),
                    "n",
                    [
                        (
                            "table",
                            L.val(
                                *copy_list(L, "constraint", L.g(builder.use("n"), "constraints"), "cs"),
                                *copy_list(L, "index", L.g(builder.use("n"), "indices"), "is"),
                                L.var(
                                    "node",
                                    "table",
                                    L.new(
                                        "node_table",
                                        entry("def", L.g(builder.use("n"), "def")),
                                        entry("table_id", L.g(builder.use("n"), "table_id")),
                                        entry("constraints", builder.use("cs")),
                                        entry("indices", builder.use("is")),
                                    ),
                                ),
                            ),
                        ),
                        ("field", L.var("node", "field", builder.use("n"))),
                        ("index", L.var("node", "index", builder.use("n"))),
                        ("constraint", L.var("node", "constraint", builder.use("n"))),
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
            L.each(L.a(0), "x", L.if_(L.not_(contains(L, L.a(1), lambda y: y, builder.use("x"))), L.ret(L.false()))),
            L.each(L.a(1), "x", L.if_(L.not_(contains(L, L.a(0), lambda y: y, builder.use("x"))), L.ret(L.false()))),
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

    def graph_entry(key, deps, tag, body):
        return sorted_put(
            L,
            builder.use("out"),
            L.mk("gentry", entry("key", key), entry("deps", deps), entry("body", L.var("node", tag, body))),
            lambda x: builder.field(x, "key"),
        )

    def fk_case():
        ct = builder.use("ct")
        return L.val(
            builder.let("rt_key", builder.field(ct, "remote_table")),
            L.push(builder.use("deps"), gid(L, GID_TABLE, builder.use("rt_key"))),
            L.each(
                builder.field(ct, "fields"),
                "pr",
                L.push(builder.use("deps"), gid(L, GID_FIELD, builder.use("tid"), L.at(builder.use("pr"), 0))),
                L.push(builder.use("deps"), gid(L, GID_FIELD, builder.use("rt_key"), L.at(builder.use("pr"), 1))),
            ),
            builder.let(
                "remote",
                L.unwrap(
                    find(L, L.g(builder.use("arg"), "tables"), lambda t: L.g(t, "id"), builder.use("rt_key"), "table"),
                    "remote table missing",
                ),
            ),
            builder.let("remote_fields", L.new_list("str")),
            L.each(builder.field(ct, "fields"), "pr", L.push(builder.use("remote_fields"), L.at(builder.use("pr"), 1))),
            L.each(
                L.g(builder.use("remote"), "constraints"),
                "rc",
                builder.match_of(
                    L.g(builder.use("rc"), "type"),
                    "rpk",
                    builder.sequence(),
                    (
                        "primary_key",
                        L.if_(
                            L.call(
                                "strs_set_eq",
                                builder.tuple(
                                    builder.field(builder.use("rpk"), "fields"), builder.use("remote_fields")
                                ),
                            ),
                            L.push(
                                builder.use("remote_keys"),
                                gid(L, GID_CONSTRAINT, builder.use("rt_key"), L.g(builder.use("rc"), "id")),
                            ),
                        ),
                    ),
                ),
            ),
            L.each(
                L.g(builder.use("remote"), "indices"),
                "ri",
                L.if_(
                    L.and_(
                        L.g(builder.use("ri"), "unique"),
                        L.call(
                            "strs_set_eq", builder.tuple(L.g(builder.use("ri"), "fields"), builder.use("remote_fields"))
                        ),
                    ),
                    L.push(
                        builder.use("remote_keys"),
                        gid(L, GID_INDEX, builder.use("rt_key"), L.g(builder.use("ri"), "id")),
                    ),
                ),
            ),
            L.each(builder.use("remote_keys"), "rk", L.push(builder.use("deps"), builder.use("rk"))),
            L.each(
                builder.field(ct, "fields"),
                "pr",
                L.push(
                    builder.use("column_types"),
                    L.call("column_type", builder.tuple(builder.use("t"), L.at(builder.use("pr"), 0))),
                ),
                L.push(
                    builder.use("column_types"),
                    L.call("column_type", builder.tuple(builder.use("remote"), L.at(builder.use("pr"), 1))),
                ),
            ),
            builder.let("old_pairs", L.new_list(("tup", "str", "str"))),
            L.each(
                builder.field(ct, "fields"),
                "pr",
                L.push(
                    builder.use("old_pairs"),
                    builder.tuple(
                        old_field_id(builder.use("t"), L.at(builder.use("pr"), 0)),
                        old_field_id(builder.use("remote"), L.at(builder.use("pr"), 1)),
                    ),
                ),
            ),
            L.var(
                "ctype",
                "foreign_key",
                L.mk(
                    "fk",
                    entry("fields", builder.use("old_pairs")),
                    entry("on_delete", builder.field(ct, "on_delete")),
                    entry("on_update", builder.field(ct, "on_update")),
                    entry(
                        "remote_table",
                        L.opt_or(L.g(builder.use("remote"), "renamed_from"), "rrf", builder.use("rt_key")),
                    ),
                ),
            ),
        )

    L.func(
        "to_migrate_nodes",
        "version",
        ("list", "gentry"),
        lambda: [
            builder.let("out", L.new_list("gentry")),
            L.each(
                L.g(builder.use("arg"), "tables"),
                "t",
                builder.let("tid", L.g(builder.use("t"), "id")),
                builder.let("tkey", gid(L, GID_TABLE, builder.use("tid"))),
                builder.let("trf", L.g(builder.use("t"), "renamed_from")),
                graph_entry(
                    builder.use("tkey"), L.new_list("str"), "table", L.call("node_table_new", builder.use("t"))
                ),
                L.each(
                    L.g(builder.use("t"), "fields"),
                    "f",
                    graph_entry(
                        gid(L, GID_FIELD, builder.use("tid"), L.g(builder.use("f"), "id")),
                        L.new_list("str", builder.use("tkey")),
                        "field",
                        L.mk(
                            "node_field",
                            entry("def", builder.use("f")),
                            entry("table_id", builder.use("tid")),
                            entry("table_renamed_from", builder.use("trf")),
                        ),
                    ),
                ),
                L.each(
                    L.g(builder.use("t"), "indices"),
                    "ix",
                    builder.let("deps", L.new_list("str", builder.use("tkey"))),
                    builder.let("old_ids", L.new_list("str")),
                    L.each(
                        L.g(builder.use("ix"), "fields"),
                        "fk",
                        L.push(builder.use("deps"), gid(L, GID_FIELD, builder.use("tid"), builder.use("fk"))),
                        L.push(builder.use("old_ids"), old_field_id(builder.use("t"), builder.use("fk"))),
                    ),
                    graph_entry(
                        gid(L, GID_INDEX, builder.use("tid"), L.g(builder.use("ix"), "id")),
                        builder.use("deps"),
                        "index",
                        L.mk(
                            "node_index",
                            entry("def", builder.use("ix")),
                            entry("table_id", builder.use("tid")),
                            entry("table_renamed_from", builder.use("trf")),
                            entry("fields_old_ids", builder.use("old_ids")),
                        ),
                    ),
                ),
                L.each(
                    L.g(builder.use("t"), "constraints"),
                    "c",
                    builder.let("deps", L.new_list("str", builder.use("tkey"))),
                    builder.let("remote_keys", L.new_list("str")),
                    builder.let("column_types", L.new_list("str")),
                    builder.let(
                        "old_type",
                        L.match(
                            L.g(builder.use("c"), "type"),
                            "ct",
                            [
                                (
                                    "primary_key",
                                    L.val(
                                        builder.let("old_ids", L.new_list("str")),
                                        L.each(
                                            builder.field(builder.use("ct"), "fields"),
                                            "fk",
                                            L.push(
                                                builder.use("deps"),
                                                gid(L, GID_FIELD, builder.use("tid"), builder.use("fk")),
                                            ),
                                            L.push(
                                                builder.use("old_ids"),
                                                old_field_id(builder.use("t"), builder.use("fk")),
                                            ),
                                        ),
                                        L.var(
                                            "ctype", "primary_key", L.mk("pk", entry("fields", builder.use("old_ids")))
                                        ),
                                    ),
                                ),
                                ("foreign_key", fk_case()),
                            ],
                        ),
                    ),
                    graph_entry(
                        gid(L, GID_CONSTRAINT, builder.use("tid"), L.g(builder.use("c"), "id")),
                        builder.use("deps"),
                        "constraint",
                        L.mk(
                            "node_constraint",
                            entry("def", builder.use("c")),
                            entry("table_id", builder.use("tid")),
                            entry("table_renamed_from", builder.use("trf")),
                            entry("type_old_ids", builder.use("old_type")),
                            entry("remote_keys", builder.use("remote_keys")),
                            entry("column_types", builder.use("column_types")),
                        ),
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )
