"""good-ormning-mariadb.atz, expression part: the crate's `mariadb/query/expr.rs` (the expression tree, its type
checking and SQL text), `mariadb/query/helpers.rs` (expression shortcuts and the function result-type rules) and the
expression-level parts of `mariadb/query/utils.rs` (the query context, `check_limit_arg`/`check_limit_type`), plus
`SerialExpr` equality and a field default's SQL (`column_definition`'s default in `mariadb/graph/field.rs`).

An expression is an `expr` object over the union `expr_view` (`view(())`), so trees nest through the object type. A
call's result type comes from a `compute_type` object (the crate's `ComputeType` closure): the interface's
`compute((ctx, path, args))` takes the query context, the error path and the argument types and yields the result
type; the helper functions make the crate's rules, and a user implements the interface for their own functions.

The crate's generated Rust (parameter idents, Rust types, `query_args` token streams) has no counterpart: the query
context records the parameters (`args`, in the crate's `rust_args` order, with `arg_index`/`list_index` as the
crate's `rust_arg_lookup`/`list_params`) and the parameter markers' arguments (`query_args`, the crate's
`query_args`, referenced from the SQL by `\\x01<index>\\x01`, `\\x01L<index>\\x01`, `\\x01T<index>\\x01` markers)."""

from decimal import Decimal, getcontext

from functools import partial

from ..eco_mb import entry
from .common import text, tokens_push_identifier, new_tokens, tokens_push
from .expr_common import (
    any_optional,
    between_case,
    built,
    chain_body,
    empty_built,
    error,
    one_binding_type,
    order_list,
    outer_scopes_reversed,
    primitive_debug,
    path_push,
    primitive,
    row_body,
    window_spec_body,
)
from .schema_common import SEPARATOR
from .mariadb_schema import INTEGERS, PRIMITIVES, TEMPORAL, camel, python_numeric_class, python_unify, table_two

BINARY_OPERATORS = [
    "and",
    "bitwise_and",
    "bitwise_or",
    "bitwise_shift_left",
    "bitwise_shift_right",
    "bitwise_xor",
    "divide",
    "equals",
    "greater_than",
    "greater_than_equal_to",
    "in",
    "int_divide",
    "is",
    "is_not",
    "less_than",
    "less_than_equal_to",
    "like",
    "minus",
    "mod",
    "multiply",
    "not_equals",
    "not_in",
    "null_safe_equals",
    "or",
    "plus",
    "not_regexp",
    "regexp",
    "xor",
]
BINARY_OPERATOR_TOKENS = {
    "plus": "+",
    "minus": "-",
    "multiply": "*",
    "divide": "/",
    "and": "and",
    "or": "or",
    "equals": "=",
    "not_equals": "<>",
    "is": "is",
    "is_not": "is not",
    "less_than": "<",
    "less_than_equal_to": "<=",
    "greater_than": ">",
    "greater_than_equal_to": ">=",
    "like": "like",
    "mod": "%",
    "bitwise_and": "&",
    "bitwise_or": "|",
    "bitwise_xor": "^",
    "bitwise_shift_left": "<<",
    "bitwise_shift_right": ">>",
    "null_safe_equals": "<=>",
    "int_divide": "div",
    "xor": "xor",
    "regexp": "regexp",
    "not_regexp": "not regexp",
}
TUPLE_COMPARISONS = [
    "equals",
    "not_equals",
    "less_than",
    "less_than_equal_to",
    "greater_than",
    "greater_than_equal_to",
    "null_safe_equals",
]
ARITHMETIC = ["plus", "minus", "multiply", "divide", "int_divide", "mod"]
ARITHMETIC_BITWISE = ARITHMETIC + [
    "bitwise_and",
    "bitwise_or",
    "bitwise_xor",
    "bitwise_shift_left",
    "bitwise_shift_right",
]
PREFIX_OPERATORS = [("bitwise_not", "~"), ("minus", "-"), ("not", "not")]
ORDERS = ["asc", "desc"]
TRIM_WHERES = ["both", "leading", "trailing"]
FRAME_TYPES = ["range", "rows"]
FUNCTION_OPTIONALITIES = ["never", "any_arg", "first_arg", "always", "any_arg_or_parsed"]
PARENTS = ["other", "comparison", "in_list", "interval"]
# (expr_view tag = constructor, payload spec); `lit_u64` holds the u64's bits in a long, `lit_datetime` (the crate's
# `LitDatetimeChrono`, a `NaiveDateTime`) microseconds since 1970-01-01 00:00:00
LITERALS = [
    ("lit_any_decimal", "str"),
    ("lit_any_float", "double"),
    ("lit_any_int", "long"),
    ("lit_bool", "bool"),
    ("lit_bytes", ("list", "ubyte")),
    ("lit_date", "str"),
    ("lit_datetime", "long"),
    ("lit_f32", "float"),
    ("lit_f64", "double"),
    ("lit_i16", "short"),
    ("lit_i32", "int"),
    ("lit_i64", "long"),
    ("lit_string", "str"),
    ("lit_time", "str"),
    ("lit_timestamp", "str"),
    ("lit_u32", "uint"),
    ("lit_u64", "long"),
]
LIT_TAGS = [tag for tag, _ in LITERALS] + ["lit_null"]
# `SerialExpr`'s variants (field defaults); the others have no serial form
SERIAL_TAGS = [
    "between",
    "bin_op",
    "bin_op_chain",
    "cast",
    "collate",
    "like",
    "lit_array",
    "prefix_op",
    "lit_null",
] + [tag for tag, _ in LITERALS if tag not in ("lit_any_float", "lit_u64")]
# `is_computed`'s calls computed only when an argument is
PASS_THROUGH_FUNCTIONS = [
    "coalesce",
    "ifnull",
    "nullif",
    "if",
    "greatest",
    "least",
    "min",
    "max",
    "first_value",
    "last_value",
    "nth_value",
    "lag",
    "lead",
]
DATE_UNITS = ["day", "week", "month", "quarter", "year", "year_month"]
NUMERIC_RANK = {"signed": 0, "unsigned": 1, "decimal": 2, "float": 3}
CAST_TYPE = {
    "any_null": "signed",
    "any_int": "signed",
    "bool": "signed",
    "i8": "signed",
    "i16": "signed",
    "i32": "signed",
    "i64": "signed",
    "u8": "unsigned",
    "u16": "unsigned",
    "u32": "unsigned",
    "u64": "unsigned",
    "f32": "float",
    "any_float": "double",
    "f64": "double",
    "any_decimal": "decimal",
    "decimal": "decimal",
    "string": "char",
    "bytes": "binary",
    "any_datetime": "datetime",
    "datetime": "datetime",
    "any_date": "date",
    "date": "date",
    "any_time": "time",
    "time": "time",
}
NUMERIC_PRIMITIVES = INTEGERS + ["bool", "any_decimal", "decimal", "any_float", "f32", "f64"]
MARKER = "\x01"


def half_min_subnormal_digits():
    """The significant digits of 2^-1075 (half the smallest f64 subnormal, at 10^-324): a decimal literal at that
    magnitude parses to a nonzero f64 only when its digits are greater (ties go to the even zero)."""
    getcontext().prec = 3000
    text = format(Decimal(1) / Decimal(2**1075), "f").split(".")[1]
    assert len(text) - len(text.lstrip("0")) == 323
    return text.lstrip("0").rstrip("0")


# ---- builder shorthands shared by the parts below


def big_long(library, number):
    """A long literal exact beyond 2^53 (the number encoding's exact range), built from 32-bit halves."""
    if -(1 << 53) <= number <= (1 << 53):
        return library.long(number)
    return library.add(
        library.module_builder.operator_mul(library.long(number >> 32), library.long(1 << 32)),
        library.long(number & 0xFFFFFFFF),
    )


def simple(library, tag, optional=None):
    """A non-custom type of the prim `tag`, `optional` an expr (default false)."""
    return library.mk(
        "type",
        entry("opt", optional if optional is not None else library.false()),
        entry(
            "type",
            library.mk(
                "type_simple", entry("custom", library.none("str")), entry("type", library.variant("type_prim", tag))
            ),
        ),
    )


def simple_of(library, prim_value, optional):
    """A non-custom type of the prim value `prim_value`."""
    return library.mk(
        "type",
        entry("opt", optional),
        entry("type", library.mk("type_simple", entry("custom", library.none("str")), entry("type", prim_value))),
    )


def with_optional(library, type_, optional):
    return library.mk("type", entry("opt", optional), entry("type", library.builder.field(type_, "type")))


def with_prim(library, type_, tag):
    """`t` with its simple type replaced by the non-custom prim `tag` (opt kept)."""
    return simple(library, tag, library.builder.field(type_, "opt"))


def context_error(library, context, path, *message):
    return error(library, library.m(context, "errs"), path, *message)


def map_binding_types(library, list_, function):
    """A new binding type list of `function(x)` (an expr over the element `x`) for each element."""
    builder = library.builder
    label = library.label("mapped")
    return library.block_value(
        builder.let(label, library.new_list("binding_type")),
        library.each(
            list_, label + "_element", library.push(builder.use(label), function(builder.use(label + "_element")))
        ),
        builder.use(label),
    )


def binding_type_retype(library, binding_type, type_):
    return library.mk(
        "binding_type", entry("binding", library.builder.field(binding_type, "binding")), entry("type", type_)
    )


def quoted(library, text):
    """Rust's `{:?}` of a string."""
    return library.call("string_debug", text)


def make_expr(library, tag, payload=None):
    return library.new("expr", entry("view", library.variant("expr_view", tag, payload)))


def enum_equal(library, tags, left, right):
    return library.match(left, "_", [(tag, library.is_tag(right, [tag])) for tag in tags])


def declare(library):
    library.context_error_in = partial(context_error, library)
    declare_types(library)
    declare_context(library)
    declare_checks(library)
    declare_literals(library)
    declare_build(library)
    declare_bin_op(library)
    declare_window(library)
    declare_constructors(library)
    declare_helpers(library)
    declare_equal(library)
    declare_migration(library)


# ---- the tree


def declare_types(library):
    builder = library.builder
    library.enum("bin_op", BINARY_OPERATORS)
    library.enum("prefix_op", [tag for tag, _ in PREFIX_OPERATORS])
    library.enum("order", ORDERS)
    library.enum("trim_where", TRIM_WHERES)
    library.enum("parent", PARENTS)
    library.enum("frame_type", FRAME_TYPES)
    library.union(
        "frame_bound",
        [
            ("current_row", None),
            ("following", "expr"),
            ("preceding", "expr"),
            ("unbounded_following", None),
            ("unbounded_preceding", None),
        ],
    )
    library.record("window_frame", [("end", ("opt", "frame_bound")), ("start", "frame_bound"), ("type", "frame_type")])
    library.record(
        "window_spec",
        [
            ("base", ("opt", "str")),
            ("partition_by", ("list", "expr")),
            ("order_by", ("list", "order_by")),
            ("frame", ("opt", "window_frame")),
        ],
    )
    library.union("window_over", [("named", "str"), ("spec", "window_spec")])
    library.record("binding", [("id", "str"), ("table_id", "str")])
    library.record("binding_type", [("binding", "binding"), ("type", "type")])
    library.record("built", [("type", ("list", "binding_type")), ("sql", "str")])
    library.record("field_ref", [("field_id", "str"), ("table_id", "str")])
    library.record("param", [("name", "str"), ("type", "type")])
    library.record("param_list", [("name", "str"), ("types", ("list", "type"))])
    library.record("order_by", [("expr", "expr"), ("order", "order")])
    library.record("expr_between", [("e", "expr"), ("negated", "bool"), ("low", "expr"), ("high", "expr")])
    library.record("expr_bin_op", [("left", "expr"), ("op", "bin_op"), ("right", "expr")])
    library.record("expr_bin_op_chain", [("op", "bin_op"), ("exprs", ("list", "expr"))])
    library.record(
        "expr_call",
        [("func", "str"), ("args", ("list", "expr")), ("compute_type", "compute_type"), ("distinct", "bool")],
    )
    library.record("case_branch", [("cond", "expr"), ("res", "expr")])
    library.record(
        "expr_case", [("operand", ("opt", "expr")), ("conditions", ("list", "case_branch")), ("else_", ("opt", "expr"))]
    )
    library.record("expr_cast", [("e", "expr"), ("type", "type"), ("type_args", ("list", "uint"))])
    library.record("expr_collate", [("e", "expr"), ("collation", "str")])
    library.record("expr_extract", [("unit", "str"), ("e", "expr")])
    library.record(
        "expr_group_concat",
        [
            ("distinct", "bool"),
            ("args", ("list", "expr")),
            ("order_by", ("list", "order_by")),
            ("separator", ("opt", "str")),
            ("limit", ("opt", "expr")),
        ],
    )
    library.record("expr_interval", [("value", "expr"), ("unit", "str")])
    library.record(
        "expr_like", [("expr", "expr"), ("negated", "bool"), ("pattern", "expr"), ("escape", ("opt", "expr"))]
    )
    library.record("expr_prefix_op", [("op", "prefix_op"), ("right", "expr")])
    library.record("expr_trim", [("where", ("opt", "trim_where")), ("what", ("opt", "expr")), ("e", "expr")])
    library.record("expr_window", [("expr", "expr"), ("over", "window_over")])
    library.union(
        "expr_view",
        [
            ("between", "expr_between"),
            ("bin_op", "expr_bin_op"),
            ("bin_op_chain", "expr_bin_op_chain"),
            ("call", "expr_call"),
            ("case", "expr_case"),
            ("cast", "expr_cast"),
            ("collate", "expr_collate"),
            ("exists", "select"),
            ("extract", "expr_extract"),
            ("group_concat", "expr_group_concat"),
            ("field", "field_ref"),
            ("interval", "expr_interval"),
            ("like", "expr_like"),
            ("lit_array", ("list", "expr")),
            ("lit_null", "type_simple"),
            *LITERALS,
            ("param", "param"),
            ("param_list", "param_list"),
            ("paren", "expr"),
            ("prefix_op", "expr_prefix_op"),
            ("select", "select"),
            ("star", None),
            ("trim", "expr_trim"),
            ("window", "expr_window"),
        ],
    )
    library.obj("expr", [("view", "expr_view")])
    library.interface(
        "compute_type",
        [
            (
                "compute",
                ("tup", "query_context", ("list", "str"), ("list", ("list", "binding_type"))),
                ("list", "binding_type"),
            )
        ],
    )

    # enum constructors and names
    for name, tags in [
        ("bin_op", BINARY_OPERATORS),
        ("prefix_op", [tag for tag, _ in PREFIX_OPERATORS]),
        ("order", ORDERS),
        ("trim_where", TRIM_WHERES),
        ("frame_type", FRAME_TYPES),
    ]:
        for tag in tags:
            library.func(
                name + "_" + tag, "()", name, lambda name=name, tag=tag: [library.ret(library.variant(name, tag))]
            )
    for tag in ["current_row", "unbounded_following", "unbounded_preceding"]:
        library.func(
            "frame_bound_" + tag,
            "()",
            "frame_bound",
            lambda tag=tag: [library.ret(library.variant("frame_bound", tag))],
        )
    for tag in ["following", "preceding"]:
        library.func(
            "frame_bound_" + tag,
            "expr",
            "frame_bound",
            lambda tag=tag: [library.ret(library.variant("frame_bound", tag, builder.use("arg")))],
        )
    library.func(
        "bin_op_debug",
        "bin_op",
        "str",
        lambda: [
            library.ret(
                library.match(builder.use("arg"), "_", [(tag, library.s(camel(tag))) for tag in BINARY_OPERATORS])
            )
        ],
    )
    library.func(
        "order_sql",
        "order",
        "str",
        lambda: [library.ret(library.match(builder.use("arg"), "_", [(tag, library.s(tag)) for tag in ORDERS]))],
    )


# ---- scopes, the context


def declare_context(library):
    builder, module_builder = library.builder, library.module_builder

    library.obj("scope", [("entries", ("list", "binding_type")), ("index", ("map", "str", "int_box"))])

    def binding_key(binding):
        return library.cat(builder.field(binding, "table_id"), SEPARATOR, builder.field(binding, "id"))

    library.func(
        "scope_new",
        "()",
        "scope",
        lambda: [
            library.ret(
                library.new(
                    "scope",
                    entry("entries", library.new_list("binding_type")),
                    entry("index", library.new_map("str", "int_box")),
                )
            )
        ],
    )
    # `scope.insert(binding, type)`
    library.func(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            builder.let("k", binding_key(library.a(1))),
            builder.let("ent", library.mk("binding_type", entry("binding", library.a(1)), entry("type", library.a(2)))),
            library.ifel(
                builder.call_method(library.g(library.a(0), "index"), "has", builder.use("k")),
                [
                    library.list_set(
                        library.g(library.a(0), "entries"),
                        module_builder.as_(
                            builder.call_method(library.g(library.a(0), "index"), "get", builder.use("k")),
                            module_builder.types_int(),
                        ),
                        builder.use("ent"),
                    )
                ],
                [
                    builder.call_method(
                        library.g(library.a(0), "index"),
                        "put",
                        builder.tuple(
                            builder.use("k"),
                            module_builder.as_(
                                library.len_(library.g(library.a(0), "entries")), library.type_lowered("int_box")
                            ),
                        ),
                    ),
                    library.push(library.g(library.a(0), "entries"), builder.use("ent")),
                ],
            ),
        ],
    )
    library.func(
        "scope_get",
        ("tup", "scope", "binding"),
        ("opt", "type"),
        lambda: [
            builder.let("k", binding_key(library.a(1))),
            library.if_(
                builder.call_method(library.g(library.a(0), "index"), "has", builder.use("k")),
                library.ret(
                    library.some(
                        "type",
                        builder.field(
                            library.get(
                                library.g(library.a(0), "entries"),
                                module_builder.as_(
                                    builder.call_method(library.g(library.a(0), "index"), "get", builder.use("k")),
                                    module_builder.types_int(),
                                ),
                            ),
                            "type",
                        ),
                    )
                ),
            ),
            library.ret(library.none("type")),
        ],
    )
    library.func(
        "scope_clone",
        "scope",
        "scope",
        lambda: [
            builder.let("s", library.call("scope_new")),
            library.each(
                library.g(builder.use("arg"), "entries"),
                "x",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("s"),
                        builder.field(builder.use("x"), "binding"),
                        builder.field(builder.use("x"), "type"),
                    ),
                ),
            ),
            library.ret(builder.use("s")),
        ],
    )
    # `ExprValName`'s Display
    library.func(
        "binding_text",
        "binding",
        "str",
        lambda: [
            library.ret(
                library.cond(
                    library.eq(library.arg("table_id"), library.s("")),
                    library.arg("id"),
                    library.cat(library.arg("table_id"), ".", library.arg("id")),
                )
            )
        ],
    )

    # `MariadbFieldInfo` (keyed by `field_id` in its table) and `MariadbTableInfo`
    library.record("field_info", [("field_id", "str"), ("has_default", "bool"), ("sql_name", "str"), ("type", "type")])
    library.obj("table_info", [("sql_name", "str"), ("fields", ("list", "field_info"))])
    library.func(
        "table_info_field",
        ("tup", "table_info", "str"),
        ("opt", "field_info"),
        lambda: [
            library.each(
                library.g(library.a(0), "fields"),
                "f",
                library.if_(
                    library.eq(builder.field(builder.use("f"), "field_id"), library.a(1)),
                    library.ret(library.some("field_info", builder.use("f"))),
                ),
            ),
            library.ret(library.none("field_info")),
        ],
    )

    # A parameter (the crate's `rust_args` entry): single (`types` = its one type) or list.
    library.record("argument_declaration", [("name", "str"), ("list", "bool"), ("types", ("list", "type"))])
    # A marker's argument (the crate's `query_args` entry): a single parameter's name, a list parameter's
    # (name, element template, width), a table parameter's (name, column templates, column names, ordinality).
    library.record("query_arg_list", [("name", "str"), ("template", "str"), ("width", "int")])
    library.record(
        "query_arg_table",
        [("name", "str"), ("templates", ("list", "str")), ("names", ("list", "str")), ("with_ordinality", "bool")],
    )
    library.union("query_arg", [("single", "str"), ("list", "query_arg_list"), ("table", "query_arg_table")])
    library.obj(
        "query_context",
        [
            ("errs_cell", ("list", "errs")),
            ("expr_parent", "parent"),
            ("in_duplicate_key_update", "bool"),
            ("outer", ("list", "scope")),
            ("outer_length", "int"),
            ("args", ("list", "argument_declaration")),
            ("arg_index", ("map", "str", "int_box")),
            ("list_index", ("map", "str", "int_box")),
            ("query_args", ("list", "query_arg")),
            ("table_aliases", ("map", "str", "str")),
            ("tables", ("map", "str", "table_info")),
        ],
    )
    # an object field is not settable: the swappable error sink is a one-element list
    library.method(
        "query_context",
        "errs",
        "()",
        "errs",
        lambda: [library.ret(library.get(library.inner("errs_cell"), library.int_(0)))],
    )
    library.method(
        "query_context",
        "set_errs",
        "errs",
        None,
        lambda: [library.list_set(library.inner("errs_cell"), library.int_(0), builder.use("arg"))],
    )
    library.method(
        "query_context",
        "set_parent",
        "parent",
        None,
        lambda: [module_builder.set(library.inner("expr_parent"), builder.use("arg"))],
    )
    library.method(
        "query_context",
        "set_in_duplicate_key_update",
        "bool",
        None,
        lambda: [module_builder.set(library.inner("in_duplicate_key_update"), builder.use("arg"))],
    )
    library.method(
        "query_context",
        "push_outer",
        "scope",
        None,
        lambda: [
            library.ifel(
                library.lt(library.inner("outer_length"), library.len_(library.inner("outer"))),
                [library.list_set(library.inner("outer"), library.inner("outer_length"), builder.use("arg"))],
                [library.push(library.inner("outer"), builder.use("arg"))],
            ),
            module_builder.set(
                library.inner("outer_length"), library.add(library.inner("outer_length"), library.int_(1))
            ),
        ],
    )
    library.method(
        "query_context",
        "pop_outer",
        "()",
        None,
        lambda: [
            module_builder.set(
                library.inner("outer_length"), library.sub(library.inner("outer_length"), library.int_(1))
            )
        ],
    )
    # `query_args.push(arg)`, giving its index
    library.method(
        "query_context",
        "push_query_arg",
        "query_arg",
        "int",
        lambda: [
            library.push(library.inner("query_args"), builder.use("arg")),
            library.ret(library.sub(library.len_(library.inner("query_args")), library.int_(1))),
        ],
    )
    library.func(
        "query_context_new",
        ("tup", "errs", ("map", "str", "table_info")),
        "query_context",
        lambda: [
            library.ret(
                library.new(
                    "query_context",
                    entry("errs_cell", library.new_list("errs", library.a(0))),
                    entry("expr_parent", library.variant("parent", "other")),
                    entry("in_duplicate_key_update", library.false()),
                    entry("outer", library.new_list("scope")),
                    entry("outer_length", library.int_(0)),
                    entry("args", library.new_list("argument_declaration")),
                    entry("arg_index", library.new_map("str", "int_box")),
                    entry("list_index", library.new_map("str", "int_box")),
                    entry("query_args", library.new_list("query_arg")),
                    entry("table_aliases", library.new_map("str", "str")),
                    entry("tables", library.a(1)),
                )
            )
        ],
    )


# ---- type checks


def python_general_unify(left, right):
    """`check_general_same_type`'s unification: `unify_types`, else the numeric widening."""
    unified = python_unify(left, right)
    if unified is not None:
        return unified
    left_class, right_class = python_numeric_class(left), python_numeric_class(right)
    if left_class is None or right_class is None:
        return None
    widest_class = max(left_class, right_class, key=lambda numeric_class: NUMERIC_RANK[numeric_class])
    if widest_class == "float":
        return "f64"
    if widest_class == "decimal":
        return "decimal"
    signed = left_class == "signed" or right_class == "signed"
    mixed = left_class != right_class
    if mixed and (left == "u64" or right == "u64"):
        return "decimal"

    def rank(tag):
        if tag in ("bool", "i8", "u8"):
            return 1
        if tag in ("i16", "u16"):
            return 2
        if tag in ("i32", "u32"):
            return 3
        return 4

    width_rank = max(rank(left), rank(right)) + (1 if mixed else 0)
    if signed:
        return {1: "i8", 2: "i16", 3: "i32"}.get(width_rank, "i64")
    return {1: "u8", 2: "u16", 3: "u32"}.get(width_rank, "u64")


def declare_checks(library):
    builder, module_builder = library.builder, library.module_builder

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    def custom_debug(custom):
        return library.match(
            custom,
            "cd",
            [("some", library.cat("Some(", quoted(library, builder.use("cd")), ")")), ("none", library.s("None"))],
        )

    library.func(
        "type_simple_equal",
        ("tup", "type_simple", "type_simple"),
        "bool",
        lambda: [
            library.ret(
                library.and_(
                    library.call(
                        "option_string_equal",
                        builder.tuple(builder.field(library.a(0), "custom"), builder.field(library.a(1), "custom")),
                    ),
                    library.call(
                        "primitive_equal",
                        builder.tuple(builder.field(library.a(0), "type"), builder.field(library.a(1), "type")),
                    ),
                )
            )
        ],
    )
    library.func(
        "type_equal",
        ("tup", "type", "type"),
        "bool",
        lambda: [
            library.ret(
                library.and_(
                    library.eq(builder.field(library.a(0), "opt"), builder.field(library.a(1), "opt")),
                    library.call(
                        "type_simple_equal",
                        builder.tuple(builder.field(library.a(0), "type"), builder.field(library.a(1), "type")),
                    ),
                )
            )
        ],
    )
    library.func(
        "types_equal",
        ("tup", ("list", "type"), ("list", "type")),
        "bool",
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(library.a(0)), library.len_(library.a(1)))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(library.a(0)),
                "i",
                library.if_(
                    library.not_(
                        library.call(
                            "type_equal",
                            builder.tuple(
                                library.get(library.a(0), builder.use("i")), library.get(library.a(1), builder.use("i"))
                            ),
                        )
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    # `{:?}` of a `Vec<Type>`
    library.func(
        "types_debug",
        ("list", "type"),
        "str",
        lambda: [
            builder.let("parts", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "t",
                library.push(builder.use("parts"), library.call("type_debug", builder.use("t"))),
            ),
            library.ret(library.cat("[", library.join(builder.use("parts"), ", "), "]")),
        ],
    )
    # `{:?}` of the `Vec<&SimpleSimpleType>` of a binding type list
    library.func(
        "binding_type_primitives_debug",
        ("list", "binding_type"),
        "str",
        lambda: [
            builder.let("parts", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "x",
                library.push(builder.use("parts"), primitive_debug(library, builder.field(builder.use("x"), "type"))),
            ),
            library.ret(library.cat("[", library.join(builder.use("parts"), ", "), "]")),
        ],
    )
    # `ExprType::assert_scalar`
    library.func(
        "assert_scalar",
        ("tup", "errs", ("list", "str"), ("list", "binding_type")),
        ("opt", "type"),
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(library.a(2)), library.int_(1))),
                error(
                    library,
                    library.a(0),
                    library.a(1),
                    "Select outputs must be scalars, but got result with more than one field: ",
                    library.to_s(library.len_(library.a(2))),
                ),
                library.ret(library.none("type")),
            ),
            library.ret(library.some("type", builder.field(library.get(library.a(2), library.int_(0)), "type"))),
        ],
    )
    library.func(
        "numeric_rank",
        "numeric_class",
        "int",
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "_",
                    [(numeric_class, library.int_(rank)) for numeric_class, rank in NUMERIC_RANK.items()],
                )
            )
        ],
    )
    library.func(
        "general_unify",
        ("tup", "type_prim", "type_prim"),
        ("opt", "type_prim"),
        lambda: [
            library.ret(
                table_two(
                    library,
                    library.a(0),
                    library.a(1),
                    python_general_unify,
                    lambda unified: (
                        library.none("type_prim")
                        if unified is None
                        else library.some("type_prim", library.variant("type_prim", unified))
                    ),
                )
            )
        ],
    )
    # `unified_type((left, right, unified))`
    library.func(
        "unified_type",
        ("tup", "type", "type", "type_prim"),
        "type",
        lambda: [
            library.if_(
                library.call("primitive_equal", builder.tuple(library.a(2), primitive(library, library.a(0)))),
                library.ret(library.a(0)),
            ),
            library.if_(
                library.call("primitive_equal", builder.tuple(library.a(2), primitive(library, library.a(1)))),
                library.ret(library.a(1)),
            ),
            library.ret(
                library.mk(
                    "type",
                    entry("opt", builder.field(library.a(0), "opt")),
                    entry(
                        "type",
                        library.mk(
                            "type_simple",
                            entry(
                                "custom",
                                library.match(
                                    builder.field(library.a(0), "type", "custom"),
                                    "lc",
                                    [
                                        ("some", library.some("str", builder.use("lc"))),
                                        ("none", builder.field(library.a(1), "type", "custom")),
                                    ],
                                ),
                            ),
                            entry("type", library.a(2)),
                        ),
                    ),
                )
            ),
        ],
    )
    library.func(
        "check_general_same_type",
        ("tup", "query_context", ("list", "str"), "type", "type"),
        "type",
        lambda: [
            builder.let("l", library.a(2)),
            builder.let("r", library.a(3)),
            builder.match_of(
                library.call(
                    "general_unify",
                    builder.tuple(primitive(library, builder.use("l")), primitive(library, builder.use("r"))),
                ),
                "u",
                None,
                (
                    "none",
                    builder.sequence(
                        context_error(
                            library,
                            library.a(0),
                            library.a(1),
                            "Operator arms types don't match: left has type ",
                            primitive_debug(library, builder.use("l")),
                            " and right has ",
                            primitive_debug(library, builder.use("r")),
                        ),
                        library.ret(builder.use("l")),
                    ),
                ),
                (
                    "some",
                    builder.sequence(
                        builder.match_of(
                            builder.field(builder.use("l"), "type", "custom"),
                            "lc",
                            builder.sequence(),
                            (
                                "some",
                                builder.match_of(
                                    builder.field(builder.use("r"), "type", "custom"),
                                    "rc",
                                    builder.sequence(),
                                    (
                                        "some",
                                        library.if_(
                                            library.not_(library.eq(builder.use("lc"), builder.use("rc"))),
                                            context_error(
                                                library,
                                                library.a(0),
                                                library.a(1),
                                                "Operator arms custom types don't match: left has type ",
                                                builder.use("lc"),
                                                " and right has ",
                                                builder.use("rc"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "out",
                            library.call(
                                "unified_type", builder.tuple(builder.use("l"), builder.use("r"), builder.use("u"))
                            ),
                        ),
                        library.ret(
                            with_optional(
                                library,
                                builder.use("out"),
                                library.or_(
                                    builder.field(builder.use("l"), "opt"), builder.field(builder.use("r"), "opt")
                                ),
                            )
                        ),
                    ),
                ),
            ),
        ],
    )
    library.func(
        "check_general_same",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type"), ("list", "binding_type")),
        ("list", "binding_type"),
        lambda: [
            builder.let("l", library.a(2)),
            builder.let("r", library.a(3)),
            library.if_(
                library.not_(library.eq(library.len_(builder.use("l")), library.len_(builder.use("r")))),
                context_error(
                    library,
                    library.a(0),
                    library.a(1),
                    "Operator arms record type lengths don't match: left has ",
                    library.to_s(library.len_(builder.use("l"))),
                    " fields and right has ",
                    library.to_s(library.len_(builder.use("r"))),
                ),
                library.ret(builder.use("l")),
            ),
            library.if_(
                library.and_(
                    library.eq(library.len_(builder.use("l")), library.int_(1)),
                    library.eq(library.len_(builder.use("r")), library.int_(1)),
                ),
                library.ret(
                    library.new_list(
                        "binding_type",
                        binding_type_retype(
                            library,
                            library.get(builder.use("l"), library.int_(0)),
                            library.call(
                                "check_general_same_type",
                                builder.tuple(
                                    library.a(0),
                                    library.a(1),
                                    builder.field(library.get(builder.use("l"), library.int_(0)), "type"),
                                    builder.field(library.get(builder.use("r"), library.int_(0)), "type"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.let("out", library.new_list("binding_type")),
            library.range_(
                library.len_(builder.use("l")),
                "i",
                library.push(
                    builder.use("out"),
                    binding_type_retype(
                        library,
                        library.get(builder.use("l"), builder.use("i")),
                        library.call(
                            "check_general_same_type",
                            builder.tuple(
                                library.a(0),
                                path_push(library, library.a(1), "Record pair ", library.to_s(builder.use("i"))),
                                builder.field(library.get(builder.use("l"), builder.use("i")), "type"),
                                builder.field(library.get(builder.use("r"), builder.use("i")), "type"),
                            ),
                        ),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )
    library.func(
        "check_same",
        ("tup", "errs", ("list", "str"), ("list", "binding_type"), ("list", "binding_type")),
        ("opt", "type"),
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar", builder.tuple(library.a(0), path_push(library, library.a(1), "Left"), library.a(2))
                ),
                "l",
                None,
                ("none", library.ret(library.none("type"))),
                (
                    "some",
                    builder.match_of(
                        library.call(
                            "assert_scalar",
                            builder.tuple(library.a(0), path_push(library, library.a(1), "Right"), library.a(3)),
                        ),
                        "r",
                        None,
                        ("none", library.ret(library.none("type"))),
                        (
                            "some",
                            builder.sequence(
                                library.if_(
                                    library.and_(
                                        library.is_some(builder.field(builder.use("l"), "type", "custom")),
                                        library.is_some(builder.field(builder.use("r"), "type", "custom")),
                                        library.not_(
                                            library.call(
                                                "option_string_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("l"), "type", "custom"),
                                                    builder.field(builder.use("r"), "type", "custom"),
                                                ),
                                            )
                                        ),
                                    ),
                                    error(
                                        library,
                                        library.a(0),
                                        library.a(1),
                                        "Operator arms custom types don't match: left has type ",
                                        custom_debug(builder.field(builder.use("l"), "type", "custom")),
                                        " and right has ",
                                        custom_debug(builder.field(builder.use("r"), "type", "custom")),
                                    ),
                                ),
                                builder.match_of(
                                    library.call(
                                        "unify_types",
                                        builder.tuple(
                                            primitive(library, builder.use("l")), primitive(library, builder.use("r"))
                                        ),
                                    ),
                                    "u",
                                    None,
                                    (
                                        "none",
                                        builder.sequence(
                                            error(
                                                library,
                                                library.a(0),
                                                library.a(1),
                                                "Operator arms types don't match: left has type ",
                                                primitive_debug(library, builder.use("l")),
                                                " and right has ",
                                                primitive_debug(library, builder.use("r")),
                                            ),
                                            library.ret(library.some("type", builder.use("l"))),
                                        ),
                                    ),
                                    (
                                        "some",
                                        builder.sequence(
                                            builder.let(
                                                "out",
                                                library.call(
                                                    "unified_type",
                                                    builder.tuple(builder.use("l"), builder.use("r"), builder.use("u")),
                                                ),
                                            ),
                                            library.ret(
                                                library.some(
                                                    "type",
                                                    with_optional(
                                                        library,
                                                        builder.use("out"),
                                                        library.or_(
                                                            builder.field(builder.use("l"), "opt"),
                                                            builder.field(builder.use("r"), "opt"),
                                                        ),
                                                    ),
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ],
    )
    library.func(
        "check_bool",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type")),
        None,
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar", builder.tuple(library.m(library.a(0), "errs"), library.a(1), library.a(2))
                ),
                "t",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.if_(
                        library.not_(
                            library.is_tag(primitive(library, builder.use("t")), NUMERIC_PRIMITIVES + ["any_null"])
                        ),
                        context_error(
                            library,
                            library.a(0),
                            library.a(1),
                            "Expected a bool or number but got ",
                            primitive_debug(library, builder.use("t")),
                        ),
                    ),
                ),
            )
        ],
    )

    # `s.to_ascii_lowercase() == lower` (`lower` lower-case ASCII)
    library.func(
        "string_ascii_case_insensitive_equal",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("ab", builder.call(module_builder.eval_str_utf8(), library.a(0))),
            builder.let("bb", builder.call(module_builder.eval_str_utf8(), library.a(1))),
            library.if_(
                library.not_(library.eq(library.len_(builder.use("ab")), library.len_(builder.use("bb")))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(builder.use("ab")),
                "i",
                builder.let("x", byte_to_int(library.get(builder.use("ab"), builder.use("i")))),
                builder.let("y", byte_to_int(library.get(builder.use("bb"), builder.use("i")))),
                library.if_(
                    library.not_(
                        library.or_(
                            library.eq(builder.use("x"), builder.use("y")),
                            library.and_(
                                library.not_(library.lt(builder.use("x"), library.int_(65))),
                                library.not_(library.lt(library.int_(90), builder.use("x"))),
                                library.eq(library.add(builder.use("x"), library.int_(32)), builder.use("y")),
                            ),
                        )
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    library.func(
        "date_unit",
        "str",
        "bool",
        lambda: [
            library.ret(
                library.or_(
                    *[
                        library.call(
                            "string_ascii_case_insensitive_equal", builder.tuple(builder.use("arg"), library.s(unit))
                        )
                        for unit in DATE_UNITS
                    ]
                )
            )
        ],
    )
    library.func(
        "to_sql_cast_type",
        "type_prim",
        "str",
        lambda: [
            library.ret(
                library.match(builder.use("arg"), "_", [(tag, library.s(CAST_TYPE[tag])) for tag in PRIMITIVES])
            )
        ],
    )

    def view(expr):
        return library.g(expr, "view")

    library.func(
        "is_sql_literal",
        "expr",
        "bool",
        lambda: [
            library.ret(
                library.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        *[(tag, library.true()) for tag in LIT_TAGS],
                        (
                            "lit_array",
                            library.block_value(
                                library.each(
                                    builder.use("v"),
                                    "el",
                                    library.if_(
                                        library.not_(library.call("is_sql_literal", builder.use("el"))),
                                        library.ret(library.false()),
                                    ),
                                ),
                                library.true(),
                            ),
                        ),
                        ("paren", library.call("is_sql_literal", builder.use("v"))),
                        (
                            "prefix_op",
                            library.cond(
                                library.is_tag(builder.field(builder.use("v"), "op"), ["minus"]),
                                library.call("is_sql_literal", builder.field(builder.use("v"), "right")),
                                library.false(),
                            ),
                        ),
                    ],
                    library.false(),
                )
            )
        ],
    )

    def any_computed(list_):
        label = library.label("any_computed")
        return builder.module_builder.labeled(
            label,
            builder.sequence(
                library.each(
                    list_,
                    "acx",
                    library.if_(
                        library.call("is_computed", builder.use("acx")),
                        builder.module_builder.return_to(label, library.true()),
                    ),
                ),
                builder.module_builder.return_to(label, library.false()),
            ),
        )

    library.func(
        "is_computed",
        "expr",
        "bool",
        lambda: [
            library.ret(
                library.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        ("bin_op", library.is_tag(builder.field(builder.use("v"), "op"), ARITHMETIC_BITWISE)),
                        ("bin_op_chain", library.is_tag(builder.field(builder.use("v"), "op"), ARITHMETIC_BITWISE)),
                        ("prefix_op", library.is_tag(builder.field(builder.use("v"), "op"), ["minus", "bitwise_not"])),
                        ("cast", library.true()),
                        ("extract", library.true()),
                        (
                            "call",
                            library.cond(
                                library.or_(
                                    *[
                                        library.eq(builder.field(builder.use("v"), "func"), library.s(function_name))
                                        for function_name in PASS_THROUGH_FUNCTIONS
                                    ]
                                ),
                                any_computed(builder.field(builder.use("v"), "args")),
                                library.true(),
                            ),
                        ),
                        (
                            "case",
                            library.or_(
                                library.block_value(
                                    library.each(
                                        builder.field(builder.use("v"), "conditions"),
                                        "cc",
                                        library.if_(
                                            library.call("is_computed", builder.field(builder.use("cc"), "res")),
                                            library.ret(library.true()),
                                        ),
                                    ),
                                    library.false(),
                                ),
                                library.match(
                                    builder.field(builder.use("v"), "else_"),
                                    "ce",
                                    [
                                        ("some", library.call("is_computed", builder.use("ce"))),
                                        ("none", library.false()),
                                    ],
                                ),
                            ),
                        ),
                        ("paren", library.call("is_computed", builder.use("v"))),
                        ("collate", library.call("is_computed", builder.field(builder.use("v"), "e"))),
                        ("window", library.call("is_computed", builder.field(builder.use("v"), "expr"))),
                        # `s.returning.len() == 1 && is_computed(&s.returning[0].e)`, over the statement (phase B2)
                        ("select", library.call("select_computed", builder.use("v"))),
                    ],
                    library.false(),
                )
            )
        ],
    )
    # `check_assignable`'s `literal`: an integer literal's value; a u64 beyond i64 holds no value here, which
    # decides every destination the same as the value would (only u64 holds it, `numeric_assignable` agrees)
    library.func(
        "int_literal",
        "expr",
        ("opt", "long"),
        lambda: [
            library.ret(
                library.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        *[
                            (
                                tag,
                                library.some("long", module_builder.as_(builder.use("v"), module_builder.types_long())),
                            )
                            for tag in ["lit_i16", "lit_i32", "lit_any_int", "lit_i64", "lit_u32"]
                        ],
                        (
                            "lit_u64",
                            library.cond(
                                library.lt(builder.use("v"), library.long(0)),
                                library.none("long"),
                                library.some("long", builder.use("v")),
                            ),
                        ),
                    ],
                    library.none("long"),
                )
            )
        ],
    )

    def zero_of(spec):
        return module_builder.as_(builder.number(0), library.type_lowered(spec))

    library.func(
        "nonzero_literal",
        "expr",
        "bool",
        lambda: [
            library.ret(
                library.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        *[
                            (tag, library.not_(library.eq(builder.use("v"), zero_of(spec))))
                            for tag, spec in [
                                ("lit_any_int", "long"),
                                ("lit_i64", "long"),
                                ("lit_i32", "int"),
                                ("lit_i16", "short"),
                                ("lit_u32", "uint"),
                                ("lit_u64", "long"),
                                ("lit_any_float", "double"),
                                ("lit_f64", "double"),
                                ("lit_f32", "float"),
                            ]
                        ],
                        ("lit_any_decimal", library.call("decimal_nonzero", builder.use("v"))),
                    ],
                    library.false(),
                )
            )
        ],
    )

    # `v.parse::<f64>().map(|v| v != 0.).unwrap_or(false)`: Rust's float grammar (sign, `inf`/`infinity`/`nan`, or
    # digits with an optional point and exponent); zero when every digit is, or when it underflows (below half the
    # smallest subnormal)
    half = half_min_subnormal_digits()

    def character_code(character):
        return library.int_(ord(character))

    def byte_at(i):
        return byte_to_int(library.get(builder.use("bs"), i))

    def is_digit(byte):
        return library.and_(
            library.not_(library.lt(byte, character_code("0"))), library.not_(library.lt(character_code("9"), byte))
        )

    def has_more():
        return library.lt(library.cv("i"), builder.use("n"))

    def advance():
        return library.cset("i", library.add(library.cv("i"), library.int_(1)))

    def scan_digits(int_part):
        label = library.label("digits")
        return builder.module_builder.labeled(
            label,
            builder.module_builder.loop(
                builder.sequence(
                    library.if_(library.not_(has_more()), builder.module_builder.return_label(label)),
                    builder.let("c", byte_at(library.cv("i"))),
                    library.if_(library.not_(is_digit(builder.use("c"))), builder.module_builder.return_label(label)),
                    library.cset("any_digit", library.true()),
                    *(
                        [library.cset("int_len", library.add(library.cv("int_len"), library.int_(1)))]
                        if int_part
                        else []
                    ),
                    library.push(builder.use("digits"), library.sub(builder.use("c"), character_code("0"))),
                    advance(),
                )
            ),
        )

    library.func(
        "decimal_nonzero",
        "str",
        "bool",
        lambda: [
            builder.let("bs", builder.call(module_builder.eval_str_utf8(), builder.use("arg"))),
            builder.let("n", library.len_(builder.use("bs"))),
            library.cell("i", library.int_(0)),
            library.if_(
                library.and_(
                    has_more(),
                    library.or_(
                        library.eq(byte_at(library.cv("i")), character_code("+")),
                        library.eq(byte_at(library.cv("i")), character_code("-")),
                    ),
                ),
                advance(),
            ),
            builder.let("rest", library.call("utf8_slice", builder.tuple(builder.use("bs"), library.cv("i")))),
            library.if_(
                library.or_(
                    *[
                        library.call(
                            "string_ascii_case_insensitive_equal", builder.tuple(builder.use("rest"), library.s(word))
                        )
                        for word in ["inf", "infinity", "nan"]
                    ]
                ),
                library.ret(library.true()),
            ),
            builder.let("digits", library.new_list("int")),
            library.cell("int_len", library.int_(0)),
            library.cell("any_digit", library.false()),
            scan_digits(True),
            library.if_(
                library.and_(has_more(), library.eq(byte_at(library.cv("i")), character_code("."))),
                advance(),
                scan_digits(False),
            ),
            library.if_(library.not_(library.cv("any_digit")), library.ret(library.false())),
            library.cell("exp", library.long(0)),
            library.if_(
                library.and_(
                    has_more(),
                    library.or_(
                        library.eq(byte_at(library.cv("i")), character_code("e")),
                        library.eq(byte_at(library.cv("i")), character_code("E")),
                    ),
                ),
                advance(),
                library.cell("neg", library.false()),
                library.if_(
                    library.and_(
                        has_more(),
                        library.or_(
                            library.eq(byte_at(library.cv("i")), character_code("+")),
                            library.eq(byte_at(library.cv("i")), character_code("-")),
                        ),
                    ),
                    library.cset("neg", library.eq(byte_at(library.cv("i")), character_code("-"))),
                    advance(),
                ),
                library.cell("exp_digit", library.false()),
                builder.module_builder.labeled(
                    "ed",
                    builder.module_builder.loop(
                        builder.sequence(
                            library.if_(library.not_(has_more()), builder.module_builder.return_label("ed")),
                            builder.let("c", byte_at(library.cv("i"))),
                            library.if_(
                                library.not_(is_digit(builder.use("c"))), builder.module_builder.return_label("ed")
                            ),
                            library.cset("exp_digit", library.true()),
                            # saturates: beyond any exponent that matters
                            library.if_(
                                library.lt(library.cv("exp"), library.long(1000000000)),
                                library.cset(
                                    "exp",
                                    library.add(
                                        module_builder.operator_mul(library.cv("exp"), library.long(10)),
                                        module_builder.as_(
                                            library.sub(builder.use("c"), character_code("0")),
                                            module_builder.types_long(),
                                        ),
                                    ),
                                ),
                            ),
                            advance(),
                        )
                    ),
                ),
                library.if_(library.not_(library.cv("exp_digit")), library.ret(library.false())),
                library.if_(library.cv("neg"), library.cset("exp", library.sub(library.long(0), library.cv("exp")))),
            ),
            library.if_(has_more(), library.ret(library.false())),
            # the first nonzero digit and its power of ten
            library.cell("first", library.int_(-1)),
            builder.module_builder.labeled(
                "fz",
                library.range_(
                    library.len_(builder.use("digits")),
                    "j",
                    library.if_(
                        library.not_(library.eq(library.get(builder.use("digits"), builder.use("j")), library.int_(0))),
                        library.cset("first", builder.use("j")),
                        builder.module_builder.return_label("fz"),
                    ),
                ),
            ),
            library.if_(library.lt(library.cv("first"), library.int_(0)), library.ret(library.false())),
            builder.let(
                "k",
                library.add(
                    module_builder.as_(
                        library.sub(library.sub(library.cv("int_len"), library.int_(1)), library.cv("first")),
                        module_builder.types_long(),
                    ),
                    library.cv("exp"),
                ),
            ),
            library.if_(library.lt(library.long(-324), builder.use("k")), library.ret(library.true())),
            library.if_(library.lt(builder.use("k"), library.long(-324)), library.ret(library.false())),
            # at 10^-324: nonzero when the digits exceed 2^-1075's
            builder.let("half", builder.call(module_builder.eval_str_utf8(), library.s(half))),
            library.range_(
                library.len_(builder.use("half")),
                "h",
                builder.let(
                    "hd",
                    library.sub(byte_to_int(library.get(builder.use("half"), builder.use("h"))), character_code("0")),
                ),
                builder.let("di", library.add(library.cv("first"), builder.use("h"))),
                builder.let(
                    "dd",
                    library.cond(
                        library.lt(builder.use("di"), library.len_(builder.use("digits"))),
                        library.get(builder.use("digits"), builder.use("di")),
                        library.int_(0),
                    ),
                ),
                library.if_(library.lt(builder.use("hd"), builder.use("dd")), library.ret(library.true())),
                library.if_(library.lt(builder.use("dd"), builder.use("hd")), library.ret(library.false())),
            ),
            # equal so far: greater when any further digit is nonzero
            library.range_(
                library.len_(builder.use("digits")),
                "q",
                library.if_(
                    library.and_(
                        library.not_(
                            library.lt(
                                builder.use("q"), library.add(library.cv("first"), library.len_(builder.use("half")))
                            )
                        ),
                        library.not_(library.eq(library.get(builder.use("digits"), builder.use("q")), library.int_(0))),
                    ),
                    library.ret(library.true()),
                ),
            ),
            library.ret(library.false()),
        ],
    )
    # the text of the bytes from `start`
    library.func(
        "utf8_slice",
        ("tup", ("list", "byte"), "int"),
        "str",
        lambda: [
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.range_(
                library.sub(library.len_(library.a(0)), library.a(1)),
                "i",
                library.push(
                    builder.use("out"), library.get(library.a(0), library.add(library.a(1), builder.use("i")))
                ),
            ),
            library.ret(library.call("utf8", builder.use("out"))),
        ],
    )

    # `check_assignable` over a built expression and its source
    library.func(
        "check_assignable_expr",
        ("tup", "errs", ("list", "str"), "type", ("list", "binding_type"), ("opt", "expr")),
        None,
        lambda: [
            builder.match_of(
                library.call("assert_scalar", builder.tuple(library.a(0), library.a(1), library.a(3))),
                "r",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.call(
                        "check_assignable",
                        builder.tuple(
                            library.a(0),
                            library.a(1),
                            library.a(2),
                            builder.use("r"),
                            library.match(
                                library.a(4),
                                "s",
                                [("some", library.call("is_computed", builder.use("s"))), ("none", library.false())],
                            ),
                            library.match(
                                library.a(4),
                                "s",
                                [
                                    ("some", library.call("int_literal", builder.use("s"))),
                                    ("none", library.none("long")),
                                ],
                            ),
                            library.match(
                                library.a(4),
                                "s",
                                [("some", library.call("is_sql_literal", builder.use("s"))), ("none", library.false())],
                            ),
                        ),
                    ),
                ),
            )
        ],
    )
    library.func(
        "check_limit_arg",
        ("tup", "query_context", ("list", "str"), "expr"),
        None,
        lambda: [
            library.if_(
                library.not_(
                    library.is_tag(
                        view(library.a(2)),
                        ["param", "lit_any_int", "lit_i16", "lit_i32", "lit_i64", "lit_u32", "lit_u64"],
                    )
                ),
                context_error(
                    library,
                    library.a(0),
                    library.a(1),
                    "MariaDB only accepts integer literals or parameters in `limit` and `offset`",
                ),
            )
        ],
    )
    library.func(
        "check_limit_type",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type")),
        None,
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar", builder.tuple(library.m(library.a(0), "errs"), library.a(1), library.a(2))
                ),
                "t",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.if_(
                        library.or_(
                            library.not_(library.is_tag(primitive(library, builder.use("t")), INTEGERS)),
                            builder.field(builder.use("t"), "opt"),
                        ),
                        context_error(
                            library,
                            library.a(0),
                            library.a(1),
                            "Limits must be non-optional integers, but the expression has type ",
                            library.call("type_debug", builder.use("t")),
                        ),
                    ),
                ),
            )
        ],
    )


# ---- literal text


def declare_literals(library):
    builder, module_builder = library.builder, library.module_builder

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    library.func(
        "string_has_byte",
        ("tup", "str", "int"),
        "bool",
        lambda: [
            library.each(
                builder.call(module_builder.eval_str_utf8(), library.a(0)),
                "b",
                library.if_(library.eq(byte_to_int(builder.use("b")), library.a(1)), library.ret(library.true())),
            ),
            library.ret(library.false()),
        ],
    )
    digits = "0123456789abcdef"
    # `hex::encode` of a string's UTF-8 bytes
    library.func(
        "string_hex",
        "str",
        "str",
        lambda: [
            builder.let("hex", builder.call(module_builder.eval_str_utf8(), builder.string(digits))),
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.each(
                builder.call(module_builder.eval_str_utf8(), builder.use("arg")),
                "x",
                builder.let("x0", byte_to_int(builder.use("x"))),
                builder.let(
                    "xi",
                    library.cond(
                        library.lt(builder.use("x0"), library.int_(0)),
                        library.add(builder.use("x0"), library.int_(256)),
                        builder.use("x0"),
                    ),
                ),
                library.push(
                    builder.use("out"),
                    library.get(builder.use("hex"), module_builder.operator_div(builder.use("xi"), library.int_(16))),
                ),
                library.push(
                    builder.use("out"),
                    library.get(builder.use("hex"), module_builder.operator_mod(builder.use("xi"), library.int_(16))),
                ),
            ),
            library.ret(library.call("utf8", builder.use("out"))),
        ],
    )
    # A string literal's SQL (the crate's `Expr::LitString` build).
    library.func(
        "lit_string_sql",
        ("tup", "errs", ("list", "str"), "str"),
        "str",
        lambda: [
            library.if_(
                library.call("string_has_byte", builder.tuple(library.a(2), library.int_(ord(MARKER)))),
                error(library, library.a(0), library.a(1), "String literals can't contain the character \\u{1}"),
            ),
            library.if_(
                library.call("string_has_byte", builder.tuple(library.a(2), library.int_(ord("\\")))),
                library.ret(library.cat("_utf8mb4 x'", library.call("string_hex", library.a(2)), "'")),
            ),
            library.ret(
                library.cat(
                    "'",
                    library.call("string_replace", builder.tuple(library.a(2), library.s("'"), library.s("''"))),
                    "'",
                )
            ),
        ],
    )
    # `u64` text of a long's bits
    library.func(
        "u64_text",
        "long",
        "str",
        lambda: [
            library.if_(
                library.not_(library.lt(builder.use("arg"), library.long(0))),
                library.ret(library.to_s(builder.use("arg"))),
            ),
            # bits + 2^64 = (arg - i64::MIN) + 2^63
            builder.let("a", library.sub(builder.use("arg"), big_long(library, -(1 << 63)))),
            library.cell(
                "q",
                library.add(
                    module_builder.operator_div(builder.use("a"), library.long(10)), big_long(library, (1 << 63) // 10)
                ),
            ),
            library.cell(
                "r",
                library.add(
                    module_builder.operator_mod(builder.use("a"), library.long(10)), library.long((1 << 63) % 10)
                ),
            ),
            library.if_(
                library.not_(library.lt(library.cv("r"), library.long(10))),
                library.cset("q", library.add(library.cv("q"), library.long(1))),
                library.cset("r", library.sub(library.cv("r"), library.long(10))),
            ),
            library.ret(library.cat(library.to_s(library.cv("q")), library.to_s(library.cv("r")))),
        ],
    )

    def pad(value, width):
        return library.call("pad_long", builder.tuple(value, library.int_(width)))

    # chrono's `%Y-%m-%d %H:%M:%S%.6f` of a naive time in microseconds since the epoch
    library.func(
        "datetime_microseconds_text",
        "long",
        "str",
        lambda: [
            builder.let("q", module_builder.operator_div(builder.use("arg"), library.long(1000))),
            builder.let(
                "ms",
                library.cond(
                    library.and_(
                        library.lt(builder.use("arg"), library.long(0)),
                        library.not_(
                            library.eq(
                                module_builder.operator_mul(builder.use("q"), library.long(1000)), builder.use("arg")
                            )
                        ),
                    ),
                    library.sub(builder.use("q"), library.long(1)),
                    builder.use("q"),
                ),
            ),
            builder.let(
                "sub",
                library.sub(builder.use("arg"), module_builder.operator_mul(builder.use("ms"), library.long(1000))),
            ),
            builder.let("c", library.call("civil_of_milliseconds", builder.use("ms"))),
            library.ret(
                library.cat(
                    pad(builder.field(builder.use("c"), "year"), 4),
                    "-",
                    pad(builder.field(builder.use("c"), "month"), 2),
                    "-",
                    pad(builder.field(builder.use("c"), "day"), 2),
                    " ",
                    pad(builder.field(builder.use("c"), "hour"), 2),
                    ":",
                    pad(builder.field(builder.use("c"), "minute"), 2),
                    ":",
                    pad(builder.field(builder.use("c"), "second"), 2),
                    ".",
                    pad(
                        library.add(
                            module_builder.operator_mul(
                                builder.field(builder.use("c"), "millisecond"), library.long(1000)
                            ),
                            builder.use("sub"),
                        ),
                        6,
                    ),
                )
            ),
        ],
    )


# ---- building


def declare_build(library):
    builder, module_builder = library.builder, library.module_builder
    context, path, scope = library.a(0), library.a(1), library.a(2)

    def build(build_context, build_path, build_scope, expr):
        return library.call("expr_build", builder.tuple(build_context, build_path, build_scope, expr))

    def sub(name, expr, *segments):
        """`let name = build(expr)` under the path segments `segments` (cat parts)."""
        return builder.let(name, build(context, path_push(library, path, *segments), scope, expr))

    def return_one(tag, sql, optional=None):
        return library.ret(built(library, one_binding_type(library, simple(library, tag, optional)), sql))

    def return_tokens(types, tokens):
        return library.ret(built(library, types, text(library, tokens)))

    def float_check(payload):
        return library.if_(
            library.not_(
                library.eq(builder.field(library.call("float_digits", library.to_s(payload)), "special"), library.s(""))
            ),
            context_error(
                library,
                context,
                path,
                "MariaDB doesn't have NaN or infinite floats, but got ",
                library.call("float_display", library.to_s(payload)),
            ),
        )

    def lit_case(tag):
        payload = builder.use("payload")
        if tag == "lit_bool":
            return return_one("bool", library.cond(payload, library.s("true"), library.s("false")))
        if tag == "lit_any_int":
            fits = library.and_(
                library.not_(library.lt(payload, library.long(-(1 << 31)))), library.lt(payload, library.long(1 << 31))
            )
            return library.ret(
                built(
                    library,
                    one_binding_type(
                        library,
                        simple_of(
                            library,
                            library.cond(
                                library.and_(library.lt(payload, library.long(0)), fits),
                                library.variant("type_prim", "i32"),
                                library.cond(
                                    fits, library.variant("type_prim", "any_int"), library.variant("type_prim", "i64")
                                ),
                            ),
                            library.false(),
                        ),
                    ),
                    library.to_s(payload),
                )
            )
        if tag == "lit_any_decimal":
            return return_one("any_decimal", payload)
        if tag == "lit_any_float":
            return builder.sequence(
                float_check(payload), return_one("any_float", library.call("float_exp", library.to_s(payload)))
            )
        if tag in ("lit_i16", "lit_i32", "lit_i64", "lit_u32"):
            return return_one(tag[4:], library.to_s(payload))
        if tag == "lit_u64":
            return return_one("u64", library.call("u64_text", payload))
        if tag == "lit_f32":
            return builder.sequence(
                float_check(payload),
                return_one("f32", library.cat("cast(", library.call("float_exp", library.to_s(payload)), " as float)")),
            )
        if tag == "lit_f64":
            return builder.sequence(
                float_check(payload), return_one("f64", library.call("float_exp", library.to_s(payload)))
            )
        if tag == "lit_string":
            return return_one(
                "string", library.call("lit_string_sql", builder.tuple(library.m(context, "errs"), path, payload))
            )
        if tag == "lit_bytes":
            return return_one("bytes", library.cat("x'", library.call("bytes_hex", payload), "'"))
        if tag == "lit_datetime":
            return return_one(
                "datetime", library.cat("timestamp '", library.call("datetime_microseconds_text", payload), "'")
            )
        if tag in ("lit_date", "lit_time", "lit_timestamp"):
            keyword, primitive_tag = {
                "lit_date": ("date", "any_date"),
                "lit_time": ("time", "any_time"),
                "lit_timestamp": ("timestamp", "any_datetime"),
            }[tag]
            return builder.sequence(
                builder.let("out", new_tokens(library)),
                tokens_push(library, builder.use("out"), keyword),
                tokens_push(
                    library,
                    builder.use("out"),
                    library.call("lit_string_sql", builder.tuple(library.m(context, "errs"), path, payload)),
                ),
                library.ret(
                    built(
                        library,
                        one_binding_type(library, simple(library, primitive_tag)),
                        text(library, builder.use("out")),
                    )
                ),
            )
        raise ValueError(tag)

    def lit_array_case():
        payload = builder.use("payload")
        return builder.sequence(
            library.if_(
                library.not_(library.is_tag(builder.use("parent"), ["comparison", "in_list"])),
                context_error(
                    library,
                    context,
                    path,
                    "MariaDB doesn't have arrays; lists can only be used with `in` or for comparing rows",
                ),
            ),
            library.if_(
                library.eq(library.len_(payload), library.int_(0)),
                context_error(library, context, path, "MariaDB doesn't allow empty lists"),
            ),
            *row_body(library, context, path, scope, payload),
        )

    def local_binding(name):
        return library.mk("binding", entry("id", name), entry("table_id", library.s("")))

    def marker(*parts):
        return library.cat(MARKER, *parts, MARKER)

    def parameter_case():
        payload = builder.use("payload")
        name = builder.field(payload, "name")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            builder.let("ppath", path_push(library, path, "Param (", name, ")")),
            builder.let("t", builder.field(payload, "type")),
            library.if_(
                builder.call_method(library.g(context, "list_index"), "has", name),
                context_error(
                    library,
                    context,
                    builder.use("ppath"),
                    "Parameter ",
                    name,
                    " is used both as a list and as a single value",
                ),
            ),
            library.ifel(
                builder.call_method(library.g(context, "arg_index"), "has", name),
                [
                    builder.let(
                        "prev_t",
                        library.get(
                            builder.field(
                                library.get(
                                    library.g(context, "args"),
                                    module_builder.as_(
                                        builder.call_method(library.g(context, "arg_index"), "get", name),
                                        module_builder.types_int(),
                                    ),
                                ),
                                "types",
                            ),
                            library.int_(0),
                        ),
                    ),
                    library.if_(
                        library.not_(
                            library.call("type_equal", builder.tuple(builder.use("t"), builder.use("prev_t")))
                        ),
                        context_error(
                            library,
                            context,
                            builder.use("ppath"),
                            "Parameter ",
                            name,
                            " specified with multiple types: ",
                            library.call("type_debug", builder.use("t")),
                            ", ",
                            library.call("type_debug", builder.use("prev_t")),
                        ),
                    ),
                ],
                [
                    builder.call_method(
                        library.g(context, "arg_index"),
                        "put",
                        builder.tuple(
                            name,
                            module_builder.as_(
                                library.len_(library.g(context, "args")), library.type_lowered("int_box")
                            ),
                        ),
                    ),
                    library.push(
                        library.g(context, "args"),
                        library.mk(
                            "argument_declaration",
                            entry("name", name),
                            entry("list", library.false()),
                            entry("types", library.new_list("type", builder.use("t"))),
                        ),
                    ),
                ],
            ),
            builder.let("qi", library.m(context, "push_query_arg", library.variant("query_arg", "single", name))),
            builder.let("mk", marker(library.to_s(builder.use("qi")))),
            library.ifel(
                library.is_tag(primitive(library, builder.use("t")), ["decimal"]),
                [
                    tokens_push(library, builder.use("out"), "cast("),
                    tokens_push(library, builder.use("out"), builder.use("mk")),
                    tokens_push(library, builder.use("out"), "as decimal(65, 30))"),
                ],
                [tokens_push(library, builder.use("out"), builder.use("mk"))],
            ),
            return_tokens(
                library.new_list(
                    "binding_type",
                    library.mk("binding_type", entry("binding", local_binding(name)), entry("type", builder.use("t"))),
                ),
                builder.use("out"),
            ),
        )

    def parameter_list_case():
        payload = builder.use("payload")
        name = builder.field(payload, "name")
        types = builder.field(payload, "types")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            builder.let("ppath", path_push(library, path, "Param list (", name, ")")),
            library.if_(
                library.not_(library.is_tag(builder.use("parent"), ["in_list"])),
                context_error(
                    library,
                    context,
                    builder.use("ppath"),
                    "List parameters can only be used as the list in `in (...)` or `not in (...)`",
                ),
            ),
            library.if_(
                library.not_(
                    library.call("list_param_values", builder.tuple(context, builder.use("ppath"), name, types))
                ),
                library.ret(empty_built(library)),
            ),
            builder.let("width", library.len_(types)),
            builder.let("tpl", library.call("list_param_templates", types)),
            builder.let(
                "template",
                library.cond(
                    library.eq(builder.use("width"), library.int_(1)),
                    library.join(builder.use("tpl"), ""),
                    library.cat("(", library.join(builder.use("tpl"), ", "), ")"),
                ),
            ),
            builder.let(
                "qi",
                library.m(
                    context,
                    "push_query_arg",
                    library.variant(
                        "query_arg",
                        "list",
                        library.mk(
                            "query_arg_list",
                            entry("name", name),
                            entry("template", builder.use("template")),
                            entry("width", builder.use("width")),
                        ),
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), marker("L", library.to_s(builder.use("qi")))),
            builder.let("rt", library.new_list("binding_type")),
            library.each(
                types,
                "pt",
                library.push(
                    builder.use("rt"),
                    library.mk("binding_type", entry("binding", local_binding(name)), entry("type", builder.use("pt"))),
                ),
            ),
            return_tokens(builder.use("rt"), builder.use("out")),
        )

    def field_ref_debug(field_reference):
        return library.cat(
            "FieldRef { field_id: ",
            quoted(library, builder.field(field_reference, "field_id")),
            ", table_id: ",
            quoted(library, builder.field(field_reference, "table_id")),
            " }",
        )

    def field_case():
        payload = builder.use("payload")
        field_id = builder.field(payload, "field_id")
        table_id = builder.field(payload, "table_id")

        def collect(scope):
            return library.each(
                library.g(scope, "entries"),
                "se",
                library.if_(
                    library.eq(builder.field(builder.use("se"), "binding", "id"), field_id),
                    library.push(builder.use("found_list"), builder.field(builder.use("se"), "type")),
                ),
            )

        return builder.sequence(
            builder.let("name", library.mk("binding", entry("id", field_id), entry("table_id", table_id))),
            library.cell("found", library.call("scope_get", builder.tuple(scope, builder.use("name")))),
            library.if_(
                library.not_(library.is_some(library.cv("found"))),
                builder.module_builder.labeled(
                    "os",
                    outer_scopes_reversed(
                        library,
                        context,
                        "osc",
                        builder.match_of(
                            library.call("scope_get", builder.tuple(builder.use("osc"), builder.use("name"))),
                            "ot",
                            None,
                            (
                                "some",
                                builder.sequence(
                                    library.cset("found", library.some("type", builder.use("ot"))),
                                    builder.module_builder.return_label("os"),
                                ),
                            ),
                            ("none", builder.sequence()),
                        ),
                    ),
                ),
            ),
            builder.let(
                "t",
                library.match(
                    library.cv("found"),
                    "ft",
                    [
                        ("some", builder.use("ft")),
                        (
                            "none",
                            library.block_value(
                                library.if_(
                                    library.not_(library.eq(table_id, library.s(""))),
                                    builder.let("avail", library.new_list("str")),
                                    library.each(
                                        library.g(scope, "entries"),
                                        "se",
                                        library.push(
                                            builder.use("avail"),
                                            library.call("binding_text", builder.field(builder.use("se"), "binding")),
                                        ),
                                    ),
                                    builder.let("sorted", library.call("strings_sorted", builder.use("avail"))),
                                    builder.let("quoted", library.new_list("str")),
                                    library.each(
                                        builder.use("sorted"),
                                        "sx",
                                        library.push(builder.use("quoted"), quoted(library, builder.use("sx"))),
                                    ),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Expression references ",
                                        field_ref_debug(payload),
                                        " but this field isn't available here (available fields: [",
                                        library.join(builder.use("quoted"), ", "),
                                        "])",
                                    ),
                                    library.ret(empty_built(library)),
                                ),
                                builder.let("found_list", library.new_list("type")),
                                collect(scope),
                                library.if_(
                                    library.eq(library.len_(builder.use("found_list")), library.int_(0)),
                                    builder.module_builder.labeled(
                                        "os2",
                                        outer_scopes_reversed(
                                            library,
                                            context,
                                            "osc2",
                                            collect(builder.use("osc2")),
                                            library.if_(
                                                library.lt(library.int_(0), library.len_(builder.use("found_list"))),
                                                builder.module_builder.return_label("os2"),
                                            ),
                                        ),
                                    ),
                                ),
                                library.if_(
                                    library.lt(library.int_(1), library.len_(builder.use("found_list"))),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Field ",
                                        quoted(library, field_id),
                                        " is ambiguous (found in multiple tables)",
                                    ),
                                    library.ret(empty_built(library)),
                                ),
                                library.if_(
                                    library.eq(library.len_(builder.use("found_list")), library.int_(0)),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Field ",
                                        quoted(library, field_id),
                                        " not found in any table",
                                    ),
                                    library.ret(empty_built(library)),
                                ),
                                library.get(builder.use("found_list"), library.int_(0)),
                            ),
                        ),
                    ],
                ),
            ),
            builder.let("out", new_tokens(library)),
            library.ifel(
                library.eq(table_id, library.s("")),
                [tokens_push_identifier(library, builder.use("out"), field_id)],
                [
                    builder.let("aliases", library.g(context, "table_aliases")),
                    builder.let("aliased", builder.call_method(builder.use("aliases"), "has", table_id)),
                    builder.let(
                        "real_table",
                        library.cond(
                            builder.use("aliased"),
                            builder.call_method(builder.use("aliases"), "get", table_id),
                            table_id,
                        ),
                    ),
                    library.ifel(
                        builder.call_method(library.g(context, "tables"), "has", builder.use("real_table")),
                        [
                            builder.let(
                                "info",
                                builder.call_method(library.g(context, "tables"), "get", builder.use("real_table")),
                            ),
                            tokens_push_identifier(
                                library,
                                builder.use("out"),
                                library.cond(
                                    builder.use("aliased"), table_id, library.g(builder.use("info"), "sql_name")
                                ),
                            ),
                            tokens_push(library, builder.use("out"), "."),
                            tokens_push_identifier(
                                library,
                                builder.use("out"),
                                library.match(
                                    library.call("table_info_field", builder.tuple(builder.use("info"), field_id)),
                                    "fi",
                                    [("some", builder.field(builder.use("fi"), "sql_name")), ("none", field_id)],
                                ),
                            ),
                        ],
                        [
                            tokens_push_identifier(library, builder.use("out"), table_id),
                            tokens_push(library, builder.use("out"), "."),
                            tokens_push_identifier(library, builder.use("out"), field_id),
                        ],
                    ),
                ],
            ),
            return_tokens(
                library.new_list(
                    "binding_type",
                    library.mk("binding_type", entry("binding", builder.use("name")), entry("type", builder.use("t"))),
                ),
                builder.use("out"),
            ),
        )

    def wrapped_sql(expr, expr_built):
        """`expr_built`'s SQL, parenthesized when the source `expr` is a binary operation."""
        return library.cond(
            library.is_tag(library.g(expr, "view"), ["bin_op", "bin_op_chain"]),
            library.cat("( ", builder.field(expr_built, "sql"), " )"),
            builder.field(expr_built, "sql"),
        )

    def chain_case():
        payload = builder.use("payload")
        operator = builder.field(payload, "op")
        return builder.sequence(
            library.if_(
                library.not_(library.is_tag(operator, ["and", "or", "xor"])),
                context_error(
                    library,
                    context,
                    path,
                    "Operator chains are only supported for and/or/xor, not ",
                    library.call("bin_op_debug", operator),
                ),
                library.ret(empty_built(library)),
            ),
            builder.let(
                "token",
                library.match(operator, "_", [(tag, library.s(tag)) for tag in ["and", "or", "xor"]], library.s("")),
            ),
            *chain_body(library, context, path, scope, payload, simple, wrapped_sql),
        )

    def prefix_case():
        payload = builder.use("payload")
        operator = builder.field(payload, "op")
        negated = {"any_int": "i32", "f32": "f64"}
        for tag in ["bool", "i8", "i16", "i32", "u8", "u16", "u32", "u64"]:
            negated[tag] = "i64"

        def numeric_check(what):
            return library.if_(
                library.and_(
                    library.not_(library.is_some(library.call("numeric_class", primitive(library, builder.use("x"))))),
                    library.not_(library.is_tag(primitive(library, builder.use("x")), ["any_null"])),
                ),
                context_error(library, context, path, what, primitive_debug(library, builder.use("x"))),
            )

        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("rb", builder.field(payload, "right"), "Prefix op"),
            builder.let("rt", builder.field(builder.use("rb"), "type")),
            library.cell("res_t", builder.use("rt")),
            builder.match_of(
                operator,
                "_",
                None,
                (
                    "not",
                    builder.sequence(
                        library.call("check_bool", builder.tuple(context, path, builder.use("rt"))),
                        library.cset(
                            "res_t",
                            map_binding_types(
                                library,
                                builder.use("rt"),
                                lambda binding_type: binding_type_retype(
                                    library,
                                    binding_type,
                                    with_prim(library, builder.field(binding_type, "type"), "bool"),
                                ),
                            ),
                        ),
                    ),
                ),
                (
                    "bitwise_not",
                    builder.sequence(
                        builder.let("nt", library.new_list("binding_type")),
                        library.each(
                            builder.use("rt"),
                            "xb",
                            builder.let("x", builder.field(builder.use("xb"), "type")),
                            numeric_check("`~` needs a number, but got "),
                            library.push(
                                builder.use("nt"),
                                binding_type_retype(
                                    library, builder.use("xb"), with_prim(library, builder.use("x"), "u64")
                                ),
                            ),
                        ),
                        library.cset("res_t", builder.use("nt")),
                    ),
                ),
                (
                    "minus",
                    builder.sequence(
                        builder.let("nt", library.new_list("binding_type")),
                        library.each(
                            builder.use("rt"),
                            "xb",
                            builder.let("x", builder.field(builder.use("xb"), "type")),
                            numeric_check("Negation needs a number, but got "),
                            library.push(
                                builder.use("nt"),
                                binding_type_retype(
                                    library,
                                    builder.use("xb"),
                                    library.match(
                                        primitive(library, builder.use("x")),
                                        "_",
                                        [
                                            (tag, with_prim(library, builder.use("x"), negated_tag))
                                            for tag, negated_tag in negated.items()
                                        ],
                                        builder.use("x"),
                                    ),
                                ),
                            ),
                        ),
                        library.cset("res_t", builder.use("nt")),
                    ),
                ),
            ),
            tokens_push(
                library,
                builder.use("out"),
                library.match(operator, "_", [(tag, library.s(token)) for tag, token in PREFIX_OPERATORS]),
            ),
            tokens_push(library, builder.use("out"), wrapped_sql(builder.field(payload, "right"), builder.use("rb"))),
            return_tokens(library.cv("res_t"), builder.use("out")),
        )

    def call_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), library.cat(builder.field(payload, "func"), "(")),
            library.if_(builder.field(payload, "distinct"), tokens_push(library, builder.use("out"), "distinct")),
            builder.let(
                "date_fn",
                library.or_(
                    *[
                        library.eq(builder.field(payload, "func"), library.s(function_name))
                        for function_name in ["date_add", "date_sub", "adddate", "subdate"]
                    ]
                ),
            ),
            builder.let("arg_types", library.new_list(("list", "binding_type"))),
            library.cell("i", library.int_(0)),
            library.each(
                builder.field(payload, "args"),
                "ca",
                library.if_(
                    library.lt(library.int_(0), library.cv("i")), tokens_push(library, builder.use("out"), ",")
                ),
                library.if_(
                    library.and_(library.eq(library.cv("i"), library.int_(1)), builder.use("date_fn")),
                    library.m(context, "set_parent", library.variant("parent", "interval")),
                ),
                builder.let(
                    "cb",
                    build(
                        context,
                        path_push(library, path, "Call arg ", library.to_s(library.cv("i"))),
                        scope,
                        builder.use("ca"),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
                library.push(builder.use("arg_types"), builder.field(builder.use("cb"), "type")),
                library.cset("i", library.add(library.cv("i"), library.int_(1))),
            ),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                builder.call(
                    builder.field(library.type_lowered("compute_type"), "compute"),
                    builder.tuple(builder.field(payload, "compute_type"), context, path, builder.use("arg_types")),
                ),
                builder.use("out"),
            ),
        )

    def window_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("wb", builder.field(payload, "expr"), "Window expr"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("wb"), "sql")),
            tokens_push(library, builder.use("out"), "over"),
            builder.match_of(
                builder.field(payload, "over"),
                "ov",
                None,
                ("named", tokens_push_identifier(library, builder.use("out"), builder.use("ov"))),
                (
                    "spec",
                    builder.sequence(
                        tokens_push(library, builder.use("out"), "("),
                        tokens_push(
                            library,
                            builder.use("out"),
                            library.call(
                                "window_spec_build",
                                builder.tuple(context, path_push(library, path, "Over"), scope, builder.use("ov")),
                            ),
                        ),
                        tokens_push(library, builder.use("out"), ")"),
                    ),
                ),
            ),
            return_tokens(builder.field(builder.use("wb"), "type"), builder.use("out")),
        )

    def subselect(segment):
        return [
            library.m(context, "push_outer", library.call("scope_clone", scope)),
            builder.let(
                "sb",
                library.call(
                    "select_build",
                    builder.tuple(
                        builder.use("payload"),
                        context,
                        path_push(library, path, segment),
                        library.variant("res_count", "many"),
                    ),
                ),
            ),
            library.m(context, "pop_outer"),
        ]

    def select_case():
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "("),
            builder.let("in_set_op", library.is_tag(builder.use("parent"), ["in_list"])),
            *subselect("Subselect"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("sb"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                library.cond(
                    builder.use("in_set_op"),
                    builder.field(builder.use("sb"), "type"),
                    map_binding_types(
                        library,
                        builder.field(builder.use("sb"), "type"),
                        lambda binding_type: binding_type_retype(
                            library,
                            binding_type,
                            with_optional(library, builder.field(binding_type, "type"), library.true()),
                        ),
                    ),
                ),
                builder.use("out"),
            ),
        )

    def exists_case():
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "exists ("),
            *subselect("Exists"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("sb"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(one_binding_type(library, simple(library, "bool")), builder.use("out")),
        )

    temporal_datetime_tags = [tag for tag in PRIMITIVES if TEMPORAL.get(tag) in ("datetime", "time")]
    temporal_any = [tag for tag in PRIMITIVES if tag in TEMPORAL]

    def cast_case():
        payload = builder.use("payload")
        cast_type = builder.field(payload, "type")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("cb", builder.field(payload, "e"), "Cast"),
            builder.let(
                "max_args",
                library.cond(
                    library.is_tag(primitive(library, cast_type), ["any_decimal", "decimal"]),
                    library.int_(2),
                    library.cond(
                        library.is_tag(primitive(library, cast_type), ["string", "bytes"] + temporal_datetime_tags),
                        library.int_(1),
                        library.int_(0),
                    ),
                ),
            ),
            library.if_(
                library.lt(builder.use("max_args"), library.len_(builder.field(payload, "type_args"))),
                context_error(
                    library,
                    context,
                    path,
                    "Cast to ",
                    primitive_debug(library, cast_type),
                    " takes at most ",
                    library.to_s(builder.use("max_args")),
                    " arguments but got ",
                    library.to_s(library.len_(builder.field(payload, "type_args"))),
                ),
            ),
            library.if_(
                library.and_(
                    library.is_tag(primitive(library, cast_type), ["any_decimal", "decimal"]),
                    library.eq(library.len_(builder.field(payload, "type_args")), library.int_(0)),
                ),
                context_error(
                    library,
                    context,
                    path,
                    "Cast to decimal needs a precision (and usually a scale), since MariaDB's default `decimal(10,0)` "
                    "rounds to an integer",
                ),
            ),
            builder.let(
                "got",
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.m(context, "errs"),
                        path_push(library, path, "Cast"),
                        builder.field(builder.use("cb"), "type"),
                    ),
                ),
            ),
            library.if_(
                library.is_tag(primitive(library, cast_type), ["bool", "i8", "i16", "i32", "u8", "u16", "u32"]),
                context_error(
                    library,
                    context,
                    path,
                    "MariaDB can't cast to ",
                    primitive_debug(library, cast_type),
                    ", integer casts (`signed`, `unsigned`) produce 64-bit integers",
                ),
            ),
            tokens_push(library, builder.use("out"), "cast("),
            tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            tokens_push(library, builder.use("out"), "as"),
            tokens_push(library, builder.use("out"), library.call("to_sql_cast_type", primitive(library, cast_type))),
            library.if_(
                library.lt(library.int_(0), library.len_(builder.field(payload, "type_args"))),
                tokens_push(library, builder.use("out"), "("),
                library.cell("ai", library.int_(0)),
                library.each(
                    builder.field(payload, "type_args"),
                    "ta",
                    library.if_(
                        library.lt(library.int_(0), library.cv("ai")), tokens_push(library, builder.use("out"), ",")
                    ),
                    tokens_push(library, builder.use("out"), library.to_s(builder.use("ta"))),
                    library.cset("ai", library.add(library.cv("ai"), library.int_(1))),
                ),
                tokens_push(library, builder.use("out"), ")"),
            ),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                one_binding_type(
                    library,
                    with_optional(
                        library,
                        cast_type,
                        library.or_(
                            builder.field(cast_type, "opt"),
                            library.match(
                                builder.use("got"),
                                "g",
                                [("some", builder.field(builder.use("g"), "opt")), ("none", library.false())],
                            ),
                            library.is_tag(primitive(library, cast_type), temporal_any),
                        ),
                    ),
                ),
                builder.use("out"),
            ),
        )

    library.order_list_into = partial(order_list, library, context, path, scope)

    def group_concat_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "group_concat("),
            library.cell("binary", library.false()),
            library.if_(builder.field(payload, "distinct"), tokens_push(library, builder.use("out"), "distinct")),
            library.cell("i", library.int_(0)),
            library.each(
                builder.field(payload, "args"),
                "ga",
                library.if_(
                    library.lt(library.int_(0), library.cv("i")), tokens_push(library, builder.use("out"), ",")
                ),
                builder.let("gpath", path_push(library, path, "Arg ", library.to_s(library.cv("i")))),
                builder.let("gb", build(context, builder.use("gpath"), scope, builder.use("ga"))),
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.m(context, "errs"), builder.use("gpath"), builder.field(builder.use("gb"), "type")
                        ),
                    ),
                    "gt",
                    None,
                    (
                        "some",
                        library.cset(
                            "binary",
                            library.or_(
                                library.cv("binary"), library.is_tag(primitive(library, builder.use("gt")), ["bytes"])
                            ),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("gb"), "sql")),
                library.cset("i", library.add(library.cv("i"), library.int_(1))),
            ),
            library.if_(
                library.lt(library.int_(0), library.len_(builder.field(payload, "order_by"))),
                tokens_push(library, builder.use("out"), "order by"),
                order_list(
                    library, context, path, scope, builder.use("out"), builder.field(payload, "order_by"), "Order by "
                ),
            ),
            builder.match_of(
                builder.field(payload, "separator"),
                "sep",
                builder.sequence(),
                (
                    "some",
                    library.ifel(
                        library.call("string_has_byte", builder.tuple(builder.use("sep"), library.int_(ord("\\")))),
                        [
                            tokens_push(library, builder.use("out"), "separator"),
                            tokens_push(
                                library,
                                builder.use("out"),
                                library.cat("x'", library.call("string_hex", builder.use("sep")), "'"),
                            ),
                        ],
                        [
                            builder.let(
                                "sb",
                                build(
                                    context,
                                    path_push(library, path, "Separator"),
                                    scope,
                                    make_expr(library, "lit_string", builder.use("sep")),
                                ),
                            ),
                            tokens_push(library, builder.use("out"), "separator"),
                            tokens_push(library, builder.use("out"), builder.field(builder.use("sb"), "sql")),
                        ],
                    ),
                ),
            ),
            builder.match_of(
                builder.field(payload, "limit"),
                "lim",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("lpath", path_push(library, path, "Limit")),
                        library.call(
                            "check_limit_arg", builder.tuple(context, builder.use("lpath"), builder.use("lim"))
                        ),
                        builder.let("lb", build(context, builder.use("lpath"), scope, builder.use("lim"))),
                        library.call(
                            "check_limit_type",
                            builder.tuple(context, builder.use("lpath"), builder.field(builder.use("lb"), "type")),
                        ),
                        tokens_push(library, builder.use("out"), "limit"),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("lb"), "sql")),
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.cond(
                            library.cv("binary"),
                            library.variant("type_prim", "bytes"),
                            library.variant("type_prim", "string"),
                        ),
                        library.true(),
                    ),
                ),
                builder.use("out"),
            ),
        )

    def extract_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("xb", builder.field(payload, "e"), "Extract"),
            tokens_push(library, builder.use("out"), "extract("),
            tokens_push(library, builder.use("out"), builder.field(payload, "unit")),
            tokens_push(library, builder.use("out"), "from"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("xb"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                one_binding_type(
                    library, simple(library, "i64", any_optional(library, builder.field(builder.use("xb"), "type")))
                ),
                builder.use("out"),
            ),
        )

    def interval_case():
        payload = builder.use("payload")
        return builder.sequence(
            library.if_(
                library.not_(library.is_tag(builder.use("parent"), ["interval"])),
                context_error(
                    library,
                    context,
                    path,
                    "MariaDB only allows `interval` as the second argument of `date_add`-style functions, or added to "
                    "or subtracted from a date (`x + interval ...`, `interval ... + x`, `x - interval ...`)",
                ),
            ),
            builder.let("out", new_tokens(library)),
            sub("ib", builder.field(payload, "value"), "Interval"),
            tokens_push(library, builder.use("out"), "interval"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("ib"), "sql")),
            tokens_push(library, builder.use("out"), builder.field(payload, "unit")),
            return_tokens(
                one_binding_type(
                    library,
                    simple(library, "any_null", any_optional(library, builder.field(builder.use("ib"), "type"))),
                ),
                builder.use("out"),
            ),
        )

    def trim_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "trim("),
            library.cell("topt", library.false()),
            builder.match_of(
                builder.field(payload, "where"),
                "tw",
                builder.sequence(),
                (
                    "some",
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.match(builder.use("tw"), "_", [(tag, library.s(tag)) for tag in TRIM_WHERES]),
                    ),
                ),
            ),
            builder.match_of(
                builder.field(payload, "what"),
                "what",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        sub("wb", builder.use("what"), "Trim characters"),
                        library.cset(
                            "topt",
                            library.or_(
                                library.cv("topt"), any_optional(library, builder.field(builder.use("wb"), "type"))
                            ),
                        ),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("wb"), "sql")),
                    ),
                ),
            ),
            library.if_(
                library.or_(
                    library.is_some(builder.field(payload, "where")), library.is_some(builder.field(payload, "what"))
                ),
                tokens_push(library, builder.use("out"), "from"),
            ),
            sub("tb", builder.field(payload, "e"), "Trim"),
            library.cset(
                "topt", library.or_(library.cv("topt"), any_optional(library, builder.field(builder.use("tb"), "type")))
            ),
            library.cell("tbin", library.false()),
            library.each(
                builder.field(builder.use("tb"), "type"),
                "x",
                library.if_(
                    library.is_tag(primitive(library, builder.field(builder.use("x"), "type")), ["bytes"]),
                    library.cset("tbin", library.true()),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("tb"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.cond(
                            library.cv("tbin"),
                            library.variant("type_prim", "bytes"),
                            library.variant("type_prim", "string"),
                        ),
                        library.cv("topt"),
                    ),
                ),
                builder.use("out"),
            ),
        )

    def collate_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("cb", builder.field(payload, "e"), "Collate"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            tokens_push(library, builder.use("out"), "collate"),
            tokens_push_identifier(library, builder.use("out"), builder.field(payload, "collation")),
            return_tokens(builder.field(builder.use("cb"), "type"), builder.use("out")),
        )

    def like_case():
        payload = builder.use("payload")

        def check_string(binding_types, segment):
            return builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(library.m(context, "errs"), path_push(library, path, segment), binding_types),
                ),
                "gt",
                None,
                (
                    "some",
                    library.if_(
                        library.not_(
                            library.is_tag(primitive(library, builder.use("gt")), ["string", "bytes", "any_null"])
                        ),
                        context_error(
                            library,
                            context,
                            path_push(library, path, segment),
                            "Expected a string or bytes but got ",
                            primitive_debug(library, builder.use("gt")),
                        ),
                    ),
                ),
                ("none", builder.sequence()),
            )

        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("lx", builder.field(payload, "expr"), "Like expr"),
            sub("lp", builder.field(payload, "pattern"), "Like pattern"),
            check_string(builder.field(builder.use("lx"), "type"), "Like expr"),
            check_string(builder.field(builder.use("lp"), "type"), "Like pattern"),
            library.cell(
                "aopt",
                any_optional(
                    library, builder.field(builder.use("lx"), "type"), builder.field(builder.use("lp"), "type")
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("lx"), "sql")),
            tokens_push(
                library,
                builder.use("out"),
                library.cond(builder.field(payload, "negated"), library.s("not like"), library.s("like")),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("lp"), "sql")),
            builder.match_of(
                builder.field(payload, "escape"),
                "esc",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("epath", path_push(library, path, "Like escape")),
                        builder.let("le", build(context, builder.use("epath"), scope, builder.use("esc"))),
                        builder.match_of(
                            library.call(
                                "assert_scalar",
                                builder.tuple(
                                    library.m(context, "errs"),
                                    builder.use("epath"),
                                    builder.field(builder.use("le"), "type"),
                                ),
                            ),
                            "et",
                            None,
                            (
                                "some",
                                library.drop(
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            context, builder.use("epath"), builder.use("et"), simple(library, "string")
                                        ),
                                    )
                                ),
                            ),
                            ("none", builder.sequence()),
                        ),
                        library.cset(
                            "aopt",
                            library.or_(
                                library.cv("aopt"), any_optional(library, builder.field(builder.use("le"), "type"))
                            ),
                        ),
                        tokens_push(library, builder.use("out"), "escape"),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("le"), "sql")),
                    ),
                ),
            ),
            return_tokens(one_binding_type(library, simple(library, "bool", library.cv("aopt"))), builder.use("out")),
        )

    def case_case():
        payload = builder.use("payload")

        def merge(segment_path, branch_built):
            return library.cset(
                "res_type",
                library.some(
                    ("list", "binding_type"),
                    library.match(
                        library.cv("res_type"),
                        "prt",
                        [
                            (
                                "some",
                                library.call(
                                    "check_general_same",
                                    builder.tuple(
                                        context, segment_path, builder.use("prt"), builder.field(branch_built, "type")
                                    ),
                                ),
                            ),
                            ("none", builder.field(branch_built, "type")),
                        ],
                    ),
                ),
            )

        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "case"),
            builder.let(
                "op_type",
                library.match(
                    builder.field(payload, "operand"),
                    "opnd",
                    [
                        (
                            "some",
                            library.block_value(
                                builder.let(
                                    "ob",
                                    build(
                                        context, path_push(library, path, "Case operand"), scope, builder.use("opnd")
                                    ),
                                ),
                                tokens_push(library, builder.use("out"), builder.field(builder.use("ob"), "sql")),
                                library.some(("list", "binding_type"), builder.field(builder.use("ob"), "type")),
                            ),
                        ),
                        ("none", library.none(("list", "binding_type"))),
                    ],
                ),
            ),
            library.cell("res_type", library.none(("list", "binding_type"))),
            library.cell("i", library.int_(0)),
            library.each(
                builder.field(payload, "conditions"),
                "br",
                tokens_push(library, builder.use("out"), "when"),
                builder.let("cpath", path_push(library, path, "Case condition ", library.to_s(library.cv("i")))),
                builder.let(
                    "cb", build(context, builder.use("cpath"), scope, builder.field(builder.use("br"), "cond"))
                ),
                builder.match_of(
                    builder.use("op_type"),
                    "opt_t",
                    None,
                    (
                        "some",
                        library.drop(
                            library.call(
                                "check_general_same",
                                builder.tuple(
                                    context,
                                    builder.use("cpath"),
                                    builder.use("opt_t"),
                                    builder.field(builder.use("cb"), "type"),
                                ),
                            )
                        ),
                    ),
                    (
                        "none",
                        library.call(
                            "check_bool",
                            builder.tuple(context, builder.use("cpath"), builder.field(builder.use("cb"), "type")),
                        ),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
                tokens_push(library, builder.use("out"), "then"),
                builder.let("rpath", path_push(library, path, "Case result ", library.to_s(library.cv("i")))),
                builder.let("rb", build(context, builder.use("rpath"), scope, builder.field(builder.use("br"), "res"))),
                merge(builder.use("rpath"), builder.use("rb")),
                tokens_push(library, builder.use("out"), builder.field(builder.use("rb"), "sql")),
                library.cset("i", library.add(library.cv("i"), library.int_(1))),
            ),
            builder.match_of(
                builder.field(payload, "else_"),
                "els",
                builder.match_of(
                    library.cv("res_type"),
                    "prt",
                    builder.sequence(),
                    (
                        "some",
                        library.cset(
                            "res_type",
                            library.some(
                                ("list", "binding_type"),
                                map_binding_types(
                                    library,
                                    builder.use("prt"),
                                    lambda binding_type: binding_type_retype(
                                        library,
                                        binding_type,
                                        with_optional(library, builder.field(binding_type, "type"), library.true()),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                (
                    "some",
                    builder.sequence(
                        tokens_push(library, builder.use("out"), "else"),
                        builder.let("epath", path_push(library, path, "Case else")),
                        builder.let("eb", build(context, builder.use("epath"), scope, builder.use("els"))),
                        merge(builder.use("epath"), builder.use("eb")),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("eb"), "sql")),
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), "end"),
            builder.match_of(
                library.cv("res_type"),
                "rt",
                None,
                ("some", return_tokens(builder.use("rt"), builder.use("out"))),
                (
                    "none",
                    builder.sequence(
                        context_error(library, context, path, "Case must have at least one branch"),
                        return_tokens(library.new_list("binding_type"), builder.use("out")),
                    ),
                ),
            ),
        )

    def parenthesis_case():
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("pb", builder.use("payload"), "Paren"),
            tokens_push(library, builder.use("out"), "("),
            tokens_push(library, builder.use("out"), builder.field(builder.use("pb"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(builder.field(builder.use("pb"), "type"), builder.use("out")),
        )

    def expr_build():
        payload = builder.use("payload")
        return [
            builder.let("parent", library.g(context, "expr_parent")),
            library.m(context, "set_parent", library.variant("parent", "other")),
            library.match(
                library.g(library.a(3), "view"),
                "payload",
                [
                    ("lit_array", lit_array_case()),
                    (
                        "lit_null",
                        library.ret(
                            built(
                                library,
                                one_binding_type(
                                    library, library.mk("type", entry("opt", library.true()), entry("type", payload))
                                ),
                                library.s("null"),
                            )
                        ),
                    ),
                    *[(tag, lit_case(tag)) for tag, _ in LITERALS],
                    ("param", parameter_case()),
                    ("param_list", parameter_list_case()),
                    ("field", field_case()),
                    (
                        "bin_op",
                        library.ret(library.call("bin_op_build", builder.tuple(context, path, scope, payload))),
                    ),
                    ("bin_op_chain", chain_case()),
                    ("prefix_op", prefix_case()),
                    ("call", call_case()),
                    ("window", window_case()),
                    ("select", select_case()),
                    ("cast", cast_case()),
                    ("group_concat", group_concat_case()),
                    ("extract", extract_case()),
                    ("interval", interval_case()),
                    (
                        "star",
                        builder.sequence(
                            builder.let("out", new_tokens(library)),
                            tokens_push(library, builder.use("out"), "*"),
                            return_tokens(library.new_list("binding_type"), builder.use("out")),
                        ),
                    ),
                    ("trim", trim_case()),
                    ("exists", exists_case()),
                    ("collate", collate_case()),
                    ("like", like_case()),
                    ("between", between_case(library, context, path, scope, simple)),
                    ("case", case_case()),
                    ("paren", parenthesis_case()),
                ],
            ),
        ]

    library.func("expr_build", ("tup", "query_context", ("list", "str"), "scope", "expr"), "built", expr_build)

    library.func(
        "strings_sorted",
        ("list", "str"),
        ("list", "str"),
        lambda: [
            builder.let("out", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "x",
                library.push(builder.use("out"), builder.use("x")),
                library.cell("j", library.sub(library.len_(builder.use("out")), library.int_(1))),
                builder.module_builder.labeled(
                    "ins",
                    builder.module_builder.loop(
                        builder.sequence(
                            library.if_(
                                library.not_(library.lt(library.int_(0), library.cv("j"))),
                                builder.module_builder.return_label("ins"),
                            ),
                            builder.let(
                                "prev", library.get(builder.use("out"), library.sub(library.cv("j"), library.int_(1)))
                            ),
                            library.if_(
                                library.not_(
                                    library.call("string_less", builder.tuple(builder.use("x"), builder.use("prev")))
                                ),
                                builder.module_builder.return_label("ins"),
                            ),
                            library.list_set(builder.use("out"), library.cv("j"), builder.use("prev")),
                            library.list_set(
                                builder.use("out"), library.sub(library.cv("j"), library.int_(1)), builder.use("x")
                            ),
                            library.cset("j", library.sub(library.cv("j"), library.int_(1))),
                        )
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )

    # `list_param_templates(types)`
    library.func(
        "list_param_templates",
        ("list", "type"),
        ("list", "str"),
        lambda: [
            builder.let("out", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "t",
                library.push(
                    builder.use("out"),
                    library.cond(
                        library.is_tag(primitive(library, builder.use("t")), ["decimal"]),
                        library.s("cast(? as decimal(65, 30))"),
                        library.s("?"),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )
    # `list_param_values((ctx, path, name, types))`: registers the list parameter; false where the crate gives None
    library.func(
        "list_param_values",
        ("tup", "query_context", ("list", "str"), "str", ("list", "type")),
        "bool",
        lambda: [
            library.if_(
                library.eq(library.len_(library.a(3)), library.int_(0)),
                context_error(library, library.a(0), library.a(1), "List parameters need at least one element type"),
                library.ret(library.false()),
            ),
            library.if_(
                builder.call_method(library.g(library.a(0), "arg_index"), "has", library.a(2)),
                context_error(
                    library,
                    library.a(0),
                    library.a(1),
                    "Parameter ",
                    library.a(2),
                    " is used both as a list and as a single value",
                ),
            ),
            library.if_(
                builder.call_method(library.g(library.a(0), "list_index"), "has", library.a(2)),
                builder.let(
                    "prev",
                    builder.field(
                        library.get(
                            library.g(library.a(0), "args"),
                            module_builder.as_(
                                builder.call_method(library.g(library.a(0), "list_index"), "get", library.a(2)),
                                module_builder.types_int(),
                            ),
                        ),
                        "types",
                    ),
                ),
                library.if_(
                    library.not_(library.call("types_equal", builder.tuple(library.a(3), builder.use("prev")))),
                    context_error(
                        library,
                        library.a(0),
                        library.a(1),
                        "Parameter ",
                        library.a(2),
                        " specified with multiple types: ",
                        library.call("types_debug", library.a(3)),
                        ", ",
                        library.call("types_debug", builder.use("prev")),
                    ),
                ),
                library.ret(library.true()),
            ),
            builder.call_method(
                library.g(library.a(0), "list_index"),
                "put",
                builder.tuple(
                    library.a(2),
                    module_builder.as_(library.len_(library.g(library.a(0), "args")), library.type_lowered("int_box")),
                ),
            ),
            library.push(
                library.g(library.a(0), "args"),
                library.mk(
                    "argument_declaration",
                    entry("name", library.a(2)),
                    entry("list", library.true()),
                    entry("types", library.a(3)),
                ),
            ),
            library.ret(library.true()),
        ],
    )


# ---- binary operators (`Expr::BinOp`)


def declare_bin_op(library):
    builder, module_builder = library.builder, library.module_builder
    context, path, scope = library.a(0), library.a(1), library.a(2)
    bin_op = library.a(3)
    operator = builder.field(bin_op, "op")

    def build(build_path, expr):
        return library.call("expr_build", builder.tuple(context, build_path, scope, expr))

    def bool_built(optional, tokens):
        return built(library, one_binding_type(library, simple(library, "bool", optional)), text(library, tokens))

    def length_mismatch(left_types, right_types):
        return context_error(
            library,
            context,
            path,
            "Operator ",
            library.call("bin_op_debug", operator),
            " arms record type lengths don't match: left has ",
            library.to_s(library.len_(left_types)),
            " fields and right has ",
            library.to_s(library.len_(right_types)),
        )

    def in_branch():
        left_types, right_types = builder.field(builder.use("lb"), "type"), builder.field(builder.use("rb"), "type")
        return builder.sequence(
            builder.let("token", library.cond(library.is_tag(operator, ["in"]), library.s("in"), library.s("not in"))),
            library.m(context, "set_parent", library.variant("parent", "comparison")),
            builder.let("lb", build(path_push(library, path, "Operand 0"), builder.field(bin_op, "left"))),
            library.m(context, "set_parent", library.variant("parent", "in_list")),
            builder.let("rb", build(path_push(library, path, "Operand 1"), builder.field(bin_op, "right"))),
            library.ifel(
                library.and_(
                    library.is_tag(library.g(builder.field(bin_op, "right"), "view"), ["param_list"]),
                    library.not_(library.eq(library.len_(right_types), library.len_(left_types))),
                ),
                [
                    context_error(
                        library,
                        context,
                        path,
                        "The list parameter has ",
                        library.to_s(library.len_(right_types)),
                        " values per element but the left side has ",
                        library.to_s(library.len_(left_types)),
                    )
                ],
                [
                    library.if_(
                        library.and_(
                            library.lt(library.int_(0), library.len_(left_types)),
                            library.lt(library.int_(0), library.len_(right_types)),
                        ),
                        library.ifel(
                            library.eq(library.len_(right_types), library.len_(left_types)),
                            [
                                library.drop(
                                    library.call(
                                        "check_general_same", builder.tuple(context, path, left_types, right_types)
                                    )
                                )
                            ],
                            [
                                library.ifel(
                                    library.eq(
                                        module_builder.operator_mod(
                                            library.len_(right_types), library.len_(left_types)
                                        ),
                                        library.int_(0),
                                    ),
                                    [
                                        library.range_(
                                            module_builder.operator_div(
                                                library.len_(right_types), library.len_(left_types)
                                            ),
                                            "si",
                                            builder.let("subr", library.new_list("binding_type")),
                                            library.range_(
                                                library.len_(left_types),
                                                "sj",
                                                library.push(
                                                    builder.use("subr"),
                                                    library.get(
                                                        right_types,
                                                        library.add(
                                                            module_builder.operator_mul(
                                                                builder.use("si"), library.len_(left_types)
                                                            ),
                                                            builder.use("sj"),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            library.drop(
                                                library.call(
                                                    "check_general_same",
                                                    builder.tuple(
                                                        context,
                                                        path_push(
                                                            library,
                                                            path,
                                                            "Right set element ",
                                                            library.to_s(builder.use("si")),
                                                        ),
                                                        left_types,
                                                        builder.use("subr"),
                                                    ),
                                                )
                                            ),
                                        )
                                    ],
                                    [length_mismatch(left_types, right_types)],
                                )
                            ],
                        ),
                    )
                ],
            ),
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), builder.field(builder.use("lb"), "sql")),
            tokens_push(library, builder.use("out"), builder.use("token")),
            tokens_push(library, builder.use("out"), builder.field(builder.use("rb"), "sql")),
            library.ret(bool_built(any_optional(library, left_types, right_types), builder.use("out"))),
        )

    def wrapped(expr, expr_built):
        return library.cond(
            library.is_tag(library.g(expr, "view"), ["bin_op", "bin_op_chain"]),
            library.cat("( ", builder.field(expr_built, "sql"), " )"),
            builder.field(expr_built, "sql"),
        )

    def bool_to_int(list_):
        return library.cond(
            library.is_tag(operator, ARITHMETIC),
            map_binding_types(
                library,
                list_,
                lambda binding_type: library.cond(
                    library.is_tag(primitive(library, builder.field(binding_type, "type")), ["bool"]),
                    binding_type_retype(
                        library, binding_type, with_prim(library, builder.field(binding_type, "type"), "any_int")
                    ),
                    binding_type,
                ),
            ),
            list_,
        )

    def set_type(value):
        return library.cset("t", value)

    def interval_rule():
        temporal_type = builder.use("tt")
        return builder.match_of(
            library.call(
                "assert_scalar",
                builder.tuple(library.m(context, "errs"), path, builder.field(builder.use("side"), "types")),
            ),
            "st",
            None,
            ("none", set_type(library.none("type"))),
            (
                "some",
                builder.sequence(
                    builder.let("tt", with_optional(library, builder.use("st"), library.true())),
                    builder.match_of(
                        library.call("temporal", primitive(library, temporal_type)),
                        "tk",
                        None,
                        (
                            "some",
                            set_type(
                                library.some(
                                    "type",
                                    library.cond(
                                        library.and_(
                                            library.is_tag(builder.use("tk"), ["date"]),
                                            library.not_(
                                                library.call("date_unit", builder.field(builder.use("side"), "unit"))
                                            ),
                                        ),
                                        with_prim(library, temporal_type, "any_datetime"),
                                        temporal_type,
                                    ),
                                )
                            ),
                        ),
                        (
                            "none",
                            builder.sequence(
                                library.if_(
                                    library.not_(
                                        library.is_tag(primitive(library, temporal_type), ["string", "any_null"])
                                    ),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Interval arithmetic needs a date, datetime, time, or string, but got ",
                                        primitive_debug(library, temporal_type),
                                    ),
                                ),
                                set_type(library.some("type", temporal_type)),
                            ),
                        ),
                    ),
                ),
            ),
        )

    def numeric_rule():
        """The closure over two numeric scalars: the operator's result type, or none for check_same."""
        left_first = builder.use("l1")
        right_first = builder.use("r1")
        numeric_class = builder.use("cls")
        int_type = library.cond(
            library.or_(
                library.is_tag(builder.use("lc"), ["unsigned"]), library.is_tag(builder.use("rc"), ["unsigned"])
            ),
            library.variant("type_prim", "u64"),
            library.variant("type_prim", "i64"),
        )

        def by_class(signed, unsigned, decimal, float_):
            return library.match(
                numeric_class,
                "_",
                [("signed", signed), ("unsigned", unsigned), ("decimal", decimal), ("float", float_)],
            )

        def result(prim_value, optional):
            return builder.sequence(
                set_type(library.some("type", simple_of(library, prim_value, optional))),
                builder.module_builder.return_label("tc"),
            )

        not_nonzero = library.or_(
            builder.use("aopt1"), library.not_(library.call("nonzero_literal", builder.field(bin_op, "right")))
        )
        decimal_primitive, f64_primitive = library.variant("type_prim", "decimal"), library.variant("type_prim", "f64")
        return builder.sequence(
            builder.let("l1", builder.field(library.get(builder.use("lt_"), library.int_(0)), "type")),
            builder.let("r1", builder.field(library.get(builder.use("rt_"), library.int_(0)), "type")),
            builder.match_of(
                library.call("numeric_class", primitive(library, left_first)),
                "lc",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    builder.match_of(
                        library.call("numeric_class", primitive(library, right_first)),
                        "rc",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                builder.match_of(
                                    builder.field(left_first, "type", "custom"),
                                    "lcu",
                                    builder.sequence(),
                                    (
                                        "some",
                                        builder.match_of(
                                            builder.field(right_first, "type", "custom"),
                                            "rcu",
                                            builder.sequence(),
                                            (
                                                "some",
                                                library.if_(
                                                    library.not_(library.eq(builder.use("lcu"), builder.use("rcu"))),
                                                    context_error(
                                                        library,
                                                        context,
                                                        path,
                                                        "Operator arms custom types don't match: left has type ",
                                                        builder.use("lcu"),
                                                        " and right has ",
                                                        builder.use("rcu"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "cls",
                                    library.cond(
                                        library.lt(
                                            library.call("numeric_rank", builder.use("lc")),
                                            library.call("numeric_rank", builder.use("rc")),
                                        ),
                                        builder.use("rc"),
                                        builder.use("lc"),
                                    ),
                                ),
                                builder.let("int_type", int_type),
                                builder.let(
                                    "aopt1",
                                    library.or_(builder.field(left_first, "opt"), builder.field(right_first, "opt")),
                                ),
                                builder.match_of(
                                    operator,
                                    "_",
                                    builder.sequence(),
                                    *[
                                        (
                                            tag,
                                            result(
                                                by_class(
                                                    builder.use("int_type"),
                                                    builder.use("int_type"),
                                                    decimal_primitive,
                                                    f64_primitive,
                                                ),
                                                builder.use("aopt1"),
                                            ),
                                        )
                                        for tag in ["plus", "minus", "multiply"]
                                    ],
                                    (
                                        "divide",
                                        result(
                                            by_class(
                                                decimal_primitive, decimal_primitive, decimal_primitive, f64_primitive
                                            ),
                                            not_nonzero,
                                        ),
                                    ),
                                    (
                                        "mod",
                                        result(
                                            by_class(
                                                builder.use("int_type"),
                                                builder.use("int_type"),
                                                decimal_primitive,
                                                f64_primitive,
                                            ),
                                            not_nonzero,
                                        ),
                                    ),
                                    (
                                        "int_divide",
                                        result(
                                            by_class(
                                                builder.use("int_type"),
                                                library.variant("type_prim", "u64"),
                                                builder.use("int_type"),
                                                builder.use("int_type"),
                                            ),
                                            not_nonzero,
                                        ),
                                    ),
                                    *[
                                        (tag, result(library.variant("type_prim", "u64"), builder.use("aopt1")))
                                        for tag in [
                                            "bitwise_and",
                                            "bitwise_or",
                                            "bitwise_xor",
                                            "bitwise_shift_left",
                                            "bitwise_shift_right",
                                        ]
                                    ],
                                    *[
                                        (tag, result(library.variant("type_prim", "bool"), builder.use("aopt1")))
                                        for tag in TUPLE_COMPARISONS + ["is", "is_not"]
                                    ],
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )

    def non_numeric(list_):
        label = library.label("non_numeric")
        return builder.module_builder.labeled(
            label,
            builder.sequence(
                library.each(
                    list_,
                    "nx",
                    library.if_(
                        library.and_(
                            library.not_(
                                library.is_some(
                                    library.call(
                                        "numeric_class", primitive(library, builder.field(builder.use("nx"), "type"))
                                    )
                                )
                            ),
                            library.not_(
                                library.is_tag(
                                    primitive(library, builder.field(builder.use("nx"), "type")), ["any_null"]
                                )
                            ),
                        ),
                        builder.module_builder.return_to(label, library.true()),
                    ),
                ),
                builder.module_builder.return_to(label, library.false()),
            ),
        )

    def other_branch():
        left_types, right_types = builder.use("lt_"), builder.use("rt_")
        left, right = builder.field(bin_op, "left"), builder.field(bin_op, "right")
        return builder.sequence(
            builder.let(
                "token",
                library.match(
                    operator,
                    "_",
                    [(tag, library.s(token)) for tag, token in BINARY_OPERATOR_TOKENS.items()],
                    library.s(""),
                ),
            ),
            builder.let("tuple_cmp", library.is_tag(operator, TUPLE_COMPARISONS)),
            builder.let(
                "operand_parent",
                library.cond(
                    builder.use("tuple_cmp"),
                    library.variant("parent", "comparison"),
                    library.cond(
                        library.is_tag(operator, ["plus", "minus"]),
                        library.variant("parent", "interval"),
                        library.variant("parent", "other"),
                    ),
                ),
            ),
            library.if_(
                library.not_(library.is_tag(operator, ["minus"])),
                library.m(context, "set_parent", builder.use("operand_parent")),
            ),
            builder.let("lb", build(path_push(library, path, "Bin op left"), left)),
            library.m(context, "set_parent", builder.use("operand_parent")),
            builder.let("rb", build(path_push(library, path, "Bin op right"), right)),
            builder.let("lsql", wrapped(left, builder.use("lb"))),
            builder.let("rsql", wrapped(right, builder.use("rb"))),
            builder.let("lt_", bool_to_int(builder.field(builder.use("lb"), "type"))),
            builder.let("rt_", bool_to_int(builder.field(builder.use("rb"), "type"))),
            builder.let(
                "interval_side",
                library.match(
                    library.g(left, "view"),
                    "liv",
                    [
                        (
                            "interval",
                            library.some(
                                "interval_side",
                                library.mk(
                                    "interval_side",
                                    entry("types", right_types),
                                    entry("unit", builder.field(builder.use("liv"), "unit")),
                                ),
                            ),
                        )
                    ],
                    library.match(
                        library.g(right, "view"),
                        "riv",
                        [
                            (
                                "interval",
                                library.some(
                                    "interval_side",
                                    library.mk(
                                        "interval_side",
                                        entry("types", left_types),
                                        entry("unit", builder.field(builder.use("riv"), "unit")),
                                    ),
                                ),
                            )
                        ],
                        library.none("interval_side"),
                    ),
                ),
            ),
            library.cell("t", library.none("type")),
            builder.module_builder.labeled(
                "tc",
                builder.sequence(
                    library.if_(
                        library.is_tag(operator, ["plus", "minus"]),
                        builder.match_of(
                            builder.use("interval_side"),
                            "side",
                            builder.sequence(),
                            ("some", builder.sequence(interval_rule(), builder.module_builder.return_label("tc"))),
                        ),
                    ),
                    library.if_(
                        library.is_tag(operator, ["and", "or", "xor"]),
                        library.call(
                            "check_bool", builder.tuple(context, path_push(library, path, "Bin op left"), left_types)
                        ),
                        library.call(
                            "check_bool", builder.tuple(context, path_push(library, path, "Bin op right"), right_types)
                        ),
                        set_type(
                            library.some(
                                "type", simple(library, "bool", any_optional(library, left_types, right_types))
                            )
                        ),
                        builder.module_builder.return_label("tc"),
                    ),
                    library.if_(
                        library.and_(
                            builder.use("tuple_cmp"),
                            library.or_(
                                library.lt(library.int_(1), library.len_(left_types)),
                                library.lt(library.int_(1), library.len_(right_types)),
                            ),
                        ),
                        library.if_(
                            library.and_(
                                library.lt(library.int_(0), library.len_(left_types)),
                                library.lt(library.int_(0), library.len_(right_types)),
                            ),
                            library.ifel(
                                library.eq(library.len_(left_types), library.len_(right_types)),
                                [
                                    library.drop(
                                        library.call(
                                            "check_general_same", builder.tuple(context, path, left_types, right_types)
                                        )
                                    )
                                ],
                                [length_mismatch(left_types, right_types)],
                            ),
                        ),
                        builder.module_builder.return_label("tc"),
                    ),
                    library.if_(
                        library.and_(
                            library.is_tag(operator, ARITHMETIC_BITWISE),
                            library.or_(non_numeric(left_types), non_numeric(right_types)),
                        ),
                        context_error(
                            library,
                            context,
                            path,
                            "Operator ",
                            library.call("bin_op_debug", operator),
                            " needs numbers, but got ",
                            library.call("binding_type_primitives_debug", left_types),
                            " and ",
                            library.call("binding_type_primitives_debug", right_types),
                            "; MariaDB would convert these to numbers (for dates use functions like `datediff`, "
                            "`timediff` or `date_add`)",
                        ),
                        builder.module_builder.return_label("tc"),
                    ),
                    library.if_(
                        library.and_(
                            library.eq(library.len_(left_types), library.int_(1)),
                            library.eq(library.len_(right_types), library.int_(1)),
                        ),
                        numeric_rule(),
                    ),
                    set_type(
                        library.call(
                            "check_same", builder.tuple(library.m(context, "errs"), path, left_types, right_types)
                        )
                    ),
                ),
            ),
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), builder.use("lsql")),
            tokens_push(library, builder.use("out"), builder.use("token")),
            tokens_push(library, builder.use("out"), builder.use("rsql")),
            builder.let("aopt", any_optional(library, left_types, right_types)),
            library.if_(
                library.and_(
                    library.is_tag(operator, ["is", "is_not"]),
                    library.not_(library.is_tag(library.g(right, "view"), ["lit_bool", "lit_null"])),
                ),
                context_error(
                    library, context, path, "MariaDB only allows `true`, `false`, `unknown` or `null` after `is`"
                ),
            ),
            library.if_(
                library.is_tag(operator, ["is", "is_not", "null_safe_equals"]),
                *[
                    library.if_(
                        library.and_(
                            library.is_tag(library.g(null_side, "view"), ["lit_null"]),
                            library.lt(library.int_(0), library.len_(other)),
                            library.not_(any_optional(library, other)),
                        ),
                        context_error(
                            library,
                            context,
                            path,
                            "Comparing a non-optional value with null using ",
                            library.call("bin_op_debug", operator),
                            ", this is always the same result",
                        ),
                    )
                    for null_side, other in [(right, left_types), (left, right_types)]
                ],
            ),
            builder.let(
                "res_t",
                library.match(
                    operator,
                    "_",
                    [
                        *[(tag, simple(library, "bool")) for tag in ["is", "is_not", "null_safe_equals"]],
                        *[
                            (tag, simple(library, "bool", builder.use("aopt")))
                            for tag in [
                                "equals",
                                "not_equals",
                                "less_than",
                                "less_than_equal_to",
                                "greater_than",
                                "greater_than_equal_to",
                                "like",
                                "regexp",
                                "not_regexp",
                                "xor",
                            ]
                        ],
                    ],
                    library.match(
                        library.cv("t"), "tt", [("some", builder.use("tt")), ("none", simple(library, "i32"))]
                    ),
                ),
            ),
            library.ret(
                built(library, one_binding_type(library, builder.use("res_t")), text(library, builder.use("out")))
            ),
        )

    library.record("interval_side", [("types", ("list", "binding_type")), ("unit", "str")])
    library.func(
        "bin_op_build",
        ("tup", "query_context", ("list", "str"), "scope", "expr_bin_op"),
        "built",
        lambda: [library.if_(library.is_tag(operator, ["in", "not_in"]), in_branch()), other_branch()],
    )


# ---- windows


def declare_window(library):
    builder = library.builder
    context, path, scope = library.a(0), library.a(1), library.a(2)

    def build(build_path, expr):
        return library.call("expr_build", builder.tuple(context, build_path, scope, expr))

    def window_spec_build():
        window_spec = library.a(3)
        return [
            builder.let("out", new_tokens(library)),
            builder.match_of(
                builder.field(window_spec, "base"),
                "base",
                builder.sequence(),
                ("some", tokens_push_identifier(library, builder.use("out"), builder.use("base"))),
            ),
            library.cell("first", library.not_(library.is_some(builder.field(window_spec, "base")))),
            *window_spec_body(library, context, path, scope, window_spec, library.order_list_into),
            library.ret(text(library, builder.use("out"))),
        ]

    library.func(
        "window_spec_build", ("tup", "query_context", ("list", "str"), "scope", "window_spec"), "str", window_spec_build
    )

    def frame_bound_build():
        def bounded(word):
            return library.block_value(
                builder.let("fo", new_tokens(library)),
                tokens_push(library, builder.use("fo"), builder.field(build(path, builder.use("fb")), "sql")),
                tokens_push(library, builder.use("fo"), word),
                text(library, builder.use("fo")),
            )

        return [
            library.ret(
                library.match(
                    library.a(3),
                    "fb",
                    [
                        ("unbounded_preceding", library.s("unbounded preceding")),
                        ("preceding", bounded("preceding")),
                        ("current_row", library.s("current row")),
                        ("following", bounded("following")),
                        ("unbounded_following", library.s("unbounded following")),
                    ],
                )
            )
        ]

    library.func(
        "frame_bound_build", ("tup", "query_context", ("list", "str"), "scope", "frame_bound"), "str", frame_bound_build
    )

    def window_frame_build():
        window_frame = library.a(3)
        return [
            builder.let("out", new_tokens(library)),
            tokens_push(
                library,
                builder.use("out"),
                library.match(builder.field(window_frame, "type"), "_", [(tag, library.s(tag)) for tag in FRAME_TYPES]),
            ),
            builder.match_of(
                builder.field(window_frame, "end"),
                "fe",
                None,
                (
                    "some",
                    builder.sequence(
                        tokens_push(library, builder.use("out"), "between"),
                        tokens_push(
                            library,
                            builder.use("out"),
                            library.call(
                                "frame_bound_build",
                                builder.tuple(
                                    context,
                                    path_push(library, path, "Start"),
                                    scope,
                                    builder.field(window_frame, "start"),
                                ),
                            ),
                        ),
                        tokens_push(library, builder.use("out"), "and"),
                        tokens_push(
                            library,
                            builder.use("out"),
                            library.call(
                                "frame_bound_build",
                                builder.tuple(context, path_push(library, path, "End"), scope, builder.use("fe")),
                            ),
                        ),
                    ),
                ),
                (
                    "none",
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.call(
                            "frame_bound_build",
                            builder.tuple(
                                context, path_push(library, path, "Start"), scope, builder.field(window_frame, "start")
                            ),
                        ),
                    ),
                ),
            ),
            library.ret(text(library, builder.use("out"))),
        ]

    library.func(
        "window_frame_build",
        ("tup", "query_context", ("list", "str"), "scope", "window_frame"),
        "str",
        window_frame_build,
    )


# ---- constructors


def declare_constructors(library):
    builder = library.builder

    def constructor_body(tag, payload=None):
        return lambda: [library.ret(make_expr(library, tag, payload))]

    for tag, spec in LITERALS:
        library.func(tag, spec, "expr", constructor_body(tag, builder.use("arg")))
    library.func("lit_null", "type_simple", "expr", constructor_body("lit_null", builder.use("arg")))
    library.func("lit_array", ("list", "expr"), "expr", constructor_body("lit_array", builder.use("arg")))
    library.func("expr_paren", "expr", "expr", constructor_body("paren", builder.use("arg")))
    library.func("expr_star", "()", "expr", constructor_body("star"))
    library.func(
        "expr_param",
        ("tup", "str", "type"),
        "expr",
        constructor_body("param", library.mk("param", entry("name", library.a(0)), entry("type", library.a(1)))),
    )
    library.func(
        "expr_param_list",
        ("tup", "str", ("list", "type")),
        "expr",
        constructor_body(
            "param_list", library.mk("param_list", entry("name", library.a(0)), entry("types", library.a(1)))
        ),
    )
    library.func(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            library.ret(
                library.mk(
                    "field_ref",
                    entry("field_id", library.g(builder.use("arg"), "id")),
                    entry("table_id", library.g(library.g(builder.use("arg"), "table"), "id")),
                )
            )
        ],
    )
    library.func(
        "expr_field", "field", "expr", constructor_body("field", library.call("field_to_ref", builder.use("arg")))
    )
    # `(table_id, field_id)`
    library.func(
        "expr_field_ref",
        ("tup", "str", "str"),
        "expr",
        constructor_body(
            "field", library.mk("field_ref", entry("field_id", library.a(1)), entry("table_id", library.a(0)))
        ),
    )
    library.func(
        "expr_bin_op",
        ("tup", "expr", "bin_op", "expr"),
        "expr",
        constructor_body(
            "bin_op",
            library.mk(
                "expr_bin_op", entry("left", library.a(0)), entry("op", library.a(1)), entry("right", library.a(2))
            ),
        ),
    )
    library.func(
        "expr_bin_op_chain",
        ("tup", "bin_op", ("list", "expr")),
        "expr",
        constructor_body(
            "bin_op_chain", library.mk("expr_bin_op_chain", entry("op", library.a(0)), entry("exprs", library.a(1)))
        ),
    )
    library.func(
        "expr_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        constructor_body(
            "prefix_op", library.mk("expr_prefix_op", entry("op", library.a(0)), entry("right", library.a(1)))
        ),
    )
    library.func(
        "expr_between",
        ("tup", "expr", "bool", "expr", "expr"),
        "expr",
        constructor_body(
            "between",
            library.mk(
                "expr_between",
                entry("e", library.a(0)),
                entry("negated", library.a(1)),
                entry("low", library.a(2)),
                entry("high", library.a(3)),
            ),
        ),
    )
    # `(func, args, compute_type, distinct)`
    library.func(
        "expr_call",
        ("tup", "str", ("list", "expr"), "compute_type", "bool"),
        "expr",
        constructor_body(
            "call",
            library.mk(
                "expr_call",
                entry("func", library.a(0)),
                entry("args", library.a(1)),
                entry("compute_type", library.a(2)),
                entry("distinct", library.a(3)),
            ),
        ),
    )
    library.func(
        "expr_case",
        ("tup", ("opt", "expr"), ("list", ("tup", "expr", "expr")), ("opt", "expr")),
        "expr",
        lambda: [
            builder.let("conds", library.new_list("case_branch")),
            library.each(
                library.a(1),
                "c",
                library.push(
                    builder.use("conds"),
                    library.mk(
                        "case_branch",
                        entry("cond", library.tuple_element(builder.use("c"), 0)),
                        entry("res", library.tuple_element(builder.use("c"), 1)),
                    ),
                ),
            ),
            library.ret(
                make_expr(
                    library,
                    "case",
                    library.mk(
                        "expr_case",
                        entry("operand", library.a(0)),
                        entry("conditions", builder.use("conds")),
                        entry("else_", library.a(2)),
                    ),
                )
            ),
        ],
    )
    library.func(
        "expr_cast",
        ("tup", "expr", "type", ("list", "uint")),
        "expr",
        constructor_body(
            "cast",
            library.mk(
                "expr_cast", entry("e", library.a(0)), entry("type", library.a(1)), entry("type_args", library.a(2))
            ),
        ),
    )
    library.func(
        "expr_collate",
        ("tup", "expr", "str"),
        "expr",
        constructor_body(
            "collate", library.mk("expr_collate", entry("e", library.a(0)), entry("collation", library.a(1)))
        ),
    )
    library.func("expr_exists", "select", "expr", constructor_body("exists", builder.use("arg")))
    library.func("expr_select", "select", "expr", constructor_body("select", builder.use("arg")))
    # `(unit, expr)`
    library.func(
        "expr_extract",
        ("tup", "str", "expr"),
        "expr",
        constructor_body("extract", library.mk("expr_extract", entry("unit", library.a(0)), entry("e", library.a(1)))),
    )
    # `(value, unit)`
    library.func(
        "expr_interval",
        ("tup", "expr", "str"),
        "expr",
        constructor_body(
            "interval", library.mk("expr_interval", entry("value", library.a(0)), entry("unit", library.a(1)))
        ),
    )
    # `(distinct, args, order_by, separator, limit)`
    library.func(
        "expr_group_concat",
        ("tup", "bool", ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "str"), ("opt", "expr")),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "group_concat",
                    library.mk(
                        "expr_group_concat",
                        entry("distinct", library.a(0)),
                        entry("args", library.a(1)),
                        entry("order_by", library.call("order_bys", library.a(2))),
                        entry("separator", library.a(3)),
                        entry("limit", library.a(4)),
                    ),
                )
            )
        ],
    )
    library.func(
        "expr_like",
        ("tup", "expr", "bool", "expr", ("opt", "expr")),
        "expr",
        constructor_body(
            "like",
            library.mk(
                "expr_like",
                entry("expr", library.a(0)),
                entry("negated", library.a(1)),
                entry("pattern", library.a(2)),
                entry("escape", library.a(3)),
            ),
        ),
    )
    # `(where_, what, expr)`
    library.func(
        "expr_trim",
        ("tup", ("opt", "trim_where"), ("opt", "expr"), "expr"),
        "expr",
        constructor_body(
            "trim",
            library.mk(
                "expr_trim", entry("where", library.a(0)), entry("what", library.a(1)), entry("e", library.a(2))
            ),
        ),
    )
    library.func(
        "expr_window",
        ("tup", "expr", "window_over"),
        "expr",
        constructor_body("window", library.mk("expr_window", entry("expr", library.a(0)), entry("over", library.a(1)))),
    )
    library.func(
        "window_over_named",
        "str",
        "window_over",
        lambda: [library.ret(library.variant("window_over", "named", builder.use("arg")))],
    )
    # `(base, partition_by, order_by, frame)`
    library.func(
        "window_over_spec",
        ("tup", ("opt", "str"), ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "window_over",
        lambda: [
            library.ret(
                library.variant(
                    "window_over",
                    "spec",
                    library.mk(
                        "window_spec",
                        entry("base", library.a(0)),
                        entry("partition_by", library.a(1)),
                        entry("order_by", library.call("order_bys", library.a(2))),
                        entry("frame", library.a(3)),
                    ),
                )
            )
        ],
    )
    # `(base, partition_by, order_by, frame)`, a named window's spec
    library.func(
        "window_spec_new",
        ("tup", ("opt", "str"), ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "window_spec",
        lambda: [
            library.ret(
                library.mk(
                    "window_spec",
                    entry("base", library.a(0)),
                    entry("partition_by", library.a(1)),
                    entry("order_by", library.call("order_bys", library.a(2))),
                    entry("frame", library.a(3)),
                )
            )
        ],
    )
    # `(type, start, end)`
    library.func(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound")),
        "window_frame",
        lambda: [
            library.ret(
                library.mk(
                    "window_frame",
                    entry("end", library.a(2)),
                    entry("start", library.a(1)),
                    entry("type", library.a(0)),
                )
            )
        ],
    )
    library.func(
        "order_bys",
        ("list", ("tup", "expr", "order")),
        ("list", "order_by"),
        lambda: [
            builder.let("out", library.new_list("order_by")),
            library.each(
                builder.use("arg"),
                "o",
                library.push(
                    builder.use("out"),
                    library.mk(
                        "order_by",
                        entry("expr", library.tuple_element(builder.use("o"), 0)),
                        entry("order", library.tuple_element(builder.use("o"), 1)),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )


# ---- helpers.rs


def declare_helpers(library):
    builder = library.builder

    def call_of(name, arguments, compute):
        return make_expr(
            library,
            "call",
            library.mk(
                "expr_call",
                entry("func", name),
                entry("args", arguments),
                entry("compute_type", library.as_type(compute, "compute_type")),
                entry("distinct", library.false()),
            ),
        )

    library.func(
        "expr_and",
        ("list", "expr"),
        "expr",
        lambda: [
            library.ret(
                library.call("expr_bin_op_chain", builder.tuple(library.variant("bin_op", "and"), builder.use("arg")))
            )
        ],
    )
    library.func(
        "expr_or",
        ("list", "expr"),
        "expr",
        lambda: [
            library.ret(
                library.call("expr_bin_op_chain", builder.tuple(library.variant("bin_op", "or"), builder.use("arg")))
            )
        ],
    )
    # `(param_name, field)`
    library.func(
        "field_param",
        ("tup", "str", "field"),
        "expr",
        lambda: [
            library.ret(
                library.call(
                    "expr_param", builder.tuple(library.a(0), builder.field(library.g(library.a(1), "type"), "type"))
                )
            )
        ],
    )
    for name, operator in [
        ("eq", "equals"),
        ("gt", "greater_than"),
        ("gte", "greater_than_equal_to"),
        ("lt", "less_than"),
        ("lte", "less_than_equal_to"),
    ]:
        library.func(
            name + "_field",
            ("tup", "str", "field"),
            "expr",
            lambda operator=operator: [
                library.ret(
                    library.call(
                        "expr_bin_op",
                        builder.tuple(
                            library.call("expr_field", library.a(1)),
                            library.variant("bin_op", operator),
                            library.call("field_param", builder.tuple(library.a(0), library.a(1))),
                        ),
                    )
                )
            ],
        )
    library.func(
        "in_field",
        ("tup", "str", "field"),
        "expr",
        lambda: [
            library.ret(
                library.call(
                    "expr_bin_op",
                    builder.tuple(
                        library.call("expr_field", library.a(1)),
                        library.variant("bin_op", "in"),
                        library.call(
                            "expr_param_list",
                            builder.tuple(
                                library.a(0),
                                library.new_list(
                                    "type",
                                    with_optional(
                                        library, builder.field(library.g(library.a(1), "type"), "type"), library.false()
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            )
        ],
    )
    library.func(
        "set_field",
        ("tup", "str", "field"),
        ("tup", "field", "expr"),
        lambda: [
            library.ret(
                builder.tuple(library.a(1), library.call("field_param", builder.tuple(library.a(0), library.a(1))))
            )
        ],
    )

    # compute types
    library.enum("fn_opt", FUNCTION_OPTIONALITIES)
    for tag in FUNCTION_OPTIONALITIES:
        library.func("fn_opt_" + tag, "()", "fn_opt", lambda tag=tag: [library.ret(library.variant("fn_opt", tag))])
    compute_context, compute_path, compute_arguments = library.a(0), library.a(1), library.a(2)

    def compute_error(*message):
        return context_error(library, compute_context, compute_path, *message)

    def scalar(i, path):
        return library.call(
            "assert_scalar", builder.tuple(library.m(compute_context, "errs"), path, library.get(compute_arguments, i))
        )

    def return_no_binding_types():
        return library.ret(library.new_list("binding_type"))

    def first_type():
        """`args.first().and_then(|a| a.0.first())`'s type as `t`, or return the empty type."""
        return [
            library.if_(library.eq(library.len_(compute_arguments), library.int_(0)), return_no_binding_types()),
            library.if_(
                library.eq(library.len_(library.get(compute_arguments, library.int_(0))), library.int_(0)),
                return_no_binding_types(),
            ),
            builder.let(
                "t",
                builder.field(library.get(library.get(compute_arguments, library.int_(0)), library.int_(0)), "type"),
            ),
        ]

    def first_scalar(then, on_none=None):
        """`args.first().and_then(|a| a.assert_scalar(errs, path))` as `t`."""
        missing = [*(on_none or []), return_no_binding_types()]
        return [
            library.if_(library.eq(library.len_(compute_arguments), library.int_(0)), *missing),
            builder.match_of(
                scalar(library.int_(0), compute_path),
                "t",
                None,
                ("none", builder.sequence(*missing)),
                ("some", builder.sequence(*then())),
            ),
        ]

    def each_scalar(*statements):
        """For each argument that is a scalar: `i`, its path `apath`, its type `at`."""
        return library.range_(
            library.len_(compute_arguments),
            "i",
            builder.let("apath", path_push(library, compute_path, "Arg ", library.to_s(builder.use("i")))),
            builder.match_of(
                scalar(builder.use("i"), builder.use("apath")),
                "at",
                None,
                ("none", builder.sequence()),
                ("some", builder.sequence(*statements)),
            ),
        )

    def non_numeric(type_):
        return library.and_(
            library.not_(library.is_some(library.call("numeric_class", primitive(library, type_)))),
            library.not_(library.is_tag(primitive(library, type_), ["any_null"])),
        )

    def f32_to_f64(type_):
        return library.cond(library.is_tag(primitive(library, type_), ["f32"]), with_prim(library, type_, "f64"), type_)

    def function_optionality_value(optionality, any_, first, parsed):
        return library.match(
            optionality,
            "_",
            [
                ("never", library.false()),
                ("any_arg", any_),
                ("first_arg", first),
                ("always", library.true()),
                ("any_arg_or_parsed", parsed),
            ],
        )

    def compute_type(name, fields, body):
        library.obj("compute_type_" + name, fields, getters=False)
        library.implement_interface("compute_type_" + name, "compute_type", [("compute", body)])

    def merge_general(destination):
        return library.cset(
            destination,
            library.some(
                "type",
                library.match(
                    library.cv(destination),
                    "pt",
                    [
                        (
                            "some",
                            library.call(
                                "check_general_same_type",
                                builder.tuple(
                                    compute_context, builder.use("apath"), builder.use("pt"), builder.use("at")
                                ),
                            ),
                        ),
                        ("none", builder.use("at")),
                    ],
                ),
            ),
        )

    # avg, sum
    compute_type(
        "numeric_agg",
        [("name", "str")],
        lambda: [
            *first_type(),
            library.if_(
                non_numeric(builder.use("t")),
                compute_error(
                    library.inner("name"), " needs a number, but got ", primitive_debug(library, builder.use("t"))
                ),
            ),
            library.ret(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.cond(
                            library.is_tag(primitive(library, builder.use("t")), ["any_float", "f32", "f64"]),
                            library.variant("type_prim", "f64"),
                            library.variant("type_prim", "decimal"),
                        ),
                        library.true(),
                    ),
                )
            ),
        ],
    )
    compute_type("const", [("type", "type")], lambda: [library.ret(one_binding_type(library, library.inner("type")))])
    # max, min
    compute_type(
        "first_opt",
        [("x", "()")],
        lambda: [
            *first_type(),
            library.ret(one_binding_type(library, with_optional(library, builder.use("t"), library.true()))),
        ],
    )
    compute_type(
        "coalesce",
        [("x", "()")],
        lambda: [
            library.cell("out_t", library.none("type")),
            library.cell("all_opt", library.true()),
            each_scalar(
                library.cset("all_opt", library.and_(library.cv("all_opt"), builder.field(builder.use("at"), "opt"))),
                merge_general("out_t"),
            ),
            builder.match_of(
                library.cv("out_t"),
                "ot",
                None,
                (
                    "none",
                    builder.sequence(
                        compute_error("coalesce requires at least one argument"), return_no_binding_types()
                    ),
                ),
                (
                    "some",
                    library.ret(
                        one_binding_type(library, with_optional(library, builder.use("ot"), library.cv("all_opt")))
                    ),
                ),
            ),
        ],
    )
    compute_type(
        "nullif",
        [("x", "()")],
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(compute_arguments), library.int_(2))),
                compute_error("nullif requires exactly 2 arguments"),
                return_no_binding_types(),
            ),
            builder.match_of(
                scalar(library.int_(0), path_push(library, compute_path, "Arg 0")),
                "na",
                None,
                ("none", return_no_binding_types()),
                (
                    "some",
                    builder.match_of(
                        scalar(library.int_(1), path_push(library, compute_path, "Arg 1")),
                        "nb",
                        None,
                        ("none", return_no_binding_types()),
                        (
                            "some",
                            builder.sequence(
                                library.drop(
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            compute_context, compute_path, builder.use("na"), builder.use("nb")
                                        ),
                                    )
                                ),
                                library.ret(
                                    one_binding_type(library, with_optional(library, builder.use("na"), library.true()))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )
    compute_type(
        "str_to_str",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [
                library.if_(
                    library.not_(library.is_tag(primitive(library, builder.use("t")), ["string", "any_null"])),
                    compute_error(
                        "This function requires a string argument, but got ", primitive_debug(library, builder.use("t"))
                    ),
                ),
                library.ret(
                    one_binding_type(library, simple(library, "string", builder.field(builder.use("t"), "opt")))
                ),
            ]
        ),
    )
    compute_type(
        "length",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [
                library.if_(
                    library.not_(library.is_tag(primitive(library, builder.use("t")), ["string", "bytes", "any_null"])),
                    compute_error(
                        "length requires a string or bytes argument, but got ",
                        primitive_debug(library, builder.use("t")),
                    ),
                ),
                library.ret(one_binding_type(library, simple(library, "i32", builder.field(builder.use("t"), "opt")))),
            ]
        ),
    )
    compute_type(
        "abs",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [
                library.if_(
                    library.not_(
                        library.is_tag(
                            primitive(library, builder.use("t")),
                            [
                                "any_int",
                                "any_float",
                                "i8",
                                "i16",
                                "i32",
                                "i64",
                                "u8",
                                "u16",
                                "u32",
                                "u64",
                                "f32",
                                "f64",
                                "any_decimal",
                                "decimal",
                                "any_null",
                            ],
                        )
                    ),
                    compute_error(
                        "abs requires a numeric argument, but got ", primitive_debug(library, builder.use("t"))
                    ),
                ),
                library.ret(one_binding_type(library, f32_to_f64(builder.use("t")))),
            ]
        ),
    )
    compute_type(
        "fixed",
        [("ret", "type_prim"), ("opt", "fn_opt")],
        lambda: [
            library.cell("aopt", library.false()),
            library.cell("first_opt", library.false()),
            library.cell("parsed", library.false()),
            each_scalar(
                library.cset("aopt", library.or_(library.cv("aopt"), builder.field(builder.use("at"), "opt"))),
                library.cset(
                    "parsed",
                    library.or_(
                        library.cv("parsed"),
                        library.not_(library.is_some(library.call("temporal", primitive(library, builder.use("at"))))),
                    ),
                ),
                library.if_(
                    library.eq(builder.use("i"), library.int_(0)),
                    library.cset("first_opt", builder.field(builder.use("at"), "opt")),
                ),
            ),
            library.ret(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.inner("ret"),
                        function_optionality_value(
                            library.inner("opt"),
                            library.cv("aopt"),
                            library.cv("first_opt"),
                            library.or_(library.cv("aopt"), library.cv("parsed")),
                        ),
                    ),
                )
            ),
        ],
    )
    compute_type(
        "same_as_first",
        [("x", "()")],
        lambda: [
            library.cell("aopt", library.false()),
            library.cell("first", library.none("type")),
            each_scalar(
                library.cset("aopt", library.or_(library.cv("aopt"), builder.field(builder.use("at"), "opt"))),
                library.if_(
                    library.not_(library.is_some(library.cv("first"))),
                    library.cset("first", library.some("type", builder.use("at"))),
                ),
            ),
            builder.match_of(
                library.cv("first"),
                "ft",
                None,
                (
                    "none",
                    builder.sequence(
                        compute_error("This function requires at least one argument"), return_no_binding_types()
                    ),
                ),
                (
                    "some",
                    library.ret(
                        one_binding_type(
                            library, f32_to_f64(with_optional(library, builder.use("ft"), library.cv("aopt")))
                        )
                    ),
                ),
            ),
        ],
    )
    compute_type(
        "greatest_least",
        [("x", "()")],
        lambda: [
            library.cell("out_t", library.none("type")),
            each_scalar(merge_general("out_t")),
            builder.match_of(
                library.cv("out_t"),
                "ot",
                None,
                (
                    "none",
                    builder.sequence(
                        compute_error("This function requires at least one argument"), return_no_binding_types()
                    ),
                ),
                ("some", library.ret(one_binding_type(library, builder.use("ot")))),
            ),
        ],
    )
    compute_type(
        "if",
        [("x", "()")],
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(compute_arguments), library.int_(3))),
                compute_error("if requires exactly 3 arguments"),
                return_no_binding_types(),
            ),
            library.call(
                "check_bool",
                builder.tuple(
                    compute_context,
                    path_push(library, compute_path, "Arg 0"),
                    library.get(compute_arguments, library.int_(0)),
                ),
            ),
            builder.match_of(
                scalar(library.int_(1), path_push(library, compute_path, "Arg 1")),
                "ia",
                None,
                ("none", return_no_binding_types()),
                (
                    "some",
                    builder.match_of(
                        scalar(library.int_(2), path_push(library, compute_path, "Arg 2")),
                        "ib",
                        None,
                        ("none", return_no_binding_types()),
                        (
                            "some",
                            library.ret(
                                one_binding_type(
                                    library,
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            compute_context, compute_path, builder.use("ia"), builder.use("ib")
                                        ),
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )
    compute_type(
        "values",
        [("inner", "compute_type")],
        lambda: [
            library.if_(
                library.not_(library.g(compute_context, "in_duplicate_key_update")),
                compute_error(
                    "`values()` can only be used in `on duplicate key update` (elsewhere MariaDB returns null)"
                ),
            ),
            library.ret(
                builder.call(
                    builder.field(library.type_lowered("compute_type"), "compute"),
                    builder.tuple(library.inner("inner"), compute_context, compute_path, compute_arguments),
                )
            ),
        ],
    )
    compute_type(
        "window_value",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [library.ret(one_binding_type(library, with_optional(library, builder.use("t"), library.true())))],
            on_none=[compute_error("This function requires at least one argument")],
        ),
    )
    compute_type(
        "mod",
        [("x", "()")],
        lambda: [
            library.cell("cls", library.none("numeric_class")),
            library.cell("unsigned", library.false()),
            each_scalar(
                builder.match_of(
                    library.call("numeric_class", primitive(library, builder.use("at"))),
                    "c",
                    None,
                    (
                        "none",
                        compute_error(
                            "mod requires numeric arguments, but got ", primitive_debug(library, builder.use("at"))
                        ),
                    ),
                    (
                        "some",
                        builder.sequence(
                            library.cset(
                                "unsigned",
                                library.or_(library.cv("unsigned"), library.is_tag(builder.use("c"), ["unsigned"])),
                            ),
                            library.cset(
                                "cls",
                                library.match(
                                    library.cv("cls"),
                                    "pc",
                                    [
                                        (
                                            "some",
                                            library.cond(
                                                library.lt(
                                                    library.call("numeric_rank", builder.use("pc")),
                                                    library.call("numeric_rank", builder.use("c")),
                                                ),
                                                library.some("numeric_class", builder.use("c")),
                                                library.some("numeric_class", builder.use("pc")),
                                            ),
                                        ),
                                        ("none", library.some("numeric_class", builder.use("c"))),
                                    ],
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "int_t",
                library.cond(
                    library.cv("unsigned"), library.variant("type_prim", "u64"), library.variant("type_prim", "i64")
                ),
            ),
            library.ret(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.match(
                            library.cv("cls"),
                            "mc",
                            [
                                (
                                    "some",
                                    library.match(
                                        builder.use("mc"),
                                        "_",
                                        [
                                            ("float", library.variant("type_prim", "f64")),
                                            ("decimal", library.variant("type_prim", "decimal")),
                                        ],
                                        builder.use("int_t"),
                                    ),
                                ),
                                ("none", builder.use("int_t")),
                            ],
                        ),
                        library.true(),
                    ),
                )
            ),
        ],
    )
    compute_type(
        "date_add",
        [("date_only", "bool")],
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(compute_arguments), library.int_(2))),
                compute_error(
                    "This function takes 2 arguments but got ", library.to_s(library.len_(compute_arguments))
                ),
                return_no_binding_types(),
            ),
            builder.match_of(
                scalar(library.int_(0), path_push(library, compute_path, "Arg 0")),
                "t",
                None,
                ("none", return_no_binding_types()),
                (
                    "some",
                    builder.match_of(
                        library.call("temporal", primitive(library, builder.use("t"))),
                        "tk",
                        None,
                        (
                            "some",
                            library.ret(
                                one_binding_type(
                                    library,
                                    library.cond(
                                        library.and_(
                                            library.is_tag(builder.use("tk"), ["date"]),
                                            library.not_(library.inner("date_only")),
                                        ),
                                        simple(library, "any_datetime", library.true()),
                                        with_optional(library, builder.use("t"), library.true()),
                                    ),
                                )
                            ),
                        ),
                        ("none", library.ret(one_binding_type(library, simple(library, "string", library.true())))),
                    ),
                ),
            ),
        ],
    )
    compute_type(
        "string",
        [("opt", "fn_opt")],
        lambda: [
            library.cell("aopt", library.false()),
            library.cell("first_opt", library.false()),
            library.cell("binary", library.false()),
            each_scalar(
                library.cset("aopt", library.or_(library.cv("aopt"), builder.field(builder.use("at"), "opt"))),
                library.if_(
                    library.eq(builder.use("i"), library.int_(0)),
                    library.cset("first_opt", builder.field(builder.use("at"), "opt")),
                ),
                library.cset(
                    "binary",
                    library.or_(library.cv("binary"), library.is_tag(primitive(library, builder.use("at")), ["bytes"])),
                ),
            ),
            library.ret(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.cond(
                            library.cv("binary"),
                            library.variant("type_prim", "bytes"),
                            library.variant("type_prim", "string"),
                        ),
                        function_optionality_value(
                            library.inner("opt"), library.cv("aopt"), library.cv("first_opt"), library.cv("aopt")
                        ),
                    ),
                )
            ),
        ],
    )

    def ct_new(name, *pairs):
        return library.new("compute_type_" + name, *(pairs or [entry("x", builder.tuple())]))

    for function_name in ["avg", "sum"]:
        library.func(
            "fn_" + function_name,
            "expr",
            "expr",
            lambda function_name=function_name: [
                library.ret(
                    call_of(
                        library.s(function_name),
                        library.new_list("expr", builder.use("arg")),
                        ct_new("numeric_agg", entry("name", library.s(function_name))),
                    )
                )
            ],
        )
    for function_name in ["max", "min"]:
        library.func(
            "fn_" + function_name,
            "expr",
            "expr",
            lambda function_name=function_name: [
                library.ret(
                    call_of(library.s(function_name), library.new_list("expr", builder.use("arg")), ct_new("first_opt"))
                )
            ],
        )
    library.func(
        "fn_count",
        "expr",
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library.s("count"),
                    library.new_list("expr", builder.use("arg")),
                    ct_new("const", entry("type", simple(library, "i64"))),
                )
            )
        ],
    )
    library.func(
        "fn_count_distinct",
        "expr",
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "call",
                    library.mk(
                        "expr_call",
                        entry("func", library.s("count")),
                        entry("args", library.new_list("expr", builder.use("arg"))),
                        entry(
                            "compute_type",
                            library.as_type(ct_new("const", entry("type", simple(library, "i64"))), "compute_type"),
                        ),
                        entry("distinct", library.true()),
                    ),
                )
            )
        ],
    )
    for function_name in ["dense_rank", "rank", "row_number"]:
        library.func(
            "fn_" + function_name,
            "()",
            "expr",
            lambda function_name=function_name: [
                library.ret(
                    call_of(
                        library.s(function_name),
                        library.new_list("expr"),
                        ct_new("const", entry("type", simple(library, "i64"))),
                    )
                )
            ],
        )
    library.func(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [library.ret(call_of(library.s("coalesce"), builder.use("arg"), ct_new("coalesce")))],
    )
    library.func(
        "fn_nullif",
        ("tup", "expr", "expr"),
        "expr",
        lambda: [
            library.ret(
                call_of(library.s("nullif"), library.new_list("expr", library.a(0), library.a(1)), ct_new("nullif"))
            )
        ],
    )
    library.func(
        "fn_str_to_str",
        ("tup", "str", "expr"),
        "expr",
        lambda: [library.ret(call_of(library.a(0), library.new_list("expr", library.a(1)), ct_new("str_to_str")))],
    )
    library.func(
        "fn_length",
        "expr",
        "expr",
        lambda: [
            library.ret(call_of(library.s("length"), library.new_list("expr", builder.use("arg")), ct_new("length")))
        ],
    )
    library.func(
        "fn_abs",
        "expr",
        "expr",
        lambda: [library.ret(call_of(library.s("abs"), library.new_list("expr", builder.use("arg")), ct_new("abs")))],
    )
    library.func(
        "fn_fixed",
        ("tup", "str", ("list", "expr"), "type_prim", "fn_opt"),
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library.a(0), library.a(1), ct_new("fixed", entry("ret", library.a(2)), entry("opt", library.a(3)))
                )
            )
        ],
    )
    for function_name, compute_type_name in [
        ("same_as_first", "same_as_first"),
        ("greatest_least", "greatest_least"),
        ("window_value", "window_value"),
    ]:
        library.func(
            "fn_" + function_name,
            ("tup", "str", ("list", "expr")),
            "expr",
            lambda compute_type_name=compute_type_name: [
                library.ret(call_of(library.a(0), library.a(1), ct_new(compute_type_name)))
            ],
        )
    library.func(
        "fn_if",
        ("tup", "expr", "expr", "expr"),
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library.s("if"), library.new_list("expr", library.a(0), library.a(1), library.a(2)), ct_new("if")
                )
            )
        ],
    )
    library.func(
        "fn_values",
        "expr",
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library.s("values"),
                    library.new_list("expr", builder.use("arg")),
                    ct_new("values", entry("inner", library.as_type(ct_new("same_as_first"), "compute_type"))),
                )
            )
        ],
    )
    library.func(
        "fn_mod",
        ("list", "expr"),
        "expr",
        lambda: [library.ret(call_of(library.s("mod"), builder.use("arg"), ct_new("mod")))],
    )
    library.func(
        "fn_date_add",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [
            builder.let(
                "date_only",
                library.cond(
                    library.lt(library.int_(1), library.len_(library.a(1))),
                    library.match(
                        library.g(library.get(library.a(1), library.int_(1)), "view"),
                        "iv",
                        [("interval", library.call("date_unit", builder.field(builder.use("iv"), "unit")))],
                        library.true(),
                    ),
                    library.true(),
                ),
            ),
            library.ret(
                call_of(library.a(0), library.a(1), ct_new("date_add", entry("date_only", builder.use("date_only"))))
            ),
        ],
    )
    library.func(
        "fn_string",
        ("tup", "str", ("list", "expr"), "fn_opt"),
        "expr",
        lambda: [library.ret(call_of(library.a(0), library.a(1), ct_new("string", entry("opt", library.a(2)))))],
    )
    library.func(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [library.ret(library.as_type(ct_new("const", entry("type", builder.use("arg"))), "compute_type"))],
    )


# ---- `SerialExpr` equality (field defaults)


def declare_equal(library):
    builder = library.builder

    def expr_equal(left, right):
        return library.call("expr_equal", builder.tuple(left, right))

    def option_expr_equal(left, right):
        return library.call("option_expr_equal", builder.tuple(left, right))

    library.func(
        "ubytes_equal",
        ("tup", ("list", "ubyte"), ("list", "ubyte")),
        "bool",
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(library.a(0)), library.len_(library.a(1)))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(library.a(0)),
                "i",
                library.if_(
                    library.not_(
                        library.eq(
                            library.get(library.a(0), builder.use("i")), library.get(library.a(1), builder.use("i"))
                        )
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    library.func(
        "uints_equal",
        ("tup", ("list", "uint"), ("list", "uint")),
        "bool",
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(library.a(0)), library.len_(library.a(1)))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(library.a(0)),
                "i",
                library.if_(
                    library.not_(
                        library.eq(
                            library.get(library.a(0), builder.use("i")), library.get(library.a(1), builder.use("i"))
                        )
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    library.func(
        "exprs_equal",
        ("tup", ("list", "expr"), ("list", "expr")),
        "bool",
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(library.a(0)), library.len_(library.a(1)))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(library.a(0)),
                "i",
                library.if_(
                    library.not_(
                        expr_equal(
                            library.get(library.a(0), builder.use("i")), library.get(library.a(1), builder.use("i"))
                        )
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    left, right = builder.use("x"), builder.use("y")
    payload_equal = {
        "between": lambda: library.and_(
            expr_equal(builder.field(left, "e"), builder.field(right, "e")),
            library.eq(builder.field(left, "negated"), builder.field(right, "negated")),
            expr_equal(builder.field(left, "low"), builder.field(right, "low")),
            expr_equal(builder.field(left, "high"), builder.field(right, "high")),
        ),
        "bin_op": lambda: library.and_(
            expr_equal(builder.field(left, "left"), builder.field(right, "left")),
            enum_equal(library, BINARY_OPERATORS, builder.field(left, "op"), builder.field(right, "op")),
            expr_equal(builder.field(left, "right"), builder.field(right, "right")),
        ),
        "bin_op_chain": lambda: library.and_(
            enum_equal(library, BINARY_OPERATORS, builder.field(left, "op"), builder.field(right, "op")),
            library.call("exprs_equal", builder.tuple(builder.field(left, "exprs"), builder.field(right, "exprs"))),
        ),
        "cast": lambda: library.and_(
            expr_equal(builder.field(left, "e"), builder.field(right, "e")),
            library.call("type_equal", builder.tuple(builder.field(left, "type"), builder.field(right, "type"))),
            library.call(
                "uints_equal", builder.tuple(builder.field(left, "type_args"), builder.field(right, "type_args"))
            ),
        ),
        "collate": lambda: library.and_(
            expr_equal(builder.field(left, "e"), builder.field(right, "e")),
            library.eq(builder.field(left, "collation"), builder.field(right, "collation")),
        ),
        "like": lambda: library.and_(
            expr_equal(builder.field(left, "expr"), builder.field(right, "expr")),
            library.eq(builder.field(left, "negated"), builder.field(right, "negated")),
            expr_equal(builder.field(left, "pattern"), builder.field(right, "pattern")),
            option_expr_equal(builder.field(left, "escape"), builder.field(right, "escape")),
        ),
        "lit_array": lambda: library.call("exprs_equal", builder.tuple(left, right)),
        "prefix_op": lambda: library.and_(
            enum_equal(
                library, [tag for tag, _ in PREFIX_OPERATORS], builder.field(left, "op"), builder.field(right, "op")
            ),
            expr_equal(builder.field(left, "right"), builder.field(right, "right")),
        ),
        "lit_null": lambda: library.call("type_simple_equal", builder.tuple(left, right)),
        "lit_bytes": lambda: library.call("ubytes_equal", builder.tuple(left, right)),
    }

    def tag_equal(tag):
        equal = payload_equal.get(tag, lambda: library.eq(left, right))
        return library.match(library.g(library.a(1), "view"), "y", [(tag, equal())], library.false())

    serial = [tag for tag in SERIAL_TAGS]
    # SerialExpr's PartialEq. A field default is a `SerialExpr` in the crate; an expression without a serial form
    # can't be one, so it compares unequal to everything (the default counts as changed).
    library.func(
        "expr_equal",
        ("tup", "expr", "expr"),
        "bool",
        lambda: [
            library.ret(
                library.match(
                    library.g(library.a(0), "view"), "x", [(tag, tag_equal(tag)) for tag in serial], library.false()
                )
            ),
        ],
    )
    library.func(
        "option_expr_equal",
        ("tup", ("opt", "expr"), ("opt", "expr")),
        "bool",
        lambda: [
            library.ret(
                library.match(
                    library.a(0),
                    "ox",
                    [
                        (
                            "some",
                            library.match(
                                library.a(1),
                                "oy",
                                [("some", expr_equal(builder.use("ox"), builder.use("oy"))), ("none", library.false())],
                            ),
                        ),
                        ("none", library.is_tag(library.a(1), ["none"])),
                    ],
                )
            )
        ],
    )


# ---- a field default's SQL (`column_definition`)


def declare_migration(library):
    builder = library.builder
    # `(migrate_context, path, table_id, field, default expr)` -> the default's SQL (`column_definition` wraps it in
    # `default ( ... )`)
    library.func(
        "migration_default_sql",
        ("tup", "migrate_context", ("list", "str"), "str", "field", "expr"),
        "str",
        lambda: [
            builder.let("ft", library.g(library.a(3), "type")),
            builder.let("tables", library.new_map("str", "table_info")),
            builder.call_method(
                builder.use("tables"),
                "put",
                builder.tuple(
                    library.a(2),
                    library.new(
                        "table_info",
                        entry("sql_name", library.a(2)),
                        entry(
                            "fields",
                            library.new_list(
                                "field_info",
                                library.mk(
                                    "field_info",
                                    entry("field_id", library.g(library.a(3), "id")),
                                    entry("has_default", library.true()),
                                    entry("sql_name", library.g(library.a(3), "id")),
                                    entry("type", builder.field(builder.use("ft"), "type")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "query_context",
                library.call(
                    "query_context_new", builder.tuple(library.g(library.a(0), "errs"), builder.use("tables"))
                ),
            ),
            builder.let(
                "res",
                library.call(
                    "expr_build",
                    builder.tuple(builder.use("query_context"), library.a(1), library.call("scope_new"), library.a(4)),
                ),
            ),
            library.call(
                "check_assignable_expr",
                builder.tuple(
                    library.m(builder.use("query_context"), "errs"),
                    library.a(1),
                    builder.field(builder.use("ft"), "type"),
                    builder.field(builder.use("res"), "type"),
                    library.some("expr", library.a(4)),
                ),
            ),
            library.if_(
                library.lt(library.int_(0), library.len_(library.g(builder.use("query_context"), "args"))),
                context_error(
                    library,
                    builder.use("query_context"),
                    library.a(1),
                    "Default expressions must not have any parameters, but this has ",
                    library.to_s(library.len_(library.g(builder.use("query_context"), "args"))),
                    " parameters",
                ),
            ),
            library.ret(builder.field(builder.use("res"), "sql")),
        ],
    )


def export_pairs(library):
    """The `expr` export record's fields (types, constructors, helpers) for mariadb_query.exports."""
    builder = library.builder

    def function_entry(name):
        return entry(name, builder.field(builder.use("function_" + name), "func"))

    names = (
        [tag for tag, _ in LITERALS]
        + [
            "lit_null",
            "lit_array",
            "expr_paren",
            "expr_star",
            "expr_param",
            "expr_param_list",
            "expr_field",
            "expr_field_ref",
        ]
        + [
            "expr_bin_op",
            "expr_bin_op_chain",
            "expr_prefix_op",
            "expr_between",
            "expr_call",
            "expr_case",
            "expr_cast",
            "expr_collate",
        ]
        + [
            "expr_exists",
            "expr_select",
            "expr_extract",
            "expr_interval",
            "expr_group_concat",
            "expr_like",
            "expr_trim",
            "expr_window",
        ]
        + ["window_over_named", "window_over_spec", "window_frame", "expr_and", "expr_or", "field_param"]
        + ["eq_field", "gt_field", "gte_field", "lt_field", "lte_field", "in_field", "set_field", "compute_type_const"]
        + ["fn_" + name for name in ["avg", "sum", "max", "min", "count", "count_distinct", "dense_rank", "rank"]]
        + ["fn_" + name for name in ["row_number", "coalesce", "nullif", "str_to_str", "length", "abs", "fixed"]]
        + ["fn_" + name for name in ["same_as_first", "greatest_least", "window_value", "if", "values", "mod"]]
        + ["fn_date_add", "fn_string"]
        + ["bin_op_" + tag for tag in BINARY_OPERATORS]
        + ["prefix_op_" + tag for tag, _ in PREFIX_OPERATORS]
        + ["order_" + tag for tag in ORDERS]
        + ["trim_where_" + tag for tag in TRIM_WHERES]
        + ["frame_type_" + tag for tag in FRAME_TYPES]
        + [
            "frame_bound_" + tag
            for tag in ["current_row", "following", "preceding", "unbounded_following", "unbounded_preceding"]
        ]
        + ["fn_opt_" + tag for tag in FUNCTION_OPTIONALITIES]
    )
    return [
        entry("type", library.type_("expr")),
        entry("view_type", library.type_("expr_view")),
        entry("compute_type", library.type_("compute_type")),
        entry("query_context_type", library.type_("query_context")),
        entry("binding_type_type", library.type_("binding_type")),
        entry("trim_where_type", library.type_("trim_where")),
        entry("frame_bound_type", library.type_("frame_bound")),
        entry("window_frame_type", library.type_("window_frame")),
        entry("window_spec", builder.field(builder.use("function_window_spec_new"), "func")),
        *[function_entry(name) for name in names],
    ]
