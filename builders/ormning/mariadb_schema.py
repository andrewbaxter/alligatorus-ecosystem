"""good-ormning-mariadb.atz, schema part: the SQL types and their relations (the crate's `mariadb::types`, plus the
type relations of `mariadb::query::expr` that only look at types: `numeric_class`, `int_width`, `numeric_assignable`,
`check_assignable`), the version builder (tables, fields, indices, constraints, custom types) and the migration
graph nodes (`mariadb::schema`, `mariadb::graph`, the `Version` handles of `mariadb/mod.rs`)."""

from ..eco_mb import entry
from . import graphmigrate
from . import schema_common
from .common import contains, find, sorted_put
from .schema_common import (
    GRAPH_ID_CONSTRAINT,
    GRAPH_ID_FIELD,
    GRAPH_ID_INDEX,
    GRAPH_ID_TABLE,
    check_open,
    copy_list,
    graph_id,
    version_of,
)

# SimpleSimpleType in the crate's order; the chrono/jiff variants are the time types without the Rust library
# (`date`, `datetime`, `time`: the crate's `DateChrono`, `DatetimeChrono`, `TimeChrono`).
PRIMITIVES = [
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
    return "".join(word[:1].upper() + word[1:] for word in tag.split("_"))


# The crate's Debug names (with the time library suffix dropped), for messages.
PRIMITIVE_DEBUG = {tag: camel(tag) for tag in PRIMITIVES}
TEMPORAL = {
    "any_date": "date",
    "date": "date",
    "any_datetime": "datetime",
    "datetime": "datetime",
    "any_time": "time",
    "time": "time",
}
TEMPORAL_KINDS = ["date", "datetime", "time"]
INTEGERS = ["any_int", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"]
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
VARIANT_DEBUG = {variant: camel(variant) for variant in VARIANTS}
VARIANT_DEBUG["mediumint"] = "Mediumint"
FOREIGN_KEY_ACTIONS = [
    ("cascade", "cascade", "Cascade"),
    ("no_action", "no action", "NoAction"),
    ("restrict", "restrict", "Restrict"),
    ("set_null", "set null", "SetNull"),
]
# The constructible types (`type_<x>`): name -> prim.
TYPE_FUNCTIONS = {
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
FIELD_FUNCTIONS = {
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


def python_unify(left, right):
    """The crate's `unify_types`."""
    if left == right:
        return left
    if {left, right} == {"bool", "any_int"}:
        return "bool"
    if left == "any_null":
        return right
    if right == "any_null":
        return left
    if left == "decimal" and (right in INTEGERS or right == "any_decimal"):
        return left
    if right == "decimal" and (left in INTEGERS or left == "any_decimal"):
        return right
    if left == "f32" and right != "f32" and (right in FLOATS or right in DECIMALS or right in INTEGERS):
        return "f64"
    if right == "f32" and left != "f32" and (left in FLOATS or left in DECIMALS or left in INTEGERS):
        return "f64"
    if left == "any_decimal" and (right in FLOATS or right in DECIMALS):
        return right
    if right == "any_decimal" and (left in FLOATS or left in DECIMALS):
        return left
    if left == "any_decimal" and right in INTEGERS:
        return left
    if right == "any_decimal" and left in INTEGERS:
        return right
    temporal_left, temporal_right = TEMPORAL.get(left), TEMPORAL.get(right)
    if temporal_left == "date" and temporal_right == "datetime":
        return right
    if temporal_left == "datetime" and temporal_right == "date":
        return left
    if (
        temporal_left is not None
        and temporal_right is not None
        and temporal_left == temporal_right
        and left not in ("any_date", "any_datetime", "any_time")
    ):
        return left
    for any_, kind in [("any_date", "date"), ("any_datetime", "datetime"), ("any_time", "time")]:
        if left == any_ and temporal_right == kind:
            return right
        if right == any_ and temporal_left == kind:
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
    if left == "any_int" and right in INTEGERS:
        return widen.get(right, right)
    if right == "any_int" and left in INTEGERS:
        return widen.get(left, left)
    return None


def python_numeric_class(tag):
    if tag in ("any_int", "bool", "i8", "i16", "i32", "i64"):
        return "signed"
    if tag in ("u8", "u16", "u32", "u64"):
        return "unsigned"
    if tag in DECIMALS:
        return "decimal"
    if tag in FLOATS:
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


def python_numeric_assignable(left, right, computed):
    if right == "any_int":
        return True
    if right == "any_decimal":
        return python_numeric_class(left) not in ("signed", "unsigned")
    if right == "any_float":
        return python_numeric_class(left) == "float"
    if right in INT_WIDTH:
        right_signed, right_bits = INT_WIDTH[right]
        if left in INT_WIDTH:
            left_signed, left_bits = INT_WIDTH[left]
            lossless = (left_signed == right_signed and left_bits >= right_bits) or (
                left_signed and not right_signed and left_bits > right_bits
            )
            return lossless or computed
        if left == "decimal":
            return True
        if left == "f32":
            return right_bits <= 16 or computed
        if left == "f64":
            return right_bits <= 32 or computed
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


def table_two(library, left, right, value_of, emit):
    """A nested match over two primitives `left`, `right` giving `emit(value_of(left_tag, right_tag))`: per `left`,
    the most common value is the fallback and the others are listed."""
    cases = []
    for left_tag in PRIMITIVES:
        values = [(right_tag, value_of(left_tag, right_tag)) for right_tag in PRIMITIVES]
        counts = {}
        for _, value in values:
            counts[repr(value)] = counts.get(repr(value), 0) + 1
        common = max(counts, key=lambda key: counts[key])
        common_value = next(value for _, value in values if repr(value) == common)
        inner = [(right_tag, emit(value)) for right_tag, value in values if repr(value) != common]
        cases.append((left_tag, library.match(right, "_", inner, emit(common_value)) if inner else emit(common_value)))
    return library.match(left, "_", cases)


def declare(library):
    builder = library.builder
    library.enum("type_prim", PRIMITIVES)
    library.enum("temporal", TEMPORAL_KINDS)
    library.enum("numeric_class", NUMERIC_CLASSES)
    library.enum("type_variant", VARIANTS)
    library.enum("foreign_key_action", [tag for tag, _, _ in FOREIGN_KEY_ACTIONS])
    library.record("type_simple", [("custom", ("opt", "str")), ("type", "type_prim")])
    library.record("type", [("opt", "bool"), ("type", "type_simple")])
    library.record("int_width", [("signed", "bool"), ("bits", "int")])
    library.record(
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

    library.func(
        "primitive_equal",
        ("tup", "type_prim", "type_prim"),
        "bool",
        lambda: [
            library.ret(
                library.match(library.a(0), "_", [(tag, library.is_tag(library.a(1), [tag])) for tag in PRIMITIVES])
            )
        ],
    )
    library.func(
        "primitive_debug",
        "type_prim",
        "str",
        lambda: [
            library.ret(
                library.match(builder.use("arg"), "_", [(tag, library.s(PRIMITIVE_DEBUG[tag])) for tag in PRIMITIVES])
            )
        ],
    )
    library.func(
        "temporal",
        "type_prim",
        ("opt", "temporal"),
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "_",
                    [(tag, library.some("temporal", library.variant("temporal", TEMPORAL[tag]))) for tag in TEMPORAL],
                    library.none("temporal"),
                )
            )
        ],
    )
    library.func(
        "variant_debug",
        "type_variant",
        "str",
        lambda: [
            library.ret(
                library.match(builder.use("arg"), "_", [(tag, library.s(VARIANT_DEBUG[tag])) for tag in VARIANTS])
            )
        ],
    )
    library.func(
        "option_variant_debug",
        ("opt", "type_variant"),
        "str",
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "variant",
                    [
                        ("some", library.cat("Some(", library.call("variant_debug", builder.use("variant")), ")")),
                        ("none", library.s("None")),
                    ],
                )
            )
        ],
    )
    library.func(
        "foreign_key_action_sql",
        "foreign_key_action",
        "str",
        lambda: [
            library.ret(
                library.match(builder.use("arg"), "_", [(tag, library.s(sql)) for tag, sql, _ in FOREIGN_KEY_ACTIONS])
            )
        ],
    )
    library.func(
        "foreign_key_action_equal",
        ("tup", ("opt", "foreign_key_action"), ("opt", "foreign_key_action")),
        "bool",
        lambda: [
            library.ret(
                library.match(
                    library.a(0),
                    "left_action",
                    [
                        (
                            "some",
                            library.match(
                                library.a(1),
                                "right_action",
                                [
                                    (
                                        "some",
                                        library.match(
                                            builder.use("left_action"),
                                            "_",
                                            [
                                                (tag, library.is_tag(builder.use("right_action"), [tag]))
                                                for tag, _, _ in FOREIGN_KEY_ACTIONS
                                            ],
                                        ),
                                    ),
                                    ("none", library.false()),
                                ],
                            ),
                        ),
                        ("none", library.is_tag(library.a(1), ["none"])),
                    ],
                )
            )
        ],
    )
    library.func(
        "unify_types",
        ("tup", "type_prim", "type_prim"),
        ("opt", "type_prim"),
        lambda: [
            library.ret(
                table_two(
                    library,
                    library.a(0),
                    library.a(1),
                    python_unify,
                    lambda primitive: (
                        library.none("type_prim")
                        if primitive is None
                        else library.some("type_prim", library.variant("type_prim", primitive))
                    ),
                )
            )
        ],
    )
    library.func(
        "numeric_class",
        "type_prim",
        ("opt", "numeric_class"),
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "_",
                    [
                        (
                            tag,
                            library.some("numeric_class", library.variant("numeric_class", python_numeric_class(tag))),
                        )
                        for tag in PRIMITIVES
                        if python_numeric_class(tag) is not None
                    ],
                    library.none("numeric_class"),
                )
            )
        ],
    )
    library.func(
        "int_width",
        "type_prim",
        ("opt", "int_width"),
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "_",
                    [
                        (
                            tag,
                            library.some(
                                "int_width",
                                library.mk(
                                    "int_width",
                                    entry("signed", library.true() if signed else library.false()),
                                    entry("bits", library.int_(bits)),
                                ),
                            ),
                        )
                        for tag, (signed, bits) in INT_WIDTH.items()
                    ],
                    library.none("int_width"),
                )
            )
        ],
    )

    def numeric_assignable_value(assignable):
        if assignable == (True, True):
            return library.true()
        if assignable == (False, False):
            return library.false()
        return library.a(2)

    library.func(
        "numeric_assignable",
        ("tup", "type_prim", "type_prim", "bool"),
        "bool",
        lambda: [
            library.ret(
                table_two(
                    library,
                    library.a(0),
                    library.a(1),
                    lambda left, right: (
                        python_numeric_assignable(left, right, True),
                        python_numeric_assignable(left, right, False),
                    ),
                    numeric_assignable_value,
                )
            )
        ],
    )

    library.func(
        "option_string_equal",
        ("tup", ("opt", "str"), ("opt", "str")),
        "bool",
        lambda: [library.ret(schema_common.option_string_equal(library, library.a(0), library.a(1)))],
    )

    def opt_custom_debug(custom):
        return library.match(
            custom,
            "custom",
            [
                ("some", library.cat("Some(", library.call("string_debug", builder.use("custom")), ")")),
                ("none", library.s("None")),
            ],
        )

    def boolean_text(value):
        return library.cond(value, library.s("true"), library.s("false"))

    library.func(
        "type_debug",
        "type",
        "str",
        lambda: [
            library.ret(
                library.cat(
                    "Type { opt: ",
                    boolean_text(library.arg("opt")),
                    ", type_: SimpleType { custom: ",
                    opt_custom_debug(library.arg("type", "custom")),
                    ", type_: ",
                    library.call("primitive_debug", library.arg("type", "type")),
                    " } }",
                )
            )
        ],
    )

    # check_assignable over the facts of the source expression: `computed` (`is_computed`), `literal` (the value of
    # an integer literal), `sql_literal` (`is_sql_literal`); the caller has asserted the expression is a scalar.
    def literal_fits(left, value):
        cases = []
        for tag, (signed, bits) in INT_WIDTH.items():
            if bits == 1:
                signed, bits = True, 8
            if signed:
                if bits == 64:
                    fits = library.true()
                else:
                    fits = library.and_(
                        library.not_(library.lt(value, library.long(-(1 << (bits - 1))))),
                        library.lt(value, library.long(1 << (bits - 1))),
                    )
            else:
                if bits == 64:
                    fits = library.not_(library.lt(value, library.long(0)))
                else:
                    fits = library.and_(
                        library.not_(library.lt(value, library.long(0))), library.lt(value, library.long(1 << bits))
                    )
            cases.append((tag, fits))
        return library.match(
            left,
            "_",
            cases,
            library.call("numeric_assignable", builder.tuple(left, builder.use("right_primitive"), library.a(4))),
        )

    library.func(
        "check_assignable",
        ("tup", "errs", ("list", "str"), "type", "type", "bool", ("opt", "long"), "bool"),
        None,
        lambda: [
            builder.let("left_primitive", builder.field(library.a(2), "type", "type")),
            builder.let("right_primitive", builder.field(library.a(3), "type", "type")),
            builder.let(
                "assignable",
                library.cond(
                    library.and_(
                        library.is_some(library.call("numeric_class", builder.use("left_primitive"))),
                        library.is_some(library.call("numeric_class", builder.use("right_primitive"))),
                    ),
                    library.match(
                        library.a(5),
                        "literal",
                        [
                            ("some", literal_fits(builder.use("left_primitive"), builder.use("literal"))),
                            (
                                "none",
                                library.call(
                                    "numeric_assignable",
                                    builder.tuple(
                                        builder.use("left_primitive"), builder.use("right_primitive"), library.a(4)
                                    ),
                                ),
                            ),
                        ],
                    ),
                    library.and_(
                        library.is_some(
                            library.call(
                                "unify_types",
                                builder.tuple(builder.use("left_primitive"), builder.use("right_primitive")),
                            )
                        ),
                        library.not_(
                            library.and_(
                                library.is_tag(
                                    builder.use("left_primitive"),
                                    [tag for tag in PRIMITIVES if TEMPORAL.get(tag) == "date"],
                                ),
                                library.is_tag(
                                    builder.use("right_primitive"),
                                    [tag for tag in PRIMITIVES if TEMPORAL.get(tag) == "datetime"],
                                ),
                            )
                        ),
                    ),
                ),
            ),
            library.if_(
                library.not_(builder.use("assignable")),
                library.ifel(
                    library.a(4),
                    [
                        library.m(
                            library.a(0),
                            "err",
                            builder.tuple(
                                library.a(1),
                                library.cat(
                                    "Expression has type ",
                                    library.call("primitive_debug", builder.use("right_primitive")),
                                    " which is not assignable to ",
                                    library.call("primitive_debug", builder.use("left_primitive")),
                                    "; use `cast` to convert it",
                                ),
                            ),
                        )
                    ],
                    [
                        library.m(
                            library.a(0),
                            "err",
                            builder.tuple(
                                library.a(1),
                                library.cat(
                                    "Expression has type ",
                                    library.call("primitive_debug", builder.use("right_primitive")),
                                    " which is not assignable to ",
                                    library.call("primitive_debug", builder.use("left_primitive")),
                                    " without losing values",
                                ),
                            ),
                        )
                    ],
                ),
            ),
            library.if_(
                library.and_(
                    library.not_(
                        library.call(
                            "option_string_equal",
                            builder.tuple(
                                builder.field(library.a(2), "type", "custom"),
                                builder.field(library.a(3), "type", "custom"),
                            ),
                        )
                    ),
                    library.not_(library.is_tag(builder.use("right_primitive"), ["any_null"])),
                    library.not_(
                        library.and_(
                            library.is_tag(builder.field(library.a(3), "type", "custom"), ["none"]), library.a(6)
                        )
                    ),
                ),
                library.m(
                    library.a(0),
                    "err",
                    builder.tuple(
                        library.a(1),
                        library.cat(
                            "Expression has custom type ",
                            opt_custom_debug(builder.field(library.a(3), "type", "custom")),
                            " which is not assignable to custom type ",
                            opt_custom_debug(builder.field(library.a(2), "type", "custom")),
                        ),
                    ),
                ),
            ),
            library.if_(
                library.and_(library.not_(builder.field(library.a(2), "opt")), builder.field(library.a(3), "opt")),
                library.m(
                    library.a(0),
                    "err",
                    builder.tuple(library.a(1), library.s("Expression is optional but destination is not")),
                ),
            ),
        ],
    )

    def make_type(tag, custom=None, optional=False):
        return library.mk(
            "type",
            entry("opt", library.true() if optional else library.false()),
            entry(
                "type",
                library.mk(
                    "type_simple",
                    entry("custom", custom if custom is not None else library.none("str")),
                    entry("type", library.variant("type_prim", tag)),
                ),
            ),
        )

    library.make_type = make_type
    for name, tag in TYPE_FUNCTIONS.items():
        library.func("type_" + name, "()", "type", lambda tag=tag: [library.ret(make_type(tag))])
    library.func(
        "type_simple_of",
        "type_prim",
        "type_simple",
        lambda: [
            library.ret(
                library.mk("type_simple", entry("custom", library.none("str")), entry("type", builder.use("arg")))
            )
        ],
    )
    library.func(
        "type_opt",
        "type",
        "type",
        lambda: [library.ret(library.mk("type", entry("opt", library.true()), entry("type", library.arg("type"))))],
    )

    FT_FIELDS = ["auto_increment", "default", "max_len", "precision", "scale", "type", "variant"]

    def field_type(source=None, **values):
        """A field type: the fields of `source` (or the defaults) with `values` replaced."""
        defaults = {
            "auto_increment": library.false(),
            "default": library.none("expr"),
            "max_len": library.none("uint"),
            "precision": library.none("ubyte"),
            "scale": library.none("ubyte"),
            "variant": library.none("type_variant"),
        }
        out = []
        for key in FT_FIELDS:
            if key in values:
                out.append(entry(key, values[key]))
            elif source is not None:
                out.append(entry(key, builder.field(source, key)))
            else:
                out.append(entry(key, defaults[key]))
        return library.mk("field_type", *out)

    library.field_type = field_type
    for name, (tag, variant) in FIELD_FUNCTIONS.items():
        library.func(
            "field_" + name,
            "()",
            "field_type",
            lambda tag=tag, variant=variant: [
                library.ret(
                    field_type(
                        type=make_type(tag),
                        **(
                            {"variant": library.some("type_variant", library.variant("type_variant", variant))}
                            if variant is not None
                            else {}
                        ),
                    )
                )
            ],
        )
    library.func(
        "field_opt",
        "field_type",
        "field_type",
        lambda: [
            library.ret(
                field_type(
                    builder.use("arg"),
                    type=library.mk("type", entry("opt", library.true()), entry("type", library.arg("type", "type"))),
                )
            )
        ],
    )
    library.func(
        "field_auto_increment",
        "field_type",
        "field_type",
        lambda: [library.ret(field_type(builder.use("arg"), auto_increment=library.true()))],
    )
    library.func(
        "field_default",
        ("tup", "field_type", "expr"),
        "field_type",
        lambda: [library.ret(field_type(library.a(0), default=library.some("expr", library.a(1))))],
    )
    library.func(
        "field_max_len",
        ("tup", "field_type", "uint"),
        "field_type",
        lambda: [library.ret(field_type(library.a(0), max_len=library.some("uint", library.a(1))))],
    )
    library.func(
        "field_precision",
        ("tup", "field_type", "ubyte"),
        "field_type",
        lambda: [library.ret(field_type(library.a(0), precision=library.some("ubyte", library.a(1))))],
    )
    library.func(
        "field_scale",
        ("tup", "field_type", "ubyte"),
        "field_type",
        lambda: [library.ret(field_type(library.a(0), scale=library.some("ubyte", library.a(1))))],
    )

    def sized(name):
        return library.match(
            library.arg("max_len"),
            "max_length",
            [
                ("some", library.cat(name + "(", library.to_s(builder.use("max_length")), ")")),
                ("none", library.s(name)),
            ],
        )

    def precision_sql(name):
        return library.match(
            library.arg("precision"),
            "precision",
            [("some", library.cat(name + "(", library.to_s(builder.use("precision")), ")")), ("none", library.s(name))],
        )

    def plain_sql(tag):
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
        if tag in static:
            return library.s(static[tag])
        if tag in DECIMALS:
            return library.match(
                library.arg("precision"),
                "precision",
                [
                    (
                        "some",
                        library.match(
                            library.arg("scale"),
                            "scale",
                            [
                                (
                                    "some",
                                    library.cat(
                                        "decimal(",
                                        library.to_s(builder.use("precision")),
                                        ", ",
                                        library.to_s(builder.use("scale")),
                                        ")",
                                    ),
                                ),
                                ("none", library.cat("decimal(", library.to_s(builder.use("precision")), ")")),
                            ],
                        ),
                    ),
                    ("none", library.s("decimal")),
                ],
            )
        if tag == "string":
            return library.match(
                library.arg("max_len"),
                "max_length",
                [
                    ("some", library.cat("varchar(", library.to_s(builder.use("max_length")), ")")),
                    ("none", library.s("longtext")),
                ],
            )
        if tag == "bytes":
            return library.match(
                library.arg("max_len"),
                "max_length",
                [
                    ("some", library.cat("varbinary(", library.to_s(builder.use("max_length")), ")")),
                    ("none", library.s("longblob")),
                ],
            )
        kind = TEMPORAL[tag]
        if kind == "date":
            return library.s("date")
        if kind == "time":
            return precision_sql("time")
        return precision_sql("datetime")

    def variant_sql(variant):
        static = {
            "tiny_text": "tinytext",
            "text": "text",
            "medium_text": "mediumtext",
            "tiny_blob": "tinyblob",
            "blob": "blob",
            "medium_blob": "mediumblob",
            "year": "year",
        }
        if variant in static:
            return library.s(static[variant])
        if variant == "mediumint":
            return library.cond(
                library.is_tag(library.arg("type", "type", "type"), ["u32"]),
                library.s("mediumint unsigned"),
                library.s("mediumint"),
            )
        if variant in ("char", "binary"):
            return sized(variant)
        return precision_sql("timestamp")

    library.func(
        "to_sql_type",
        "field_type",
        "str",
        lambda: [
            builder.let(
                "base",
                library.match(
                    library.arg("variant"),
                    "variant",
                    [
                        (
                            "some",
                            library.match(
                                builder.use("variant"), "_", [(variant, variant_sql(variant)) for variant in VARIANTS]
                            ),
                        ),
                        (
                            "none",
                            library.match(
                                library.arg("type", "type", "type"), "_", [(tag, plain_sql(tag)) for tag in PRIMITIVES]
                            ),
                        ),
                    ],
                ),
            ),
            library.ret(
                library.cond(
                    library.arg("auto_increment"),
                    library.cat(builder.use("base"), " auto_increment"),
                    builder.use("base"),
                )
            ),
        ],
    )

    # `{:e}` of the float whose host text is `text` (Rust's LowerExp: shortest digits, `d.ddde<exp>`)
    library.func(
        "float_exp",
        "str",
        "str",
        lambda: [
            builder.let("float_digits", library.call("float_digits", builder.use("arg"))),
            builder.let(
                "sign",
                library.cond(builder.field(builder.use("float_digits"), "negative"), library.s("-"), library.s("")),
            ),
            library.if_(
                library.not_(library.eq(builder.field(builder.use("float_digits"), "special"), library.s(""))),
                library.ret(library.cat(builder.use("sign"), builder.field(builder.use("float_digits"), "special"))),
            ),
            builder.let("digits", builder.field(builder.use("float_digits"), "digits")),
            library.if_(
                library.eq(library.len_(builder.use("digits")), library.int_(0)),
                library.ret(library.cat(builder.use("sign"), "0e0")),
            ),
            builder.let("out", builder.list_new(builder.module_builder.types_byte())),
            library.push(builder.use("out"), library.get(builder.use("digits"), library.int_(0))),
            library.if_(
                library.lt(library.int_(1), library.len_(builder.use("digits"))),
                library.each(
                    builder.call(builder.module_builder.eval_str_utf8(), library.s(".")),
                    "point_byte",
                    library.push(builder.use("out"), builder.use("point_byte")),
                ),
                library.range_(
                    library.sub(library.len_(builder.use("digits")), library.int_(1)),
                    "digit_index",
                    library.push(
                        builder.use("out"),
                        library.get(builder.use("digits"), library.add(builder.use("digit_index"), library.int_(1))),
                    ),
                ),
            ),
            library.ret(
                library.cat(
                    builder.use("sign"),
                    library.call("utf8", builder.use("out")),
                    "e",
                    library.to_s(library.sub(builder.field(builder.use("float_digits"), "point"), library.int_(1))),
                )
            ),
        ],
    )

    # ---- schema

    library.record("primary_key", [("fields", ("list", "str"))])
    library.record(
        "foreign_key",
        [
            ("fields", ("list", ("tup", "str", "str"))),
            ("on_delete", ("opt", "foreign_key_action")),
            ("on_update", ("opt", "foreign_key_action")),
            ("remote_table", "str"),
        ],
    )
    library.union("constraint_type", [("foreign_key", "foreign_key"), ("primary_key", "primary_key")])
    library.obj(
        "version",
        [("tables", ("list", "table")), ("custom_types", ("list", "custom_type")), ("built", "bool")],
        getters=["tables", "custom_types", "built"],
    )
    library.obj(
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
    library.obj("field", [("table", "table"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "field_type")])
    library.obj(
        "index",
        [
            ("table", "table"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("fields", ("list", "str")),
            ("unique", "bool"),
        ],
    )
    library.obj(
        "constraint", [("table", "table"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "constraint_type")]
    )
    library.obj(
        "custom_type",
        [
            ("version", "version"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("rust_type", "str"),
            ("base", "type"),
        ],
    )

    library.func(
        "version_new",
        "()",
        "version",
        lambda: [
            library.ret(
                library.new(
                    "version",
                    entry("tables", library.new_list("table")),
                    entry("custom_types", library.new_list("custom_type")),
                    entry("built", library.false()),
                )
            )
        ],
    )
    library.func(
        "version_table",
        ("tup", "version", "str"),
        "table",
        lambda: [
            check_open(library, library.a(0)),
            library.if_(
                contains(
                    library, library.g(library.a(0), "tables"), lambda table: library.g(table, "id"), library.a(1)
                ),
                library.panic("Table ", library.a(1), " already exists"),
            ),
            builder.let(
                "table",
                library.new(
                    "table",
                    entry("version", library.a(0)),
                    entry("id", library.a(1)),
                    entry("renamed_from", library.none("str")),
                    entry("fields", library.new_list("field")),
                    entry("indices", library.new_list("index")),
                    entry("constraints", library.new_list("constraint")),
                ),
            ),
            sorted_put(
                library, library.g(library.a(0), "tables"), builder.use("table"), lambda table: library.g(table, "id")
            ),
            library.ret(builder.use("table")),
        ],
    )
    # `version.custom_type(id).rust_type(rust_type).base_type(base)`
    library.func(
        "version_custom_type",
        ("tup", "version", "str", "str", "type"),
        "custom_type",
        lambda: [
            check_open(library, library.a(0)),
            builder.let(
                "custom_type",
                library.new(
                    "custom_type",
                    entry("version", library.a(0)),
                    entry("id", library.a(1)),
                    entry("renamed_from", library.none("str")),
                    entry("rust_type", library.a(2)),
                    entry("base", library.a(3)),
                ),
            ),
            sorted_put(
                library,
                library.g(library.a(0), "custom_types"),
                builder.use("custom_type"),
                lambda custom_type: library.g(custom_type, "id"),
            ),
            library.ret(builder.use("custom_type")),
        ],
    )
    library.method(
        "version", "seal", "()", None, lambda: [builder.module_builder.set(library.inner("built"), library.true())]
    )
    # The crate's `build` marks the version built and doesn't refuse a second call.
    library.func("version_build", "version", None, lambda: [library.m(builder.use("arg"), "seal")])
    for object_name in ["table", "field", "index", "constraint", "custom_type"]:
        library.method(
            object_name,
            "set_renamed_from",
            "str",
            None,
            lambda: [
                builder.module_builder.set(library.inner("renamed_from"), library.some("str", builder.use("arg")))
            ],
        )
    library.method(
        "constraint",
        "set_type",
        "constraint_type",
        None,
        lambda: [builder.module_builder.set(library.inner("type"), builder.use("arg"))],
    )

    for object_name in ["table", "field", "index", "constraint", "custom_type"]:
        library.func(
            object_name + "_renamed_from",
            ("tup", object_name, "str"),
            None,
            lambda object_name=object_name: [
                check_open(library, version_of(library, object_name, library.a(0))),
                library.m(library.a(0), "set_renamed_from", library.a(1)),
            ],
        )
    for which in ["on_delete", "on_update"]:

        def set_action(which=which):
            def foreign_key_with(foreign_key):
                values = {
                    key: builder.field(foreign_key, key) for key in ["fields", "on_delete", "on_update", "remote_table"]
                }
                values[which] = library.some("foreign_key_action", library.a(1))
                return library.mk("foreign_key", *[entry(key, value) for key, value in values.items()])

            return [
                check_open(library, version_of(library, "constraint", library.a(0))),
                builder.match_of(
                    library.g(library.a(0), "type"),
                    "foreign_key",
                    builder.sequence(),
                    (
                        "foreign_key",
                        library.m(
                            library.a(0),
                            "set_type",
                            library.variant(
                                "constraint_type", "foreign_key", foreign_key_with(builder.use("foreign_key"))
                            ),
                        ),
                    ),
                ),
            ]

        library.func("constraint_" + which, ("tup", "constraint", "foreign_key_action"), None, set_action)
    library.func(
        "custom_type_field_type",
        "custom_type",
        "field_type",
        lambda: [
            builder.let("base", library.g(builder.use("arg"), "base")),
            library.ret(
                field_type(
                    type=library.mk(
                        "type",
                        entry("opt", builder.field(builder.use("base"), "opt")),
                        entry(
                            "type",
                            library.mk(
                                "type_simple",
                                entry("custom", library.some("str", library.g(builder.use("arg"), "rust_type"))),
                                entry("type", builder.field(builder.use("base"), "type", "type")),
                            ),
                        ),
                    )
                )
            ),
        ],
    )
    library.func(
        "table_field",
        ("tup", "table", "str", "field_type"),
        "field",
        lambda: [
            check_open(library, library.g(library.a(0), "version")),
            library.if_(
                contains(
                    library, library.g(library.a(0), "fields"), lambda field: library.g(field, "id"), library.a(1)
                ),
                library.panic("Field ", library.a(1), " already exists on table ", library.g(library.a(0), "id")),
            ),
            builder.let(
                "field",
                library.new(
                    "field",
                    entry("table", library.a(0)),
                    entry("id", library.a(1)),
                    entry("renamed_from", library.none("str")),
                    entry("type", library.a(2)),
                ),
            ),
            sorted_put(
                library, library.g(library.a(0), "fields"), builder.use("field"), lambda field: library.g(field, "id")
            ),
            library.ret(builder.use("field")),
        ],
    )

    def field_ids(fields):
        return [
            builder.let("ids", library.new_list("str")),
            library.each(fields, "field", library.push(builder.use("ids"), library.g(builder.use("field"), "id"))),
        ]

    for name, unique in [("index", False), ("unique_index", True)]:
        library.func(
            "table_" + name,
            ("tup", "table", "str", ("list", "field")),
            "index",
            lambda unique=unique: [
                check_open(library, library.g(library.a(0), "version")),
                *field_ids(library.a(2)),
                builder.let(
                    "index",
                    library.new(
                        "index",
                        entry("table", library.a(0)),
                        entry("id", library.a(1)),
                        entry("renamed_from", library.none("str")),
                        entry("fields", builder.use("ids")),
                        entry("unique", library.true() if unique else library.false()),
                    ),
                ),
                sorted_put(
                    library, library.g(library.a(0), "indices"), builder.use("index"), lambda i: library.g(i, "id")
                ),
                library.ret(builder.use("index")),
            ],
        )

    def put_constraint(id_, type_):
        return schema_common.put_constraint(library, lambda: id_, type_)

    # The primary key is always named `PRIMARY` (MariaDB's name for it).
    library.func(
        "table_primary_key",
        ("tup", "table", ("list", "field")),
        "constraint",
        lambda: [
            check_open(library, library.g(library.a(0), "version")),
            *field_ids(library.a(1)),
            *put_constraint(
                library.s("PRIMARY"),
                library.variant(
                    "constraint_type", "primary_key", library.mk("primary_key", entry("fields", builder.use("ids")))
                ),
            ),
        ],
    )
    library.func(
        "table_foreign_key",
        ("tup", "table", "str", ("list", ("tup", "field", "field"))),
        "constraint",
        lambda: [
            builder.let(
                "remote",
                library.g(
                    library.g(library.tuple_element(library.get(library.a(2), library.int_(0)), 1), "table"), "id"
                ),
            ),
            check_open(library, library.g(library.a(0), "version")),
            builder.let("pairs", library.new_list(("tup", "str", "str"))),
            library.each(
                library.a(2),
                "pair",
                library.push(
                    builder.use("pairs"),
                    builder.tuple(
                        library.g(library.tuple_element(builder.use("pair"), 0), "id"),
                        library.g(library.tuple_element(builder.use("pair"), 1), "id"),
                    ),
                ),
            ),
            *put_constraint(
                library.a(1),
                library.variant(
                    "constraint_type",
                    "foreign_key",
                    library.mk(
                        "foreign_key",
                        entry("fields", builder.use("pairs")),
                        entry("on_delete", library.none("foreign_key_action")),
                        entry("on_update", library.none("foreign_key_action")),
                        entry("remote_table", builder.use("remote")),
                    ),
                ),
            ),
        ],
    )

    # ---- migration nodes

    library.obj(
        "node_table",
        [
            ("def", "table"),
            ("table_id", "str"),
            ("constraints", ("list", "constraint")),
            ("indices", ("list", "index")),
        ],
    )
    library.record("node_field", [("def", "field"), ("table_id", "str"), ("table_renamed_from", ("opt", "str"))])
    library.record(
        "node_index",
        [
            ("def", "index"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("fields_old_ids", ("list", "str")),
        ],
    )
    library.record(
        "node_constraint",
        [
            ("def", "constraint"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("type_old_ids", "constraint_type"),
            ("remote_keys", ("list", "str")),
            ("column_types", ("list", "str")),
        ],
    )
    library.union(
        "node",
        [("constraint", "node_constraint"), ("field", "node_field"), ("index", "node_index"), ("table", "node_table")],
    )
    library.method(
        "node_table",
        "put_constraint",
        "constraint",
        None,
        lambda: [
            sorted_put(
                library,
                library.inner("constraints"),
                builder.use("arg"),
                lambda constraint: library.g(constraint, "id"),
            )
        ],
    )
    library.method(
        "node_table",
        "put_index",
        "index",
        None,
        lambda: [sorted_put(library, library.inner("indices"), builder.use("arg"), lambda i: library.g(i, "id"))],
    )
    library.obj(
        "migrate_context",
        [
            ("errs", "errs"),
            ("statements", ("list", "str")),
            ("table_sql_names", ("map", "str", "str")),
            ("version", "version"),
        ],
    )
    graphmigrate.declare(library, ordering=True)

    library.func(
        "node_table_new",
        "table",
        "node_table",
        lambda: [
            *copy_list(library, "constraint", library.g(builder.use("arg"), "constraints"), "constraints"),
            *copy_list(library, "index", library.g(builder.use("arg"), "indices"), "indices"),
            library.ret(
                library.new(
                    "node_table",
                    entry("def", builder.use("arg")),
                    entry("table_id", library.g(builder.use("arg"), "id")),
                    entry("constraints", builder.use("constraints")),
                    entry("indices", builder.use("indices")),
                )
            ),
        ],
    )
    library.func(
        "node_clone",
        "node",
        "node",
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "node",
                    [
                        (
                            "table",
                            library.block_value(
                                *copy_list(
                                    library, "constraint", library.g(builder.use("node"), "constraints"), "constraints"
                                ),
                                *copy_list(library, "index", library.g(builder.use("node"), "indices"), "indices"),
                                library.variant(
                                    "node",
                                    "table",
                                    library.new(
                                        "node_table",
                                        entry("def", library.g(builder.use("node"), "def")),
                                        entry("table_id", library.g(builder.use("node"), "table_id")),
                                        entry("constraints", builder.use("constraints")),
                                        entry("indices", builder.use("indices")),
                                    ),
                                ),
                            ),
                        ),
                        ("field", library.variant("node", "field", builder.use("node"))),
                        ("index", library.variant("node", "index", builder.use("node"))),
                        ("constraint", library.variant("node", "constraint", builder.use("node"))),
                    ],
                )
            )
        ],
    )

    def field_of(table, field_id):
        return library.unwrap(
            find(library, library.g(table, "fields"), lambda field: library.g(field, "id"), field_id, "field"),
            "field missing",
        )

    def old_field_id(table, field_id):
        """The pre-rename id of the field `field_id` of `table`."""
        return library.option_or(library.g(field_of(table, field_id), "renamed_from"), "renamed_from", field_id)

    library.func(
        "strings_set_equal",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            library.each(
                library.a(0),
                "string",
                library.if_(
                    library.not_(contains(library, library.a(1), lambda element: element, builder.use("string"))),
                    library.ret(library.false()),
                ),
            ),
            library.each(
                library.a(1),
                "string",
                library.if_(
                    library.not_(contains(library, library.a(0), lambda element: element, builder.use("string"))),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    # the field's SQL type, without auto increment
    library.func(
        "column_type",
        ("tup", "table", "str"),
        "str",
        lambda: [
            library.ret(
                library.call(
                    "to_sql_type",
                    field_type(library.g(field_of(library.a(0), library.a(1)), "type"), auto_increment=library.false()),
                )
            )
        ],
    )

    def graph_entry(key, dependencies, tag, body):
        return sorted_put(
            library,
            builder.use("out"),
            library.mk(
                "graph_entry",
                entry("key", key),
                entry("deps", dependencies),
                entry("body", library.variant("node", tag, body)),
            ),
            lambda graph_entry: builder.field(graph_entry, "key"),
        )

    def foreign_key_case():
        foreign_key = builder.use("constraint_type")
        return library.block_value(
            builder.let("remote_table_id", builder.field(foreign_key, "remote_table")),
            library.push(
                builder.use("dependencies"), graph_id(library, GRAPH_ID_TABLE, builder.use("remote_table_id"))
            ),
            library.each(
                builder.field(foreign_key, "fields"),
                "pair",
                library.push(
                    builder.use("dependencies"),
                    graph_id(
                        library, GRAPH_ID_FIELD, builder.use("table_id"), library.tuple_element(builder.use("pair"), 0)
                    ),
                ),
                library.push(
                    builder.use("dependencies"),
                    graph_id(
                        library,
                        GRAPH_ID_FIELD,
                        builder.use("remote_table_id"),
                        library.tuple_element(builder.use("pair"), 1),
                    ),
                ),
            ),
            builder.let(
                "remote",
                library.unwrap(
                    find(
                        library,
                        library.g(builder.use("arg"), "tables"),
                        lambda table: library.g(table, "id"),
                        builder.use("remote_table_id"),
                        "table",
                    ),
                    "remote table missing",
                ),
            ),
            builder.let("remote_fields", library.new_list("str")),
            library.each(
                builder.field(foreign_key, "fields"),
                "pair",
                library.push(builder.use("remote_fields"), library.tuple_element(builder.use("pair"), 1)),
            ),
            library.each(
                library.g(builder.use("remote"), "constraints"),
                "remote_constraint",
                builder.match_of(
                    library.g(builder.use("remote_constraint"), "type"),
                    "remote_primary_key",
                    builder.sequence(),
                    (
                        "primary_key",
                        library.if_(
                            library.call(
                                "strings_set_equal",
                                builder.tuple(
                                    builder.field(builder.use("remote_primary_key"), "fields"),
                                    builder.use("remote_fields"),
                                ),
                            ),
                            library.push(
                                builder.use("remote_keys"),
                                graph_id(
                                    library,
                                    GRAPH_ID_CONSTRAINT,
                                    builder.use("remote_table_id"),
                                    library.g(builder.use("remote_constraint"), "id"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.each(
                library.g(builder.use("remote"), "indices"),
                "remote_index",
                library.if_(
                    library.and_(
                        library.g(builder.use("remote_index"), "unique"),
                        library.call(
                            "strings_set_equal",
                            builder.tuple(
                                library.g(builder.use("remote_index"), "fields"), builder.use("remote_fields")
                            ),
                        ),
                    ),
                    library.push(
                        builder.use("remote_keys"),
                        graph_id(
                            library,
                            GRAPH_ID_INDEX,
                            builder.use("remote_table_id"),
                            library.g(builder.use("remote_index"), "id"),
                        ),
                    ),
                ),
            ),
            library.each(
                builder.use("remote_keys"),
                "remote_key",
                library.push(builder.use("dependencies"), builder.use("remote_key")),
            ),
            library.each(
                builder.field(foreign_key, "fields"),
                "pair",
                library.push(
                    builder.use("column_types"),
                    library.call(
                        "column_type",
                        builder.tuple(builder.use("table"), library.tuple_element(builder.use("pair"), 0)),
                    ),
                ),
                library.push(
                    builder.use("column_types"),
                    library.call(
                        "column_type",
                        builder.tuple(builder.use("remote"), library.tuple_element(builder.use("pair"), 1)),
                    ),
                ),
            ),
            builder.let("old_pairs", library.new_list(("tup", "str", "str"))),
            library.each(
                builder.field(foreign_key, "fields"),
                "pair",
                library.push(
                    builder.use("old_pairs"),
                    builder.tuple(
                        old_field_id(builder.use("table"), library.tuple_element(builder.use("pair"), 0)),
                        old_field_id(builder.use("remote"), library.tuple_element(builder.use("pair"), 1)),
                    ),
                ),
            ),
            library.variant(
                "constraint_type",
                "foreign_key",
                library.mk(
                    "foreign_key",
                    entry("fields", builder.use("old_pairs")),
                    entry("on_delete", builder.field(foreign_key, "on_delete")),
                    entry("on_update", builder.field(foreign_key, "on_update")),
                    entry(
                        "remote_table",
                        library.option_or(
                            library.g(builder.use("remote"), "renamed_from"),
                            "remote_renamed_from",
                            builder.use("remote_table_id"),
                        ),
                    ),
                ),
            ),
        )

    library.func(
        "to_migrate_nodes",
        "version",
        ("list", "graph_entry"),
        lambda: [
            builder.let("out", library.new_list("graph_entry")),
            library.each(
                library.g(builder.use("arg"), "tables"),
                "table",
                builder.let("table_id", library.g(builder.use("table"), "id")),
                builder.let("table_key", graph_id(library, GRAPH_ID_TABLE, builder.use("table_id"))),
                builder.let("table_renamed_from", library.g(builder.use("table"), "renamed_from")),
                graph_entry(
                    builder.use("table_key"),
                    library.new_list("str"),
                    "table",
                    library.call("node_table_new", builder.use("table")),
                ),
                library.each(
                    library.g(builder.use("table"), "fields"),
                    "field",
                    graph_entry(
                        graph_id(
                            library, GRAPH_ID_FIELD, builder.use("table_id"), library.g(builder.use("field"), "id")
                        ),
                        library.new_list("str", builder.use("table_key")),
                        "field",
                        library.mk(
                            "node_field",
                            entry("def", builder.use("field")),
                            entry("table_id", builder.use("table_id")),
                            entry("table_renamed_from", builder.use("table_renamed_from")),
                        ),
                    ),
                ),
                library.each(
                    library.g(builder.use("table"), "indices"),
                    "index",
                    builder.let("dependencies", library.new_list("str", builder.use("table_key"))),
                    builder.let("old_ids", library.new_list("str")),
                    library.each(
                        library.g(builder.use("index"), "fields"),
                        "field_key",
                        library.push(
                            builder.use("dependencies"),
                            graph_id(library, GRAPH_ID_FIELD, builder.use("table_id"), builder.use("field_key")),
                        ),
                        library.push(
                            builder.use("old_ids"), old_field_id(builder.use("table"), builder.use("field_key"))
                        ),
                    ),
                    graph_entry(
                        graph_id(
                            library, GRAPH_ID_INDEX, builder.use("table_id"), library.g(builder.use("index"), "id")
                        ),
                        builder.use("dependencies"),
                        "index",
                        library.mk(
                            "node_index",
                            entry("def", builder.use("index")),
                            entry("table_id", builder.use("table_id")),
                            entry("table_renamed_from", builder.use("table_renamed_from")),
                            entry("fields_old_ids", builder.use("old_ids")),
                        ),
                    ),
                ),
                library.each(
                    library.g(builder.use("table"), "constraints"),
                    "constraint",
                    builder.let("dependencies", library.new_list("str", builder.use("table_key"))),
                    builder.let("remote_keys", library.new_list("str")),
                    builder.let("column_types", library.new_list("str")),
                    builder.let(
                        "old_type",
                        library.match(
                            library.g(builder.use("constraint"), "type"),
                            "constraint_type",
                            [
                                (
                                    "primary_key",
                                    library.block_value(
                                        builder.let("old_ids", library.new_list("str")),
                                        library.each(
                                            builder.field(builder.use("constraint_type"), "fields"),
                                            "field_key",
                                            library.push(
                                                builder.use("dependencies"),
                                                graph_id(
                                                    library,
                                                    GRAPH_ID_FIELD,
                                                    builder.use("table_id"),
                                                    builder.use("field_key"),
                                                ),
                                            ),
                                            library.push(
                                                builder.use("old_ids"),
                                                old_field_id(builder.use("table"), builder.use("field_key")),
                                            ),
                                        ),
                                        library.variant(
                                            "constraint_type",
                                            "primary_key",
                                            library.mk("primary_key", entry("fields", builder.use("old_ids"))),
                                        ),
                                    ),
                                ),
                                ("foreign_key", foreign_key_case()),
                            ],
                        ),
                    ),
                    graph_entry(
                        graph_id(
                            library,
                            GRAPH_ID_CONSTRAINT,
                            builder.use("table_id"),
                            library.g(builder.use("constraint"), "id"),
                        ),
                        builder.use("dependencies"),
                        "constraint",
                        library.mk(
                            "node_constraint",
                            entry("def", builder.use("constraint")),
                            entry("table_id", builder.use("table_id")),
                            entry("table_renamed_from", builder.use("table_renamed_from")),
                            entry("type_old_ids", builder.use("old_type")),
                            entry("remote_keys", builder.use("remote_keys")),
                            entry("column_types", builder.use("column_types")),
                        ),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )
