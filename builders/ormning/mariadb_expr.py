"""good_ormning_mariadb.atz, expression part: the crate's `mariadb/query/expr.rs` (the expression tree, its type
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

from ..source_builder import entry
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
from .mariadb_schema import (
    INTEGERS,
    PRIMITIVES,
    TEMPORAL,
    camel,
    python_numeric_class,
    python_unify,
    table_row,
    table_two,
)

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
    return library.make_record(
        "type",
        entry("opt", optional if optional is not None else library.false()),
        entry(
            "type",
            library.make_record(
                "type_simple", entry("custom", library.none("str")), entry("type", library.variant("type_prim", tag))
            ),
        ),
    )


def simple_of(library, prim_value, optional):
    """A non-custom type of the prim value `prim_value`."""
    return library.make_record(
        "type",
        entry("opt", optional),
        entry(
            "type", library.make_record("type_simple", entry("custom", library.none("str")), entry("type", prim_value))
        ),
    )


def with_optional(library, type_, optional):
    return library.make_record("type", entry("opt", optional), entry("type", library.builder.field(type_, "type")))


def with_prim(library, type_, tag):
    """`type_` with its simple type replaced by the non-custom prim `tag` (opt kept)."""
    return simple(library, tag, library.builder.field(type_, "opt"))


def context_error(library, context, path, *message):
    return error(library, library.call_method(context, "errs"), path, *message)


def map_binding_types(library, list_, function):
    """A new binding type list of `function(element)` (an expr over the element) for each element."""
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
    return library.make_record(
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
    library.object("expr", [("view", "expr_view")])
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
            library.function(
                name + "_" + tag,
                "()",
                name,
                lambda name=name, tag=tag: [library.return_value(library.variant(name, tag))],
            )
    for tag in ["current_row", "unbounded_following", "unbounded_preceding"]:
        library.function(
            "frame_bound_" + tag,
            "()",
            "frame_bound",
            lambda tag=tag: [library.return_value(library.variant("frame_bound", tag))],
        )
    for tag in ["following", "preceding"]:
        library.function(
            "frame_bound_" + tag,
            "expr",
            "frame_bound",
            lambda tag=tag: [library.return_value(library.variant("frame_bound", tag, builder.use("arg")))],
        )
    library.function(
        "bin_op_debug",
        "bin_op",
        "str",
        lambda: [
            library.return_value(
                library.match(builder.use("arg"), "_", [(tag, library.string(camel(tag))) for tag in BINARY_OPERATORS])
            )
        ],
    )
    library.function(
        "order_sql",
        "order",
        "str",
        lambda: [
            library.return_value(library.match(builder.use("arg"), "_", [(tag, library.string(tag)) for tag in ORDERS]))
        ],
    )


# ---- scopes, the context


def declare_context(library):
    builder, module_builder = library.builder, library.module_builder

    library.object("scope", [("entries", ("list", "binding_type")), ("index", ("map", "str", "int_box"))])

    def binding_key(binding):
        return library.concatenate(builder.field(binding, "table_id"), SEPARATOR, builder.field(binding, "id"))

    library.function(
        "scope_new",
        "()",
        "scope",
        lambda: [
            library.return_value(
                library.new(
                    "scope",
                    entry("entries", library.new_list("binding_type")),
                    entry("index", library.new_map("str", "int_box")),
                )
            )
        ],
    )
    # `scope.insert(binding, type)`
    library.function(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            builder.let("key", binding_key(library.argument_element(1))),
            builder.let(
                "entry",
                library.make_record(
                    "binding_type",
                    entry("binding", library.argument_element(1)),
                    entry("type", library.argument_element(2)),
                ),
            ),
            library.if_else(
                builder.call_method(library.accessor(library.argument_element(0), "index"), "has", builder.use("key")),
                [
                    library.list_set(
                        library.accessor(library.argument_element(0), "entries"),
                        module_builder.as_(
                            builder.call_method(
                                library.accessor(library.argument_element(0), "index"), "get", builder.use("key")
                            ),
                            module_builder.types_int(),
                        ),
                        builder.use("entry"),
                    )
                ],
                [
                    builder.call_method(
                        library.accessor(library.argument_element(0), "index"),
                        "put",
                        builder.tuple(
                            builder.use("key"),
                            module_builder.as_(
                                library.length(library.accessor(library.argument_element(0), "entries")),
                                library.type_lowered("int_box"),
                            ),
                        ),
                    ),
                    library.push(library.accessor(library.argument_element(0), "entries"), builder.use("entry")),
                ],
            ),
        ],
    )
    library.function(
        "scope_get",
        ("tup", "scope", "binding"),
        ("opt", "type"),
        lambda: [
            builder.let("key", binding_key(library.argument_element(1))),
            library.if_(
                builder.call_method(library.accessor(library.argument_element(0), "index"), "has", builder.use("key")),
                library.return_value(
                    library.some(
                        "type",
                        builder.field(
                            library.get(
                                library.accessor(library.argument_element(0), "entries"),
                                module_builder.as_(
                                    builder.call_method(
                                        library.accessor(library.argument_element(0), "index"),
                                        "get",
                                        builder.use("key"),
                                    ),
                                    module_builder.types_int(),
                                ),
                            ),
                            "type",
                        ),
                    )
                ),
            ),
            library.return_value(library.none("type")),
        ],
    )
    library.function(
        "scope_clone",
        "scope",
        "scope",
        lambda: [
            builder.let("cloned", library.call("scope_new")),
            library.each(
                library.accessor(builder.use("arg"), "entries"),
                "binding_type",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("cloned"),
                        builder.field(builder.use("binding_type"), "binding"),
                        builder.field(builder.use("binding_type"), "type"),
                    ),
                ),
            ),
            library.return_value(builder.use("cloned")),
        ],
    )
    # `ExprValName`'s Display
    library.function(
        "binding_text",
        "binding",
        "str",
        lambda: [
            library.return_value(
                library.if_value(
                    library.equal(library.arg("table_id"), library.string("")),
                    library.arg("id"),
                    library.concatenate(library.arg("table_id"), ".", library.arg("id")),
                )
            )
        ],
    )

    # `MariadbFieldInfo` (keyed by `field_id` in its table) and `MariadbTableInfo`
    library.record("field_info", [("field_id", "str"), ("has_default", "bool"), ("sql_name", "str"), ("type", "type")])
    library.object("table_info", [("sql_name", "str"), ("fields", ("list", "field_info"))])
    library.function(
        "table_info_field",
        ("tup", "table_info", "str"),
        ("opt", "field_info"),
        lambda: [
            library.each(
                library.accessor(library.argument_element(0), "fields"),
                "field",
                library.if_(
                    library.equal(builder.field(builder.use("field"), "field_id"), library.argument_element(1)),
                    library.return_value(library.some("field_info", builder.use("field"))),
                ),
            ),
            library.return_value(library.none("field_info")),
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
    library.object(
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
        lambda: [library.return_value(library.get(library.inner("errs_cell"), library.int_(0)))],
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
            library.if_else(
                library.less(library.inner("outer_length"), library.length(library.inner("outer"))),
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
            library.return_value(library.sub(library.length(library.inner("query_args")), library.int_(1))),
        ],
    )
    library.function(
        "query_context_new",
        ("tup", "errs", ("map", "str", "table_info")),
        "query_context",
        lambda: [
            library.return_value(
                library.new(
                    "query_context",
                    entry("errs_cell", library.new_list("errs", library.argument_element(0))),
                    entry("expr_parent", library.variant("parent", "other")),
                    entry("in_duplicate_key_update", library.false()),
                    entry("outer", library.new_list("scope")),
                    entry("outer_length", library.int_(0)),
                    entry("args", library.new_list("argument_declaration")),
                    entry("arg_index", library.new_map("str", "int_box")),
                    entry("list_index", library.new_map("str", "int_box")),
                    entry("query_args", library.new_list("query_arg")),
                    entry("table_aliases", library.new_map("str", "str")),
                    entry("tables", library.argument_element(1)),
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
            "custom",
            [
                ("some", library.concatenate("Some(", quoted(library, builder.use("custom")), ")")),
                ("none", library.string("None")),
            ],
        )

    library.function(
        "type_simple_equal",
        ("tup", "type_simple", "type_simple"),
        "bool",
        lambda: [
            library.return_value(
                library.and_(
                    library.call(
                        "option_string_equal",
                        builder.tuple(
                            builder.field(library.argument_element(0), "custom"),
                            builder.field(library.argument_element(1), "custom"),
                        ),
                    ),
                    library.call(
                        "primitive_equal",
                        builder.tuple(
                            builder.field(library.argument_element(0), "type"),
                            builder.field(library.argument_element(1), "type"),
                        ),
                    ),
                )
            )
        ],
    )
    library.function(
        "type_equal",
        ("tup", "type", "type"),
        "bool",
        lambda: [
            library.return_value(
                library.and_(
                    library.equal(
                        builder.field(library.argument_element(0), "opt"),
                        builder.field(library.argument_element(1), "opt"),
                    ),
                    library.call(
                        "type_simple_equal",
                        builder.tuple(
                            builder.field(library.argument_element(0), "type"),
                            builder.field(library.argument_element(1), "type"),
                        ),
                    ),
                )
            )
        ],
    )
    library.function(
        "types_equal",
        ("tup", ("list", "type"), ("list", "type")),
        "bool",
        lambda: [
            library.if_(
                library.not_(
                    library.equal(
                        library.length(library.argument_element(0)), library.length(library.argument_element(1))
                    )
                ),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(library.argument_element(0)),
                "i",
                library.if_(
                    library.not_(
                        library.call(
                            "type_equal",
                            builder.tuple(
                                library.get(library.argument_element(0), builder.use("i")),
                                library.get(library.argument_element(1), builder.use("i")),
                            ),
                        )
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    # `{:?}` of a `Vec<Type>`
    library.function(
        "types_debug",
        ("list", "type"),
        "str",
        lambda: [
            builder.let("parts", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "element_type",
                library.push(builder.use("parts"), library.call("type_debug", builder.use("element_type"))),
            ),
            library.return_value(library.concatenate("[", library.join(builder.use("parts"), ", "), "]")),
        ],
    )
    # `{:?}` of the `Vec<&SimpleSimpleType>` of a binding type list
    library.function(
        "binding_type_primitives_debug",
        ("list", "binding_type"),
        "str",
        lambda: [
            builder.let("parts", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "binding_type",
                library.push(
                    builder.use("parts"), primitive_debug(library, builder.field(builder.use("binding_type"), "type"))
                ),
            ),
            library.return_value(library.concatenate("[", library.join(builder.use("parts"), ", "), "]")),
        ],
    )
    # `ExprType::assert_scalar`
    library.function(
        "assert_scalar",
        ("tup", "errs", ("list", "str"), ("list", "binding_type")),
        ("opt", "type"),
        lambda: [
            library.if_(
                library.not_(library.equal(library.length(library.argument_element(2)), library.int_(1))),
                error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "Select outputs must be scalars, but got result with more than one field: ",
                    library.to_string(library.length(library.argument_element(2))),
                ),
                library.return_value(library.none("type")),
            ),
            library.return_value(
                library.some("type", builder.field(library.get(library.argument_element(2), library.int_(0)), "type"))
            ),
        ],
    )
    library.function(
        "numeric_rank",
        "numeric_class",
        "int",
        lambda: [
            library.return_value(
                library.match(
                    builder.use("arg"),
                    "_",
                    [(numeric_class, library.int_(rank)) for numeric_class, rank in NUMERIC_RANK.items()],
                )
            )
        ],
    )

    def unified_option(unified):
        return (
            library.none("type_prim")
            if unified is None
            else library.call("unified_some", library.variant("type_prim", unified))
        )

    def python_widen(left, right):
        """`general_unify` past `unify_types`: the numeric widening."""
        return None if python_unify(left, right) is not None else python_general_unify(left, right)

    # the widening of a float (`any_float` and `f64` widen alike)
    library.function(
        "widen_float",
        "type_prim",
        ("opt", "type_prim"),
        lambda: [library.return_value(table_row(library, "f64", builder.use("arg"), python_widen, unified_option))],
    )
    library.function(
        "general_unify",
        ("tup", "type_prim", "type_prim"),
        ("opt", "type_prim"),
        lambda: [
            builder.let(
                "unified",
                library.call("unify_types", builder.tuple(library.argument_element(0), library.argument_element(1))),
            ),
            library.if_(library.is_some(builder.use("unified")), library.return_value(builder.use("unified"))),
            library.return_value(
                table_two(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    python_widen,
                    unified_option,
                    {
                        left_tag: library.call("widen_float", library.argument_element(1))
                        for left_tag in ["any_float", "f64"]
                    },
                )
            ),
        ],
    )
    # `unified_type((left, right, unified))`
    library.function(
        "unified_type",
        ("tup", "type", "type", "type_prim"),
        "type",
        lambda: [
            library.if_(
                library.call(
                    "primitive_equal",
                    builder.tuple(library.argument_element(2), primitive(library, library.argument_element(0))),
                ),
                library.return_value(library.argument_element(0)),
            ),
            library.if_(
                library.call(
                    "primitive_equal",
                    builder.tuple(library.argument_element(2), primitive(library, library.argument_element(1))),
                ),
                library.return_value(library.argument_element(1)),
            ),
            library.return_value(
                library.make_record(
                    "type",
                    entry("opt", builder.field(library.argument_element(0), "opt")),
                    entry(
                        "type",
                        library.make_record(
                            "type_simple",
                            entry(
                                "custom",
                                library.match(
                                    builder.field(library.argument_element(0), "type", "custom"),
                                    "custom",
                                    [
                                        ("some", library.some("str", builder.use("custom"))),
                                        ("none", builder.field(library.argument_element(1), "type", "custom")),
                                    ],
                                ),
                            ),
                            entry("type", library.argument_element(2)),
                        ),
                    ),
                )
            ),
        ],
    )
    library.function(
        "check_general_same_type",
        ("tup", "query_context", ("list", "str"), "type", "type"),
        "type",
        lambda: [
            builder.let("left", library.argument_element(2)),
            builder.let("right", library.argument_element(3)),
            builder.match_of(
                library.call(
                    "general_unify",
                    builder.tuple(primitive(library, builder.use("left")), primitive(library, builder.use("right"))),
                ),
                "unified",
                None,
                (
                    "none",
                    builder.sequence(
                        context_error(
                            library,
                            library.argument_element(0),
                            library.argument_element(1),
                            "Operator arms types don't match: left has type ",
                            primitive_debug(library, builder.use("left")),
                            " and right has ",
                            primitive_debug(library, builder.use("right")),
                        ),
                        library.return_value(builder.use("left")),
                    ),
                ),
                (
                    "some",
                    builder.sequence(
                        builder.match_of(
                            builder.field(builder.use("left"), "type", "custom"),
                            "left_custom",
                            builder.sequence(),
                            (
                                "some",
                                builder.match_of(
                                    builder.field(builder.use("right"), "type", "custom"),
                                    "right_custom",
                                    builder.sequence(),
                                    (
                                        "some",
                                        library.if_(
                                            library.not_(
                                                library.equal(builder.use("left_custom"), builder.use("right_custom"))
                                            ),
                                            context_error(
                                                library,
                                                library.argument_element(0),
                                                library.argument_element(1),
                                                "Operator arms custom types don't match: left has type ",
                                                builder.use("left_custom"),
                                                " and right has ",
                                                builder.use("right_custom"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "out",
                            library.call(
                                "unified_type",
                                builder.tuple(builder.use("left"), builder.use("right"), builder.use("unified")),
                            ),
                        ),
                        library.return_value(
                            with_optional(
                                library,
                                builder.use("out"),
                                library.or_(
                                    builder.field(builder.use("left"), "opt"),
                                    builder.field(builder.use("right"), "opt"),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        ],
    )
    library.function(
        "check_general_same",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type"), ("list", "binding_type")),
        ("list", "binding_type"),
        lambda: [
            builder.let("left", library.argument_element(2)),
            builder.let("right", library.argument_element(3)),
            library.if_(
                library.not_(library.equal(library.length(builder.use("left")), library.length(builder.use("right")))),
                context_error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "Operator arms record type lengths don't match: left has ",
                    library.to_string(library.length(builder.use("left"))),
                    " fields and right has ",
                    library.to_string(library.length(builder.use("right"))),
                ),
                library.return_value(builder.use("left")),
            ),
            library.if_(
                library.and_(
                    library.equal(library.length(builder.use("left")), library.int_(1)),
                    library.equal(library.length(builder.use("right")), library.int_(1)),
                ),
                library.return_value(
                    library.new_list(
                        "binding_type",
                        binding_type_retype(
                            library,
                            library.get(builder.use("left"), library.int_(0)),
                            library.call(
                                "check_general_same_type",
                                builder.tuple(
                                    library.argument_element(0),
                                    library.argument_element(1),
                                    builder.field(library.get(builder.use("left"), library.int_(0)), "type"),
                                    builder.field(library.get(builder.use("right"), library.int_(0)), "type"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.let("out", library.new_list("binding_type")),
            library.range_(
                library.length(builder.use("left")),
                "i",
                library.push(
                    builder.use("out"),
                    binding_type_retype(
                        library,
                        library.get(builder.use("left"), builder.use("i")),
                        library.call(
                            "check_general_same_type",
                            builder.tuple(
                                library.argument_element(0),
                                path_push(
                                    library,
                                    library.argument_element(1),
                                    "Record pair ",
                                    library.to_string(builder.use("i")),
                                ),
                                builder.field(library.get(builder.use("left"), builder.use("i")), "type"),
                                builder.field(library.get(builder.use("right"), builder.use("i")), "type"),
                            ),
                        ),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )
    library.function(
        "check_same",
        ("tup", "errs", ("list", "str"), ("list", "binding_type"), ("list", "binding_type")),
        ("opt", "type"),
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.argument_element(0),
                        path_push(library, library.argument_element(1), "Left"),
                        library.argument_element(2),
                    ),
                ),
                "left",
                None,
                ("none", library.return_value(library.none("type"))),
                (
                    "some",
                    builder.match_of(
                        library.call(
                            "assert_scalar",
                            builder.tuple(
                                library.argument_element(0),
                                path_push(library, library.argument_element(1), "Right"),
                                library.argument_element(3),
                            ),
                        ),
                        "right",
                        None,
                        ("none", library.return_value(library.none("type"))),
                        (
                            "some",
                            builder.sequence(
                                library.if_(
                                    library.and_(
                                        library.is_some(builder.field(builder.use("left"), "type", "custom")),
                                        library.is_some(builder.field(builder.use("right"), "type", "custom")),
                                        library.not_(
                                            library.call(
                                                "option_string_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("left"), "type", "custom"),
                                                    builder.field(builder.use("right"), "type", "custom"),
                                                ),
                                            )
                                        ),
                                    ),
                                    error(
                                        library,
                                        library.argument_element(0),
                                        library.argument_element(1),
                                        "Operator arms custom types don't match: left has type ",
                                        custom_debug(builder.field(builder.use("left"), "type", "custom")),
                                        " and right has ",
                                        custom_debug(builder.field(builder.use("right"), "type", "custom")),
                                    ),
                                ),
                                builder.match_of(
                                    library.call(
                                        "unify_types",
                                        builder.tuple(
                                            primitive(library, builder.use("left")),
                                            primitive(library, builder.use("right")),
                                        ),
                                    ),
                                    "unified",
                                    None,
                                    (
                                        "none",
                                        builder.sequence(
                                            error(
                                                library,
                                                library.argument_element(0),
                                                library.argument_element(1),
                                                "Operator arms types don't match: left has type ",
                                                primitive_debug(library, builder.use("left")),
                                                " and right has ",
                                                primitive_debug(library, builder.use("right")),
                                            ),
                                            library.return_value(library.some("type", builder.use("left"))),
                                        ),
                                    ),
                                    (
                                        "some",
                                        builder.sequence(
                                            builder.let(
                                                "out",
                                                library.call(
                                                    "unified_type",
                                                    builder.tuple(
                                                        builder.use("left"),
                                                        builder.use("right"),
                                                        builder.use("unified"),
                                                    ),
                                                ),
                                            ),
                                            library.return_value(
                                                library.some(
                                                    "type",
                                                    with_optional(
                                                        library,
                                                        builder.use("out"),
                                                        library.or_(
                                                            builder.field(builder.use("left"), "opt"),
                                                            builder.field(builder.use("right"), "opt"),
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
    library.function(
        "check_bool",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type")),
        None,
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.call_method(library.argument_element(0), "errs"),
                        library.argument_element(1),
                        library.argument_element(2),
                    ),
                ),
                "scalar",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.if_(
                        library.not_(
                            library.is_tag(primitive(library, builder.use("scalar")), NUMERIC_PRIMITIVES + ["any_null"])
                        ),
                        context_error(
                            library,
                            library.argument_element(0),
                            library.argument_element(1),
                            "Expected a bool or number but got ",
                            primitive_debug(library, builder.use("scalar")),
                        ),
                    ),
                ),
            )
        ],
    )

    # `s.to_ascii_lowercase() == lower` (`lower` lower-case ASCII)
    library.function(
        "string_ascii_case_insensitive_equal",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("left_bytes", builder.call(module_builder.eval_str_utf8(), library.argument_element(0))),
            builder.let("right_bytes", builder.call(module_builder.eval_str_utf8(), library.argument_element(1))),
            library.if_(
                library.not_(
                    library.equal(library.length(builder.use("left_bytes")), library.length(builder.use("right_bytes")))
                ),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(builder.use("left_bytes")),
                "i",
                builder.let("left_byte", byte_to_int(library.get(builder.use("left_bytes"), builder.use("i")))),
                builder.let("right_byte", byte_to_int(library.get(builder.use("right_bytes"), builder.use("i")))),
                library.if_(
                    library.not_(
                        library.or_(
                            library.equal(builder.use("left_byte"), builder.use("right_byte")),
                            library.and_(
                                library.not_(library.less(builder.use("left_byte"), library.int_(65))),
                                library.not_(library.less(library.int_(90), builder.use("left_byte"))),
                                library.equal(
                                    library.add(builder.use("left_byte"), library.int_(32)), builder.use("right_byte")
                                ),
                            ),
                        )
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    library.function(
        "date_unit",
        "str",
        "bool",
        lambda: [
            library.return_value(
                library.or_(
                    *[
                        library.call(
                            "string_ascii_case_insensitive_equal",
                            builder.tuple(builder.use("arg"), library.string(unit)),
                        )
                        for unit in DATE_UNITS
                    ]
                )
            )
        ],
    )
    library.function(
        "to_sql_cast_type",
        "type_prim",
        "str",
        lambda: [
            library.return_value(
                library.match(builder.use("arg"), "_", [(tag, library.string(CAST_TYPE[tag])) for tag in PRIMITIVES])
            )
        ],
    )

    def view(expr):
        return library.accessor(expr, "view")

    library.function(
        "is_sql_literal",
        "expr",
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    view(builder.use("arg")),
                    "payload",
                    [
                        *[(tag, library.true()) for tag in LIT_TAGS],
                        (
                            "lit_array",
                            library.block_value(
                                library.each(
                                    builder.use("payload"),
                                    "element",
                                    library.if_(
                                        library.not_(library.call("is_sql_literal", builder.use("element"))),
                                        library.return_value(library.false()),
                                    ),
                                ),
                                library.true(),
                            ),
                        ),
                        ("paren", library.call("is_sql_literal", builder.use("payload"))),
                        (
                            "prefix_op",
                            library.if_value(
                                library.is_tag(builder.field(builder.use("payload"), "op"), ["minus"]),
                                library.call("is_sql_literal", builder.field(builder.use("payload"), "right")),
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
                    "argument",
                    library.if_(
                        library.call("is_computed", builder.use("argument")),
                        builder.module_builder.return_to(label, library.true()),
                    ),
                ),
                builder.module_builder.return_to(label, library.false()),
            ),
        )

    library.function(
        "is_computed",
        "expr",
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    view(builder.use("arg")),
                    "payload",
                    [
                        ("bin_op", library.is_tag(builder.field(builder.use("payload"), "op"), ARITHMETIC_BITWISE)),
                        (
                            "bin_op_chain",
                            library.is_tag(builder.field(builder.use("payload"), "op"), ARITHMETIC_BITWISE),
                        ),
                        (
                            "prefix_op",
                            library.is_tag(builder.field(builder.use("payload"), "op"), ["minus", "bitwise_not"]),
                        ),
                        ("cast", library.true()),
                        ("extract", library.true()),
                        (
                            "call",
                            library.if_value(
                                library.or_(
                                    *[
                                        library.equal(
                                            builder.field(builder.use("payload"), "func"), library.string(function_name)
                                        )
                                        for function_name in PASS_THROUGH_FUNCTIONS
                                    ]
                                ),
                                any_computed(builder.field(builder.use("payload"), "args")),
                                library.true(),
                            ),
                        ),
                        (
                            "case",
                            library.or_(
                                library.block_value(
                                    library.each(
                                        builder.field(builder.use("payload"), "conditions"),
                                        "condition",
                                        library.if_(
                                            library.call("is_computed", builder.field(builder.use("condition"), "res")),
                                            library.return_value(library.true()),
                                        ),
                                    ),
                                    library.false(),
                                ),
                                library.match(
                                    builder.field(builder.use("payload"), "else_"),
                                    "else_expr",
                                    [
                                        ("some", library.call("is_computed", builder.use("else_expr"))),
                                        ("none", library.false()),
                                    ],
                                ),
                            ),
                        ),
                        ("paren", library.call("is_computed", builder.use("payload"))),
                        ("collate", library.call("is_computed", builder.field(builder.use("payload"), "e"))),
                        ("window", library.call("is_computed", builder.field(builder.use("payload"), "expr"))),
                        # `s.returning.len() == 1 && is_computed(&s.returning[0].e)`, over the statement (phase B2)
                        ("select", library.call("select_computed", builder.use("payload"))),
                    ],
                    library.false(),
                )
            )
        ],
    )
    # `check_assignable`'s `literal`: an integer literal's value; a u64 beyond i64 holds no value here, which
    # decides every destination the same as the value would (only u64 holds it, `numeric_assignable` agrees)
    library.function(
        "int_literal",
        "expr",
        ("opt", "long"),
        lambda: [
            library.return_value(
                library.match(
                    view(builder.use("arg")),
                    "payload",
                    [
                        *[
                            (
                                tag,
                                library.some(
                                    "long", module_builder.as_(builder.use("payload"), module_builder.types_long())
                                ),
                            )
                            for tag in ["lit_i16", "lit_i32", "lit_any_int", "lit_i64", "lit_u32"]
                        ],
                        (
                            "lit_u64",
                            library.if_value(
                                library.less(builder.use("payload"), library.long(0)),
                                library.none("long"),
                                library.some("long", builder.use("payload")),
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

    library.function(
        "nonzero_literal",
        "expr",
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    view(builder.use("arg")),
                    "payload",
                    [
                        *[
                            (tag, library.not_(library.equal(builder.use("payload"), zero_of(spec))))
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
                        ("lit_any_decimal", library.call("decimal_nonzero", builder.use("payload"))),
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
        return byte_to_int(library.get(builder.use("bytes"), i))

    def is_digit(byte):
        return library.and_(
            library.not_(library.less(byte, character_code("0"))), library.not_(library.less(character_code("9"), byte))
        )

    def has_more():
        return library.less(library.cell_value("i"), builder.use("length"))

    def advance():
        return library.cell_set("i", library.add(library.cell_value("i"), library.int_(1)))

    def scan_digits(int_part):
        label = library.label("digits")
        return builder.module_builder.labeled(
            label,
            builder.module_builder.loop(
                builder.sequence(
                    library.if_(library.not_(has_more()), builder.module_builder.return_label(label)),
                    builder.let("character", byte_at(library.cell_value("i"))),
                    library.if_(
                        library.not_(is_digit(builder.use("character"))), builder.module_builder.return_label(label)
                    ),
                    library.cell_set("any_digit", library.true()),
                    *(
                        [
                            library.cell_set(
                                "integer_length", library.add(library.cell_value("integer_length"), library.int_(1))
                            )
                        ]
                        if int_part
                        else []
                    ),
                    library.push(builder.use("digits"), library.sub(builder.use("character"), character_code("0"))),
                    advance(),
                )
            ),
        )

    library.function(
        "decimal_nonzero",
        "str",
        "bool",
        lambda: [
            builder.let("bytes", builder.call(module_builder.eval_str_utf8(), builder.use("arg"))),
            builder.let("length", library.length(builder.use("bytes"))),
            library.cell("i", library.int_(0)),
            library.if_(
                library.and_(
                    has_more(),
                    library.or_(
                        library.equal(byte_at(library.cell_value("i")), character_code("+")),
                        library.equal(byte_at(library.cell_value("i")), character_code("-")),
                    ),
                ),
                advance(),
            ),
            builder.let(
                "rest", library.call("utf8_slice", builder.tuple(builder.use("bytes"), library.cell_value("i")))
            ),
            library.if_(
                library.or_(
                    *[
                        library.call(
                            "string_ascii_case_insensitive_equal",
                            builder.tuple(builder.use("rest"), library.string(word)),
                        )
                        for word in ["inf", "infinity", "nan"]
                    ]
                ),
                library.return_value(library.true()),
            ),
            builder.let("digits", library.new_list("int")),
            library.cell("integer_length", library.int_(0)),
            library.cell("any_digit", library.false()),
            scan_digits(True),
            library.if_(
                library.and_(has_more(), library.equal(byte_at(library.cell_value("i")), character_code("."))),
                advance(),
                scan_digits(False),
            ),
            library.if_(library.not_(library.cell_value("any_digit")), library.return_value(library.false())),
            library.cell("exponent", library.long(0)),
            library.if_(
                library.and_(
                    has_more(),
                    library.or_(
                        library.equal(byte_at(library.cell_value("i")), character_code("e")),
                        library.equal(byte_at(library.cell_value("i")), character_code("E")),
                    ),
                ),
                advance(),
                library.cell("negative", library.false()),
                library.if_(
                    library.and_(
                        has_more(),
                        library.or_(
                            library.equal(byte_at(library.cell_value("i")), character_code("+")),
                            library.equal(byte_at(library.cell_value("i")), character_code("-")),
                        ),
                    ),
                    library.cell_set("negative", library.equal(byte_at(library.cell_value("i")), character_code("-"))),
                    advance(),
                ),
                library.cell("exponent_digit", library.false()),
                builder.module_builder.labeled(
                    "exponent_digits",
                    builder.module_builder.loop(
                        builder.sequence(
                            library.if_(
                                library.not_(has_more()), builder.module_builder.return_label("exponent_digits")
                            ),
                            builder.let("character", byte_at(library.cell_value("i"))),
                            library.if_(
                                library.not_(is_digit(builder.use("character"))),
                                builder.module_builder.return_label("exponent_digits"),
                            ),
                            library.cell_set("exponent_digit", library.true()),
                            # saturates: beyond any exponent that matters
                            library.if_(
                                library.less(library.cell_value("exponent"), library.long(1000000000)),
                                library.cell_set(
                                    "exponent",
                                    library.add(
                                        module_builder.operator_mul(library.cell_value("exponent"), library.long(10)),
                                        module_builder.as_(
                                            library.sub(builder.use("character"), character_code("0")),
                                            module_builder.types_long(),
                                        ),
                                    ),
                                ),
                            ),
                            advance(),
                        )
                    ),
                ),
                library.if_(library.not_(library.cell_value("exponent_digit")), library.return_value(library.false())),
                library.if_(
                    library.cell_value("negative"),
                    library.cell_set("exponent", library.sub(library.long(0), library.cell_value("exponent"))),
                ),
            ),
            library.if_(has_more(), library.return_value(library.false())),
            # the first nonzero digit and its power of ten
            library.cell("first", library.int_(-1)),
            builder.module_builder.labeled(
                "first_nonzero",
                library.range_(
                    library.length(builder.use("digits")),
                    "j",
                    library.if_(
                        library.not_(
                            library.equal(library.get(builder.use("digits"), builder.use("j")), library.int_(0))
                        ),
                        library.cell_set("first", builder.use("j")),
                        builder.module_builder.return_label("first_nonzero"),
                    ),
                ),
            ),
            library.if_(
                library.less(library.cell_value("first"), library.int_(0)), library.return_value(library.false())
            ),
            builder.let(
                "power",
                library.add(
                    module_builder.as_(
                        library.sub(
                            library.sub(library.cell_value("integer_length"), library.int_(1)),
                            library.cell_value("first"),
                        ),
                        module_builder.types_long(),
                    ),
                    library.cell_value("exponent"),
                ),
            ),
            library.if_(library.less(library.long(-324), builder.use("power")), library.return_value(library.true())),
            library.if_(library.less(builder.use("power"), library.long(-324)), library.return_value(library.false())),
            # at 10^-324: nonzero when the digits exceed 2^-1075's
            builder.let("half", builder.call(module_builder.eval_str_utf8(), library.string(half))),
            library.range_(
                library.length(builder.use("half")),
                "half_index",
                builder.let(
                    "half_digit",
                    library.sub(
                        byte_to_int(library.get(builder.use("half"), builder.use("half_index"))), character_code("0")
                    ),
                ),
                builder.let("digit_index", library.add(library.cell_value("first"), builder.use("half_index"))),
                builder.let(
                    "digit",
                    library.if_value(
                        library.less(builder.use("digit_index"), library.length(builder.use("digits"))),
                        library.get(builder.use("digits"), builder.use("digit_index")),
                        library.int_(0),
                    ),
                ),
                library.if_(
                    library.less(builder.use("half_digit"), builder.use("digit")), library.return_value(library.true())
                ),
                library.if_(
                    library.less(builder.use("digit"), builder.use("half_digit")), library.return_value(library.false())
                ),
            ),
            # equal so far: greater when any further digit is nonzero
            library.range_(
                library.length(builder.use("digits")),
                "later_index",
                library.if_(
                    library.and_(
                        library.not_(
                            library.less(
                                builder.use("later_index"),
                                library.add(library.cell_value("first"), library.length(builder.use("half"))),
                            )
                        ),
                        library.not_(
                            library.equal(
                                library.get(builder.use("digits"), builder.use("later_index")), library.int_(0)
                            )
                        ),
                    ),
                    library.return_value(library.true()),
                ),
            ),
            library.return_value(library.false()),
        ],
    )
    # the text of the bytes from `start`
    library.function(
        "utf8_slice",
        ("tup", ("list", "byte"), "int"),
        "str",
        lambda: [
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.range_(
                library.sub(library.length(library.argument_element(0)), library.argument_element(1)),
                "i",
                library.push(
                    builder.use("out"),
                    library.get(
                        library.argument_element(0), library.add(library.argument_element(1), builder.use("i"))
                    ),
                ),
            ),
            library.return_value(library.call("utf8", builder.use("out"))),
        ],
    )

    # `check_assignable` over a built expression and its source
    library.function(
        "check_assignable_expr",
        ("tup", "errs", ("list", "str"), "type", ("list", "binding_type"), ("opt", "expr")),
        None,
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.argument_element(0), library.argument_element(1), library.argument_element(3)
                    ),
                ),
                "scalar",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.call(
                        "check_assignable",
                        builder.tuple(
                            library.argument_element(0),
                            library.argument_element(1),
                            library.argument_element(2),
                            builder.use("scalar"),
                            library.match(
                                library.argument_element(4),
                                "source",
                                [
                                    ("some", library.call("is_computed", builder.use("source"))),
                                    ("none", library.false()),
                                ],
                            ),
                            library.match(
                                library.argument_element(4),
                                "source",
                                [
                                    ("some", library.call("int_literal", builder.use("source"))),
                                    ("none", library.none("long")),
                                ],
                            ),
                            library.match(
                                library.argument_element(4),
                                "source",
                                [
                                    ("some", library.call("is_sql_literal", builder.use("source"))),
                                    ("none", library.false()),
                                ],
                            ),
                        ),
                    ),
                ),
            )
        ],
    )
    library.function(
        "check_limit_arg",
        ("tup", "query_context", ("list", "str"), "expr"),
        None,
        lambda: [
            library.if_(
                library.not_(
                    library.is_tag(
                        view(library.argument_element(2)),
                        ["param", "lit_any_int", "lit_i16", "lit_i32", "lit_i64", "lit_u32", "lit_u64"],
                    )
                ),
                context_error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "MariaDB only accepts integer literals or parameters in `limit` and `offset`",
                ),
            )
        ],
    )
    library.function(
        "check_limit_type",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type")),
        None,
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.call_method(library.argument_element(0), "errs"),
                        library.argument_element(1),
                        library.argument_element(2),
                    ),
                ),
                "scalar",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.if_(
                        library.or_(
                            library.not_(library.is_tag(primitive(library, builder.use("scalar")), INTEGERS)),
                            builder.field(builder.use("scalar"), "opt"),
                        ),
                        context_error(
                            library,
                            library.argument_element(0),
                            library.argument_element(1),
                            "Limits must be non-optional integers, but the expression has type ",
                            library.call("type_debug", builder.use("scalar")),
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

    library.function(
        "string_has_byte",
        ("tup", "str", "int"),
        "bool",
        lambda: [
            library.each(
                builder.call(module_builder.eval_str_utf8(), library.argument_element(0)),
                "byte",
                library.if_(
                    library.equal(byte_to_int(builder.use("byte")), library.argument_element(1)),
                    library.return_value(library.true()),
                ),
            ),
            library.return_value(library.false()),
        ],
    )
    digits = "0123456789abcdef"
    # `hex::encode` of a string's UTF-8 bytes
    library.function(
        "string_hex",
        "str",
        "str",
        lambda: [
            builder.let("hex_digits", builder.call(module_builder.eval_str_utf8(), builder.string(digits))),
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.each(
                builder.call(module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.let("byte_value", byte_to_int(builder.use("byte"))),
                builder.let(
                    "unsigned_byte",
                    library.if_value(
                        library.less(builder.use("byte_value"), library.int_(0)),
                        library.add(builder.use("byte_value"), library.int_(256)),
                        builder.use("byte_value"),
                    ),
                ),
                library.push(
                    builder.use("out"),
                    library.get(
                        builder.use("hex_digits"),
                        module_builder.operator_div(builder.use("unsigned_byte"), library.int_(16)),
                    ),
                ),
                library.push(
                    builder.use("out"),
                    library.get(
                        builder.use("hex_digits"),
                        module_builder.operator_mod(builder.use("unsigned_byte"), library.int_(16)),
                    ),
                ),
            ),
            library.return_value(library.call("utf8", builder.use("out"))),
        ],
    )
    # A string literal's SQL (the crate's `Expr::LitString` build).
    library.function(
        "lit_string_sql",
        ("tup", "errs", ("list", "str"), "str"),
        "str",
        lambda: [
            library.if_(
                library.call("string_has_byte", builder.tuple(library.argument_element(2), library.int_(ord(MARKER)))),
                error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "String literals can't contain the character \\u{1}",
                ),
            ),
            library.if_(
                library.call("string_has_byte", builder.tuple(library.argument_element(2), library.int_(ord("\\")))),
                library.return_value(
                    library.concatenate("_utf8mb4 x'", library.call("string_hex", library.argument_element(2)), "'")
                ),
            ),
            library.return_value(
                library.concatenate(
                    "'",
                    library.call(
                        "string_replace",
                        builder.tuple(library.argument_element(2), library.string("'"), library.string("''")),
                    ),
                    "'",
                )
            ),
        ],
    )
    # `u64` text of a long's bits
    library.function(
        "u64_text",
        "long",
        "str",
        lambda: [
            library.if_(
                library.not_(library.less(builder.use("arg"), library.long(0))),
                library.return_value(library.to_string(builder.use("arg"))),
            ),
            # bits + 2^64 = (arg - i64::MIN) + 2^63
            builder.let("shifted", library.sub(builder.use("arg"), big_long(library, -(1 << 63)))),
            library.cell(
                "quotient",
                library.add(
                    module_builder.operator_div(builder.use("shifted"), library.long(10)),
                    big_long(library, (1 << 63) // 10),
                ),
            ),
            library.cell(
                "remainder",
                library.add(
                    module_builder.operator_mod(builder.use("shifted"), library.long(10)), library.long((1 << 63) % 10)
                ),
            ),
            library.if_(
                library.not_(library.less(library.cell_value("remainder"), library.long(10))),
                library.cell_set("quotient", library.add(library.cell_value("quotient"), library.long(1))),
                library.cell_set("remainder", library.sub(library.cell_value("remainder"), library.long(10))),
            ),
            library.return_value(
                library.concatenate(
                    library.to_string(library.cell_value("quotient")),
                    library.to_string(library.cell_value("remainder")),
                )
            ),
        ],
    )

    def pad(value, width):
        return library.call("pad_long", builder.tuple(value, library.int_(width)))

    # chrono's `%Y-%m-%d %H:%M:%S%.6f` of a naive time in microseconds since the epoch
    library.function(
        "datetime_microseconds_text",
        "long",
        "str",
        lambda: [
            builder.let("truncated_milliseconds", module_builder.operator_div(builder.use("arg"), library.long(1000))),
            builder.let(
                "milliseconds",
                library.if_value(
                    library.and_(
                        library.less(builder.use("arg"), library.long(0)),
                        library.not_(
                            library.equal(
                                module_builder.operator_mul(builder.use("truncated_milliseconds"), library.long(1000)),
                                builder.use("arg"),
                            )
                        ),
                    ),
                    library.sub(builder.use("truncated_milliseconds"), library.long(1)),
                    builder.use("truncated_milliseconds"),
                ),
            ),
            builder.let(
                "microsecond_remainder",
                library.sub(
                    builder.use("arg"), module_builder.operator_mul(builder.use("milliseconds"), library.long(1000))
                ),
            ),
            builder.let("civil", library.call("civil_of_milliseconds", builder.use("milliseconds"))),
            library.return_value(
                library.concatenate(
                    pad(builder.field(builder.use("civil"), "year"), 4),
                    "-",
                    pad(builder.field(builder.use("civil"), "month"), 2),
                    "-",
                    pad(builder.field(builder.use("civil"), "day"), 2),
                    " ",
                    pad(builder.field(builder.use("civil"), "hour"), 2),
                    ":",
                    pad(builder.field(builder.use("civil"), "minute"), 2),
                    ":",
                    pad(builder.field(builder.use("civil"), "second"), 2),
                    ".",
                    pad(
                        library.add(
                            module_builder.operator_mul(
                                builder.field(builder.use("civil"), "millisecond"), library.long(1000)
                            ),
                            builder.use("microsecond_remainder"),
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
    context, path, scope = library.argument_element(0), library.argument_element(1), library.argument_element(2)

    def build(build_context, build_path, build_scope, expr):
        return library.call("expr_build", builder.tuple(build_context, build_path, build_scope, expr))

    def sub(name, expr, *segments):
        """`let name = build(expr)` under the path segments `segments` (cat parts)."""
        return builder.let(name, build(context, path_push(library, path, *segments), scope, expr))

    def return_one(tag, sql, optional=None):
        return library.return_value(built(library, one_binding_type(library, simple(library, tag, optional)), sql))

    def return_tokens(types, tokens):
        return library.return_value(built(library, types, text(library, tokens)))

    def float_check(payload):
        return library.if_(
            library.not_(
                library.equal(
                    builder.field(library.call("float_digits", library.to_string(payload)), "special"),
                    library.string(""),
                )
            ),
            context_error(
                library,
                context,
                path,
                "MariaDB doesn't have NaN or infinite floats, but got ",
                library.call("float_display", library.to_string(payload)),
            ),
        )

    def lit_case(tag):
        payload = builder.use("payload")
        if tag == "lit_bool":
            return return_one("bool", library.if_value(payload, library.string("true"), library.string("false")))
        if tag == "lit_any_int":
            fits = library.and_(
                library.not_(library.less(payload, library.long(-(1 << 31)))),
                library.less(payload, library.long(1 << 31)),
            )
            return library.return_value(
                built(
                    library,
                    one_binding_type(
                        library,
                        simple_of(
                            library,
                            library.if_value(
                                library.and_(library.less(payload, library.long(0)), fits),
                                library.variant("type_prim", "i32"),
                                library.if_value(
                                    fits, library.variant("type_prim", "any_int"), library.variant("type_prim", "i64")
                                ),
                            ),
                            library.false(),
                        ),
                    ),
                    library.to_string(payload),
                )
            )
        if tag == "lit_any_decimal":
            return return_one("any_decimal", payload)
        if tag == "lit_any_float":
            return builder.sequence(
                float_check(payload), return_one("any_float", library.call("float_exp", library.to_string(payload)))
            )
        if tag in ("lit_i16", "lit_i32", "lit_i64", "lit_u32"):
            return return_one(tag[4:], library.to_string(payload))
        if tag == "lit_u64":
            return return_one("u64", library.call("u64_text", payload))
        if tag == "lit_f32":
            return builder.sequence(
                float_check(payload),
                return_one(
                    "f32",
                    library.concatenate("cast(", library.call("float_exp", library.to_string(payload)), " as float)"),
                ),
            )
        if tag == "lit_f64":
            return builder.sequence(
                float_check(payload), return_one("f64", library.call("float_exp", library.to_string(payload)))
            )
        if tag == "lit_string":
            return return_one(
                "string",
                library.call("lit_string_sql", builder.tuple(library.call_method(context, "errs"), path, payload)),
            )
        if tag == "lit_bytes":
            return return_one("bytes", library.concatenate("x'", library.call("bytes_hex", payload), "'"))
        if tag == "lit_datetime":
            return return_one(
                "datetime", library.concatenate("timestamp '", library.call("datetime_microseconds_text", payload), "'")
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
                    library.call("lit_string_sql", builder.tuple(library.call_method(context, "errs"), path, payload)),
                ),
                library.return_value(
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
                library.equal(library.length(payload), library.int_(0)),
                context_error(library, context, path, "MariaDB doesn't allow empty lists"),
            ),
            *row_body(library, context, path, scope, payload),
        )

    def local_binding(name):
        return library.make_record("binding", entry("id", name), entry("table_id", library.string("")))

    def marker(*parts):
        return library.concatenate(MARKER, *parts, MARKER)

    def parameter_case():
        payload = builder.use("payload")
        name = builder.field(payload, "name")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            builder.let("parameter_path", path_push(library, path, "Param (", name, ")")),
            builder.let("parameter_type", builder.field(payload, "type")),
            library.if_(
                builder.call_method(library.accessor(context, "list_index"), "has", name),
                context_error(
                    library,
                    context,
                    builder.use("parameter_path"),
                    "Parameter ",
                    name,
                    " is used both as a list and as a single value",
                ),
            ),
            library.if_else(
                builder.call_method(library.accessor(context, "arg_index"), "has", name),
                [
                    builder.let(
                        "previous_type",
                        library.get(
                            builder.field(
                                library.get(
                                    library.accessor(context, "args"),
                                    module_builder.as_(
                                        builder.call_method(library.accessor(context, "arg_index"), "get", name),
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
                            library.call(
                                "type_equal", builder.tuple(builder.use("parameter_type"), builder.use("previous_type"))
                            )
                        ),
                        context_error(
                            library,
                            context,
                            builder.use("parameter_path"),
                            "Parameter ",
                            name,
                            " specified with multiple types: ",
                            library.call("type_debug", builder.use("parameter_type")),
                            ", ",
                            library.call("type_debug", builder.use("previous_type")),
                        ),
                    ),
                ],
                [
                    builder.call_method(
                        library.accessor(context, "arg_index"),
                        "put",
                        builder.tuple(
                            name,
                            module_builder.as_(
                                library.length(library.accessor(context, "args")), library.type_lowered("int_box")
                            ),
                        ),
                    ),
                    library.push(
                        library.accessor(context, "args"),
                        library.make_record(
                            "argument_declaration",
                            entry("name", name),
                            entry("list", library.false()),
                            entry("types", library.new_list("type", builder.use("parameter_type"))),
                        ),
                    ),
                ],
            ),
            builder.let(
                "query_argument_index",
                library.call_method(context, "push_query_arg", library.variant("query_arg", "single", name)),
            ),
            builder.let("marker", marker(library.to_string(builder.use("query_argument_index")))),
            library.if_else(
                library.is_tag(primitive(library, builder.use("parameter_type")), ["decimal"]),
                [
                    tokens_push(library, builder.use("out"), "cast("),
                    tokens_push(library, builder.use("out"), builder.use("marker")),
                    tokens_push(library, builder.use("out"), "as decimal(65, 30))"),
                ],
                [tokens_push(library, builder.use("out"), builder.use("marker"))],
            ),
            return_tokens(
                library.new_list(
                    "binding_type",
                    library.make_record(
                        "binding_type",
                        entry("binding", local_binding(name)),
                        entry("type", builder.use("parameter_type")),
                    ),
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
            builder.let("parameter_path", path_push(library, path, "Param list (", name, ")")),
            library.if_(
                library.not_(library.is_tag(builder.use("parent"), ["in_list"])),
                context_error(
                    library,
                    context,
                    builder.use("parameter_path"),
                    "List parameters can only be used as the list in `in (...)` or `not in (...)`",
                ),
            ),
            library.if_(
                library.not_(
                    library.call(
                        "list_param_values", builder.tuple(context, builder.use("parameter_path"), name, types)
                    )
                ),
                library.return_value(empty_built(library)),
            ),
            builder.let("width", library.length(types)),
            builder.let("templates", library.call("list_param_templates", types)),
            builder.let(
                "template",
                library.if_value(
                    library.equal(builder.use("width"), library.int_(1)),
                    library.join(builder.use("templates"), ""),
                    library.concatenate("(", library.join(builder.use("templates"), ", "), ")"),
                ),
            ),
            builder.let(
                "query_argument_index",
                library.call_method(
                    context,
                    "push_query_arg",
                    library.variant(
                        "query_arg",
                        "list",
                        library.make_record(
                            "query_arg_list",
                            entry("name", name),
                            entry("template", builder.use("template")),
                            entry("width", builder.use("width")),
                        ),
                    ),
                ),
            ),
            tokens_push(
                library, builder.use("out"), marker("L", library.to_string(builder.use("query_argument_index")))
            ),
            builder.let("result_types", library.new_list("binding_type")),
            library.each(
                types,
                "parameter_type",
                library.push(
                    builder.use("result_types"),
                    library.make_record(
                        "binding_type",
                        entry("binding", local_binding(name)),
                        entry("type", builder.use("parameter_type")),
                    ),
                ),
            ),
            return_tokens(builder.use("result_types"), builder.use("out")),
        )

    def field_ref_debug(field_reference):
        return library.concatenate(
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
                library.accessor(scope, "entries"),
                "scope_entry",
                library.if_(
                    library.equal(builder.field(builder.use("scope_entry"), "binding", "id"), field_id),
                    library.push(builder.use("found_list"), builder.field(builder.use("scope_entry"), "type")),
                ),
            )

        return builder.sequence(
            builder.let("name", library.make_record("binding", entry("id", field_id), entry("table_id", table_id))),
            library.cell("found", library.call("scope_get", builder.tuple(scope, builder.use("name")))),
            library.if_(
                library.not_(library.is_some(library.cell_value("found"))),
                builder.module_builder.labeled(
                    "outer_search",
                    outer_scopes_reversed(
                        library,
                        context,
                        "outer_scope",
                        builder.match_of(
                            library.call("scope_get", builder.tuple(builder.use("outer_scope"), builder.use("name"))),
                            "outer_type",
                            None,
                            (
                                "some",
                                builder.sequence(
                                    library.cell_set("found", library.some("type", builder.use("outer_type"))),
                                    builder.module_builder.return_label("outer_search"),
                                ),
                            ),
                            ("none", builder.sequence()),
                        ),
                    ),
                ),
            ),
            builder.let(
                "field_type",
                library.match(
                    library.cell_value("found"),
                    "found_type",
                    [
                        ("some", builder.use("found_type")),
                        (
                            "none",
                            library.block_value(
                                library.if_(
                                    library.not_(library.equal(table_id, library.string(""))),
                                    builder.let("available", library.new_list("str")),
                                    library.each(
                                        library.accessor(scope, "entries"),
                                        "scope_entry",
                                        library.push(
                                            builder.use("available"),
                                            library.call(
                                                "binding_text", builder.field(builder.use("scope_entry"), "binding")
                                            ),
                                        ),
                                    ),
                                    builder.let("sorted", library.call("strings_sorted", builder.use("available"))),
                                    builder.let("quoted", library.new_list("str")),
                                    library.each(
                                        builder.use("sorted"),
                                        "available_name",
                                        library.push(
                                            builder.use("quoted"), quoted(library, builder.use("available_name"))
                                        ),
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
                                    library.return_value(empty_built(library)),
                                ),
                                builder.let("found_list", library.new_list("type")),
                                collect(scope),
                                library.if_(
                                    library.equal(library.length(builder.use("found_list")), library.int_(0)),
                                    builder.module_builder.labeled(
                                        "outer_collect",
                                        outer_scopes_reversed(
                                            library,
                                            context,
                                            "outer_collect_scope",
                                            collect(builder.use("outer_collect_scope")),
                                            library.if_(
                                                library.less(
                                                    library.int_(0), library.length(builder.use("found_list"))
                                                ),
                                                builder.module_builder.return_label("outer_collect"),
                                            ),
                                        ),
                                    ),
                                ),
                                library.if_(
                                    library.less(library.int_(1), library.length(builder.use("found_list"))),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Field ",
                                        quoted(library, field_id),
                                        " is ambiguous (found in multiple tables)",
                                    ),
                                    library.return_value(empty_built(library)),
                                ),
                                library.if_(
                                    library.equal(library.length(builder.use("found_list")), library.int_(0)),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Field ",
                                        quoted(library, field_id),
                                        " not found in any table",
                                    ),
                                    library.return_value(empty_built(library)),
                                ),
                                library.get(builder.use("found_list"), library.int_(0)),
                            ),
                        ),
                    ],
                ),
            ),
            builder.let("out", new_tokens(library)),
            library.if_else(
                library.equal(table_id, library.string("")),
                [tokens_push_identifier(library, builder.use("out"), field_id)],
                [
                    builder.let("aliases", library.accessor(context, "table_aliases")),
                    builder.let("aliased", builder.call_method(builder.use("aliases"), "has", table_id)),
                    builder.let(
                        "real_table",
                        library.if_value(
                            builder.use("aliased"),
                            builder.call_method(builder.use("aliases"), "get", table_id),
                            table_id,
                        ),
                    ),
                    library.if_else(
                        builder.call_method(library.accessor(context, "tables"), "has", builder.use("real_table")),
                        [
                            builder.let(
                                "info",
                                builder.call_method(
                                    library.accessor(context, "tables"), "get", builder.use("real_table")
                                ),
                            ),
                            tokens_push_identifier(
                                library,
                                builder.use("out"),
                                library.if_value(
                                    builder.use("aliased"), table_id, library.accessor(builder.use("info"), "sql_name")
                                ),
                            ),
                            tokens_push(library, builder.use("out"), "."),
                            tokens_push_identifier(
                                library,
                                builder.use("out"),
                                library.match(
                                    library.call("table_info_field", builder.tuple(builder.use("info"), field_id)),
                                    "field_info",
                                    [
                                        ("some", builder.field(builder.use("field_info"), "sql_name")),
                                        ("none", field_id),
                                    ],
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
                    library.make_record(
                        "binding_type", entry("binding", builder.use("name")), entry("type", builder.use("field_type"))
                    ),
                ),
                builder.use("out"),
            ),
        )

    def wrapped_sql(expr, expr_built):
        """`expr_built`'s SQL, parenthesized when the source `expr` is a binary operation."""
        return library.if_value(
            library.is_tag(library.accessor(expr, "view"), ["bin_op", "bin_op_chain"]),
            library.concatenate("( ", builder.field(expr_built, "sql"), " )"),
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
                library.return_value(empty_built(library)),
            ),
            builder.let(
                "token",
                library.match(
                    operator, "_", [(tag, library.string(tag)) for tag in ["and", "or", "xor"]], library.string("")
                ),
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
                    library.not_(
                        library.is_some(library.call("numeric_class", primitive(library, builder.use("operand_type"))))
                    ),
                    library.not_(library.is_tag(primitive(library, builder.use("operand_type")), ["any_null"])),
                ),
                context_error(library, context, path, what, primitive_debug(library, builder.use("operand_type"))),
            )

        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("right_built", builder.field(payload, "right"), "Prefix op"),
            builder.let("right_types", builder.field(builder.use("right_built"), "type")),
            library.cell("result_types", builder.use("right_types")),
            builder.match_of(
                operator,
                "_",
                None,
                (
                    "not",
                    builder.sequence(
                        library.call("check_bool", builder.tuple(context, path, builder.use("right_types"))),
                        library.cell_set(
                            "result_types",
                            map_binding_types(
                                library,
                                builder.use("right_types"),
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
                        builder.let("mapped_types", library.new_list("binding_type")),
                        library.each(
                            builder.use("right_types"),
                            "binding_type",
                            builder.let("operand_type", builder.field(builder.use("binding_type"), "type")),
                            numeric_check("`~` needs a number, but got "),
                            library.push(
                                builder.use("mapped_types"),
                                binding_type_retype(
                                    library,
                                    builder.use("binding_type"),
                                    with_prim(library, builder.use("operand_type"), "u64"),
                                ),
                            ),
                        ),
                        library.cell_set("result_types", builder.use("mapped_types")),
                    ),
                ),
                (
                    "minus",
                    builder.sequence(
                        builder.let("mapped_types", library.new_list("binding_type")),
                        library.each(
                            builder.use("right_types"),
                            "binding_type",
                            builder.let("operand_type", builder.field(builder.use("binding_type"), "type")),
                            numeric_check("Negation needs a number, but got "),
                            library.push(
                                builder.use("mapped_types"),
                                binding_type_retype(
                                    library,
                                    builder.use("binding_type"),
                                    library.match(
                                        primitive(library, builder.use("operand_type")),
                                        "_",
                                        [
                                            (tag, with_prim(library, builder.use("operand_type"), negated_tag))
                                            for tag, negated_tag in negated.items()
                                        ],
                                        builder.use("operand_type"),
                                    ),
                                ),
                            ),
                        ),
                        library.cell_set("result_types", builder.use("mapped_types")),
                    ),
                ),
            ),
            tokens_push(
                library,
                builder.use("out"),
                library.match(operator, "_", [(tag, library.string(token)) for tag, token in PREFIX_OPERATORS]),
            ),
            tokens_push(
                library, builder.use("out"), wrapped_sql(builder.field(payload, "right"), builder.use("right_built"))
            ),
            return_tokens(library.cell_value("result_types"), builder.use("out")),
        )

    def call_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), library.concatenate(builder.field(payload, "func"), "(")),
            library.if_(builder.field(payload, "distinct"), tokens_push(library, builder.use("out"), "distinct")),
            builder.let(
                "date_function",
                library.or_(
                    *[
                        library.equal(builder.field(payload, "func"), library.string(function_name))
                        for function_name in ["date_add", "date_sub", "adddate", "subdate"]
                    ]
                ),
            ),
            builder.let("arg_types", library.new_list(("list", "binding_type"))),
            library.cell("i", library.int_(0)),
            library.each(
                builder.field(payload, "args"),
                "argument",
                library.if_(
                    library.less(library.int_(0), library.cell_value("i")),
                    tokens_push(library, builder.use("out"), ","),
                ),
                library.if_(
                    library.and_(library.equal(library.cell_value("i"), library.int_(1)), builder.use("date_function")),
                    library.call_method(context, "set_parent", library.variant("parent", "interval")),
                ),
                builder.let(
                    "argument_built",
                    build(
                        context,
                        path_push(library, path, "Call arg ", library.to_string(library.cell_value("i"))),
                        scope,
                        builder.use("argument"),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("argument_built"), "sql")),
                library.push(builder.use("arg_types"), builder.field(builder.use("argument_built"), "type")),
                library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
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
            sub("window_expr_built", builder.field(payload, "expr"), "Window expr"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("window_expr_built"), "sql")),
            tokens_push(library, builder.use("out"), "over"),
            builder.match_of(
                builder.field(payload, "over"),
                "over",
                None,
                ("named", tokens_push_identifier(library, builder.use("out"), builder.use("over"))),
                (
                    "spec",
                    builder.sequence(
                        tokens_push(library, builder.use("out"), "("),
                        tokens_push(
                            library,
                            builder.use("out"),
                            library.call(
                                "window_spec_build",
                                builder.tuple(context, path_push(library, path, "Over"), scope, builder.use("over")),
                            ),
                        ),
                        tokens_push(library, builder.use("out"), ")"),
                    ),
                ),
            ),
            return_tokens(builder.field(builder.use("window_expr_built"), "type"), builder.use("out")),
        )

    def subselect(segment):
        return [
            library.call_method(context, "push_outer", library.call("scope_clone", scope)),
            builder.let(
                "select_built",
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
            library.call_method(context, "pop_outer"),
        ]

    def select_case():
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "("),
            builder.let("in_set_op", library.is_tag(builder.use("parent"), ["in_list"])),
            *subselect("Subselect"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("select_built"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                library.if_value(
                    builder.use("in_set_op"),
                    builder.field(builder.use("select_built"), "type"),
                    map_binding_types(
                        library,
                        builder.field(builder.use("select_built"), "type"),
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
            tokens_push(library, builder.use("out"), builder.field(builder.use("select_built"), "sql")),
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
            sub("value_built", builder.field(payload, "e"), "Cast"),
            builder.let(
                "max_arguments",
                library.if_value(
                    library.is_tag(primitive(library, cast_type), ["any_decimal", "decimal"]),
                    library.int_(2),
                    library.if_value(
                        library.is_tag(primitive(library, cast_type), ["string", "bytes"] + temporal_datetime_tags),
                        library.int_(1),
                        library.int_(0),
                    ),
                ),
            ),
            library.if_(
                library.less(builder.use("max_arguments"), library.length(builder.field(payload, "type_args"))),
                context_error(
                    library,
                    context,
                    path,
                    "Cast to ",
                    primitive_debug(library, cast_type),
                    " takes at most ",
                    library.to_string(builder.use("max_arguments")),
                    " arguments but got ",
                    library.to_string(library.length(builder.field(payload, "type_args"))),
                ),
            ),
            library.if_(
                library.and_(
                    library.is_tag(primitive(library, cast_type), ["any_decimal", "decimal"]),
                    library.equal(library.length(builder.field(payload, "type_args")), library.int_(0)),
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
                "operand_scalar",
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.call_method(context, "errs"),
                        path_push(library, path, "Cast"),
                        builder.field(builder.use("value_built"), "type"),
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
            tokens_push(library, builder.use("out"), builder.field(builder.use("value_built"), "sql")),
            tokens_push(library, builder.use("out"), "as"),
            tokens_push(library, builder.use("out"), library.call("to_sql_cast_type", primitive(library, cast_type))),
            library.if_(
                library.less(library.int_(0), library.length(builder.field(payload, "type_args"))),
                tokens_push(library, builder.use("out"), "("),
                library.cell("type_argument_index", library.int_(0)),
                library.each(
                    builder.field(payload, "type_args"),
                    "type_argument",
                    library.if_(
                        library.less(library.int_(0), library.cell_value("type_argument_index")),
                        tokens_push(library, builder.use("out"), ","),
                    ),
                    tokens_push(library, builder.use("out"), library.to_string(builder.use("type_argument"))),
                    library.cell_set(
                        "type_argument_index", library.add(library.cell_value("type_argument_index"), library.int_(1))
                    ),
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
                                builder.use("operand_scalar"),
                                "scalar",
                                [("some", builder.field(builder.use("scalar"), "opt")), ("none", library.false())],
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
                "argument",
                library.if_(
                    library.less(library.int_(0), library.cell_value("i")),
                    tokens_push(library, builder.use("out"), ","),
                ),
                builder.let(
                    "argument_path", path_push(library, path, "Arg ", library.to_string(library.cell_value("i")))
                ),
                builder.let(
                    "argument_built", build(context, builder.use("argument_path"), scope, builder.use("argument"))
                ),
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.call_method(context, "errs"),
                            builder.use("argument_path"),
                            builder.field(builder.use("argument_built"), "type"),
                        ),
                    ),
                    "argument_scalar",
                    None,
                    (
                        "some",
                        library.cell_set(
                            "binary",
                            library.or_(
                                library.cell_value("binary"),
                                library.is_tag(primitive(library, builder.use("argument_scalar")), ["bytes"]),
                            ),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("argument_built"), "sql")),
                library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
            ),
            library.if_(
                library.less(library.int_(0), library.length(builder.field(payload, "order_by"))),
                tokens_push(library, builder.use("out"), "order by"),
                order_list(
                    library, context, path, scope, builder.use("out"), builder.field(payload, "order_by"), "Order by "
                ),
            ),
            builder.match_of(
                builder.field(payload, "separator"),
                "separator",
                builder.sequence(),
                (
                    "some",
                    library.if_else(
                        library.call(
                            "string_has_byte", builder.tuple(builder.use("separator"), library.int_(ord("\\")))
                        ),
                        [
                            tokens_push(library, builder.use("out"), "separator"),
                            tokens_push(
                                library,
                                builder.use("out"),
                                library.concatenate("x'", library.call("string_hex", builder.use("separator")), "'"),
                            ),
                        ],
                        [
                            builder.let(
                                "separator_built",
                                build(
                                    context,
                                    path_push(library, path, "Separator"),
                                    scope,
                                    make_expr(library, "lit_string", builder.use("separator")),
                                ),
                            ),
                            tokens_push(library, builder.use("out"), "separator"),
                            tokens_push(
                                library, builder.use("out"), builder.field(builder.use("separator_built"), "sql")
                            ),
                        ],
                    ),
                ),
            ),
            builder.match_of(
                builder.field(payload, "limit"),
                "limit",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("limit_path", path_push(library, path, "Limit")),
                        library.call(
                            "check_limit_arg", builder.tuple(context, builder.use("limit_path"), builder.use("limit"))
                        ),
                        builder.let(
                            "limit_built", build(context, builder.use("limit_path"), scope, builder.use("limit"))
                        ),
                        library.call(
                            "check_limit_type",
                            builder.tuple(
                                context, builder.use("limit_path"), builder.field(builder.use("limit_built"), "type")
                            ),
                        ),
                        tokens_push(library, builder.use("out"), "limit"),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("limit_built"), "sql")),
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.if_value(
                            library.cell_value("binary"),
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
            sub("value_built", builder.field(payload, "e"), "Extract"),
            tokens_push(library, builder.use("out"), "extract("),
            tokens_push(library, builder.use("out"), builder.field(payload, "unit")),
            tokens_push(library, builder.use("out"), "from"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("value_built"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                one_binding_type(
                    library,
                    simple(library, "i64", any_optional(library, builder.field(builder.use("value_built"), "type"))),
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
            sub("value_built", builder.field(payload, "value"), "Interval"),
            tokens_push(library, builder.use("out"), "interval"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("value_built"), "sql")),
            tokens_push(library, builder.use("out"), builder.field(payload, "unit")),
            return_tokens(
                one_binding_type(
                    library,
                    simple(
                        library, "any_null", any_optional(library, builder.field(builder.use("value_built"), "type"))
                    ),
                ),
                builder.use("out"),
            ),
        )

    def trim_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "trim("),
            library.cell("result_optional", library.false()),
            builder.match_of(
                builder.field(payload, "where"),
                "where",
                builder.sequence(),
                (
                    "some",
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.match(builder.use("where"), "_", [(tag, library.string(tag)) for tag in TRIM_WHERES]),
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
                        sub("what_built", builder.use("what"), "Trim characters"),
                        library.cell_set(
                            "result_optional",
                            library.or_(
                                library.cell_value("result_optional"),
                                any_optional(library, builder.field(builder.use("what_built"), "type")),
                            ),
                        ),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("what_built"), "sql")),
                    ),
                ),
            ),
            library.if_(
                library.or_(
                    library.is_some(builder.field(payload, "where")), library.is_some(builder.field(payload, "what"))
                ),
                tokens_push(library, builder.use("out"), "from"),
            ),
            sub("value_built", builder.field(payload, "e"), "Trim"),
            library.cell_set(
                "result_optional",
                library.or_(
                    library.cell_value("result_optional"),
                    any_optional(library, builder.field(builder.use("value_built"), "type")),
                ),
            ),
            library.cell("binary", library.false()),
            library.each(
                builder.field(builder.use("value_built"), "type"),
                "binding_type",
                library.if_(
                    library.is_tag(primitive(library, builder.field(builder.use("binding_type"), "type")), ["bytes"]),
                    library.cell_set("binary", library.true()),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("value_built"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.if_value(
                            library.cell_value("binary"),
                            library.variant("type_prim", "bytes"),
                            library.variant("type_prim", "string"),
                        ),
                        library.cell_value("result_optional"),
                    ),
                ),
                builder.use("out"),
            ),
        )

    def collate_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("value_built", builder.field(payload, "e"), "Collate"),
            tokens_push(library, builder.use("out"), builder.field(builder.use("value_built"), "sql")),
            tokens_push(library, builder.use("out"), "collate"),
            tokens_push_identifier(library, builder.use("out"), builder.field(payload, "collation")),
            return_tokens(builder.field(builder.use("value_built"), "type"), builder.use("out")),
        )

    def like_case():
        payload = builder.use("payload")

        def check_string(binding_types, segment):
            return builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.call_method(context, "errs"), path_push(library, path, segment), binding_types
                    ),
                ),
                "scalar",
                None,
                (
                    "some",
                    library.if_(
                        library.not_(
                            library.is_tag(primitive(library, builder.use("scalar")), ["string", "bytes", "any_null"])
                        ),
                        context_error(
                            library,
                            context,
                            path_push(library, path, segment),
                            "Expected a string or bytes but got ",
                            primitive_debug(library, builder.use("scalar")),
                        ),
                    ),
                ),
                ("none", builder.sequence()),
            )

        return builder.sequence(
            builder.let("out", new_tokens(library)),
            sub("value_built", builder.field(payload, "expr"), "Like expr"),
            sub("pattern_built", builder.field(payload, "pattern"), "Like pattern"),
            check_string(builder.field(builder.use("value_built"), "type"), "Like expr"),
            check_string(builder.field(builder.use("pattern_built"), "type"), "Like pattern"),
            library.cell(
                "result_optional",
                any_optional(
                    library,
                    builder.field(builder.use("value_built"), "type"),
                    builder.field(builder.use("pattern_built"), "type"),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("value_built"), "sql")),
            tokens_push(
                library,
                builder.use("out"),
                library.if_value(builder.field(payload, "negated"), library.string("not like"), library.string("like")),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("pattern_built"), "sql")),
            builder.match_of(
                builder.field(payload, "escape"),
                "escape",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("escape_path", path_push(library, path, "Like escape")),
                        builder.let(
                            "escape_built", build(context, builder.use("escape_path"), scope, builder.use("escape"))
                        ),
                        builder.match_of(
                            library.call(
                                "assert_scalar",
                                builder.tuple(
                                    library.call_method(context, "errs"),
                                    builder.use("escape_path"),
                                    builder.field(builder.use("escape_built"), "type"),
                                ),
                            ),
                            "escape_type",
                            None,
                            (
                                "some",
                                library.drop(
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            context,
                                            builder.use("escape_path"),
                                            builder.use("escape_type"),
                                            simple(library, "string"),
                                        ),
                                    )
                                ),
                            ),
                            ("none", builder.sequence()),
                        ),
                        library.cell_set(
                            "result_optional",
                            library.or_(
                                library.cell_value("result_optional"),
                                any_optional(library, builder.field(builder.use("escape_built"), "type")),
                            ),
                        ),
                        tokens_push(library, builder.use("out"), "escape"),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("escape_built"), "sql")),
                    ),
                ),
            ),
            return_tokens(
                one_binding_type(library, simple(library, "bool", library.cell_value("result_optional"))),
                builder.use("out"),
            ),
        )

    def case_case():
        payload = builder.use("payload")

        def merge(segment_path, branch_built):
            return library.cell_set(
                "merged_types",
                library.some(
                    ("list", "binding_type"),
                    library.match(
                        library.cell_value("merged_types"),
                        "previous_types",
                        [
                            (
                                "some",
                                library.call(
                                    "check_general_same",
                                    builder.tuple(
                                        context,
                                        segment_path,
                                        builder.use("previous_types"),
                                        builder.field(branch_built, "type"),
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
                "operand_option",
                library.match(
                    builder.field(payload, "operand"),
                    "operand",
                    [
                        (
                            "some",
                            library.block_value(
                                builder.let(
                                    "operand_built",
                                    build(
                                        context, path_push(library, path, "Case operand"), scope, builder.use("operand")
                                    ),
                                ),
                                tokens_push(
                                    library, builder.use("out"), builder.field(builder.use("operand_built"), "sql")
                                ),
                                library.some(
                                    ("list", "binding_type"), builder.field(builder.use("operand_built"), "type")
                                ),
                            ),
                        ),
                        ("none", library.none(("list", "binding_type"))),
                    ],
                ),
            ),
            library.cell("merged_types", library.none(("list", "binding_type"))),
            library.cell("i", library.int_(0)),
            library.each(
                builder.field(payload, "conditions"),
                "branch",
                tokens_push(library, builder.use("out"), "when"),
                builder.let(
                    "condition_path",
                    path_push(library, path, "Case condition ", library.to_string(library.cell_value("i"))),
                ),
                builder.let(
                    "condition_built",
                    build(context, builder.use("condition_path"), scope, builder.field(builder.use("branch"), "cond")),
                ),
                builder.match_of(
                    builder.use("operand_option"),
                    "operand_types",
                    None,
                    (
                        "some",
                        library.drop(
                            library.call(
                                "check_general_same",
                                builder.tuple(
                                    context,
                                    builder.use("condition_path"),
                                    builder.use("operand_types"),
                                    builder.field(builder.use("condition_built"), "type"),
                                ),
                            )
                        ),
                    ),
                    (
                        "none",
                        library.call(
                            "check_bool",
                            builder.tuple(
                                context,
                                builder.use("condition_path"),
                                builder.field(builder.use("condition_built"), "type"),
                            ),
                        ),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("condition_built"), "sql")),
                tokens_push(library, builder.use("out"), "then"),
                builder.let(
                    "result_path", path_push(library, path, "Case result ", library.to_string(library.cell_value("i")))
                ),
                builder.let(
                    "result_built",
                    build(context, builder.use("result_path"), scope, builder.field(builder.use("branch"), "res")),
                ),
                merge(builder.use("result_path"), builder.use("result_built")),
                tokens_push(library, builder.use("out"), builder.field(builder.use("result_built"), "sql")),
                library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
            ),
            builder.match_of(
                builder.field(payload, "else_"),
                "else_expr",
                builder.match_of(
                    library.cell_value("merged_types"),
                    "previous_types",
                    builder.sequence(),
                    (
                        "some",
                        library.cell_set(
                            "merged_types",
                            library.some(
                                ("list", "binding_type"),
                                map_binding_types(
                                    library,
                                    builder.use("previous_types"),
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
                        builder.let("else_path", path_push(library, path, "Case else")),
                        builder.let(
                            "else_built", build(context, builder.use("else_path"), scope, builder.use("else_expr"))
                        ),
                        merge(builder.use("else_path"), builder.use("else_built")),
                        tokens_push(library, builder.use("out"), builder.field(builder.use("else_built"), "sql")),
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), "end"),
            builder.match_of(
                library.cell_value("merged_types"),
                "result_types",
                None,
                ("some", return_tokens(builder.use("result_types"), builder.use("out"))),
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
            sub("value_built", builder.use("payload"), "Paren"),
            tokens_push(library, builder.use("out"), "("),
            tokens_push(library, builder.use("out"), builder.field(builder.use("value_built"), "sql")),
            tokens_push(library, builder.use("out"), ")"),
            return_tokens(builder.field(builder.use("value_built"), "type"), builder.use("out")),
        )

    def expr_build():
        payload = builder.use("payload")
        return [
            builder.let("parent", library.accessor(context, "expr_parent")),
            library.call_method(context, "set_parent", library.variant("parent", "other")),
            library.match(
                library.accessor(library.argument_element(3), "view"),
                "payload",
                [
                    ("lit_array", lit_array_case()),
                    (
                        "lit_null",
                        library.return_value(
                            built(
                                library,
                                one_binding_type(
                                    library,
                                    library.make_record("type", entry("opt", library.true()), entry("type", payload)),
                                ),
                                library.string("null"),
                            )
                        ),
                    ),
                    *[(tag, lit_case(tag)) for tag, _ in LITERALS],
                    ("param", parameter_case()),
                    ("param_list", parameter_list_case()),
                    ("field", field_case()),
                    (
                        "bin_op",
                        library.return_value(
                            library.call("bin_op_build", builder.tuple(context, path, scope, payload))
                        ),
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

    library.function("expr_build", ("tup", "query_context", ("list", "str"), "scope", "expr"), "built", expr_build)

    library.function(
        "strings_sorted",
        ("list", "str"),
        ("list", "str"),
        lambda: [
            builder.let("out", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "text",
                library.push(builder.use("out"), builder.use("text")),
                library.cell("j", library.sub(library.length(builder.use("out")), library.int_(1))),
                builder.module_builder.labeled(
                    "insertion",
                    builder.module_builder.loop(
                        builder.sequence(
                            library.if_(
                                library.not_(library.less(library.int_(0), library.cell_value("j"))),
                                builder.module_builder.return_label("insertion"),
                            ),
                            builder.let(
                                "previous",
                                library.get(builder.use("out"), library.sub(library.cell_value("j"), library.int_(1))),
                            ),
                            library.if_(
                                library.not_(
                                    library.call(
                                        "string_less", builder.tuple(builder.use("text"), builder.use("previous"))
                                    )
                                ),
                                builder.module_builder.return_label("insertion"),
                            ),
                            library.list_set(builder.use("out"), library.cell_value("j"), builder.use("previous")),
                            library.list_set(
                                builder.use("out"),
                                library.sub(library.cell_value("j"), library.int_(1)),
                                builder.use("text"),
                            ),
                            library.cell_set("j", library.sub(library.cell_value("j"), library.int_(1))),
                        )
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )

    # `list_param_templates(types)`
    library.function(
        "list_param_templates",
        ("list", "type"),
        ("list", "str"),
        lambda: [
            builder.let("out", library.new_list("str")),
            library.each(
                builder.use("arg"),
                "parameter_type",
                library.push(
                    builder.use("out"),
                    library.if_value(
                        library.is_tag(primitive(library, builder.use("parameter_type")), ["decimal"]),
                        library.string("cast(? as decimal(65, 30))"),
                        library.string("?"),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )
    # `list_param_values((ctx, path, name, types))`: registers the list parameter; false where the crate gives None
    library.function(
        "list_param_values",
        ("tup", "query_context", ("list", "str"), "str", ("list", "type")),
        "bool",
        lambda: [
            library.if_(
                library.equal(library.length(library.argument_element(3)), library.int_(0)),
                context_error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "List parameters need at least one element type",
                ),
                library.return_value(library.false()),
            ),
            library.if_(
                builder.call_method(
                    library.accessor(library.argument_element(0), "arg_index"), "has", library.argument_element(2)
                ),
                context_error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "Parameter ",
                    library.argument_element(2),
                    " is used both as a list and as a single value",
                ),
            ),
            library.if_(
                builder.call_method(
                    library.accessor(library.argument_element(0), "list_index"), "has", library.argument_element(2)
                ),
                builder.let(
                    "previous_types",
                    builder.field(
                        library.get(
                            library.accessor(library.argument_element(0), "args"),
                            module_builder.as_(
                                builder.call_method(
                                    library.accessor(library.argument_element(0), "list_index"),
                                    "get",
                                    library.argument_element(2),
                                ),
                                module_builder.types_int(),
                            ),
                        ),
                        "types",
                    ),
                ),
                library.if_(
                    library.not_(
                        library.call(
                            "types_equal", builder.tuple(library.argument_element(3), builder.use("previous_types"))
                        )
                    ),
                    context_error(
                        library,
                        library.argument_element(0),
                        library.argument_element(1),
                        "Parameter ",
                        library.argument_element(2),
                        " specified with multiple types: ",
                        library.call("types_debug", library.argument_element(3)),
                        ", ",
                        library.call("types_debug", builder.use("previous_types")),
                    ),
                ),
                library.return_value(library.true()),
            ),
            builder.call_method(
                library.accessor(library.argument_element(0), "list_index"),
                "put",
                builder.tuple(
                    library.argument_element(2),
                    module_builder.as_(
                        library.length(library.accessor(library.argument_element(0), "args")),
                        library.type_lowered("int_box"),
                    ),
                ),
            ),
            library.push(
                library.accessor(library.argument_element(0), "args"),
                library.make_record(
                    "argument_declaration",
                    entry("name", library.argument_element(2)),
                    entry("list", library.true()),
                    entry("types", library.argument_element(3)),
                ),
            ),
            library.return_value(library.true()),
        ],
    )


# ---- binary operators (`Expr::BinOp`)


def declare_bin_op(library):
    builder, module_builder = library.builder, library.module_builder
    context, path, scope = library.argument_element(0), library.argument_element(1), library.argument_element(2)
    bin_op = library.argument_element(3)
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
            library.to_string(library.length(left_types)),
            " fields and right has ",
            library.to_string(library.length(right_types)),
        )

    def in_branch():
        left_types, right_types = builder.field(builder.use("left_built"), "type"), builder.field(
            builder.use("right_built"), "type"
        )
        return builder.sequence(
            builder.let(
                "token",
                library.if_value(library.is_tag(operator, ["in"]), library.string("in"), library.string("not in")),
            ),
            library.call_method(context, "set_parent", library.variant("parent", "comparison")),
            builder.let("left_built", build(path_push(library, path, "Operand 0"), builder.field(bin_op, "left"))),
            library.call_method(context, "set_parent", library.variant("parent", "in_list")),
            builder.let("right_built", build(path_push(library, path, "Operand 1"), builder.field(bin_op, "right"))),
            library.if_else(
                library.and_(
                    library.is_tag(library.accessor(builder.field(bin_op, "right"), "view"), ["param_list"]),
                    library.not_(library.equal(library.length(right_types), library.length(left_types))),
                ),
                [
                    context_error(
                        library,
                        context,
                        path,
                        "The list parameter has ",
                        library.to_string(library.length(right_types)),
                        " values per element but the left side has ",
                        library.to_string(library.length(left_types)),
                    )
                ],
                [
                    library.if_(
                        library.and_(
                            library.less(library.int_(0), library.length(left_types)),
                            library.less(library.int_(0), library.length(right_types)),
                        ),
                        library.if_else(
                            library.equal(library.length(right_types), library.length(left_types)),
                            [
                                library.drop(
                                    library.call(
                                        "check_general_same", builder.tuple(context, path, left_types, right_types)
                                    )
                                )
                            ],
                            [
                                library.if_else(
                                    library.equal(
                                        module_builder.operator_mod(
                                            library.length(right_types), library.length(left_types)
                                        ),
                                        library.int_(0),
                                    ),
                                    [
                                        library.range_(
                                            module_builder.operator_div(
                                                library.length(right_types), library.length(left_types)
                                            ),
                                            "element_index",
                                            builder.let("element_types", library.new_list("binding_type")),
                                            library.range_(
                                                library.length(left_types),
                                                "column_index",
                                                library.push(
                                                    builder.use("element_types"),
                                                    library.get(
                                                        right_types,
                                                        library.add(
                                                            module_builder.operator_mul(
                                                                builder.use("element_index"), library.length(left_types)
                                                            ),
                                                            builder.use("column_index"),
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
                                                            library.to_string(builder.use("element_index")),
                                                        ),
                                                        left_types,
                                                        builder.use("element_types"),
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
            tokens_push(library, builder.use("out"), builder.field(builder.use("left_built"), "sql")),
            tokens_push(library, builder.use("out"), builder.use("token")),
            tokens_push(library, builder.use("out"), builder.field(builder.use("right_built"), "sql")),
            library.return_value(bool_built(any_optional(library, left_types, right_types), builder.use("out"))),
        )

    def wrapped(expr, expr_built):
        return library.if_value(
            library.is_tag(library.accessor(expr, "view"), ["bin_op", "bin_op_chain"]),
            library.concatenate("( ", builder.field(expr_built, "sql"), " )"),
            builder.field(expr_built, "sql"),
        )

    def bool_to_int(list_):
        return library.if_value(
            library.is_tag(operator, ARITHMETIC),
            map_binding_types(
                library,
                list_,
                lambda binding_type: library.if_value(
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
        return library.cell_set("computed_type", value)

    def interval_rule():
        temporal_type = builder.use("temporal_type")
        return builder.match_of(
            library.call(
                "assert_scalar",
                builder.tuple(library.call_method(context, "errs"), path, builder.field(builder.use("side"), "types")),
            ),
            "scalar",
            None,
            ("none", set_type(library.none("type"))),
            (
                "some",
                builder.sequence(
                    builder.let("temporal_type", with_optional(library, builder.use("scalar"), library.true())),
                    builder.match_of(
                        library.call("temporal", primitive(library, temporal_type)),
                        "temporal_kind",
                        None,
                        (
                            "some",
                            set_type(
                                library.some(
                                    "type",
                                    library.if_value(
                                        library.and_(
                                            library.is_tag(builder.use("temporal_kind"), ["date"]),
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
        left_first = builder.use("left_first")
        right_first = builder.use("right_first")
        numeric_class = builder.use("numeric_class")
        int_type = library.if_value(
            library.or_(
                library.is_tag(builder.use("left_class"), ["unsigned"]),
                library.is_tag(builder.use("right_class"), ["unsigned"]),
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
                builder.module_builder.return_label("result_rules"),
            )

        not_nonzero = library.or_(
            builder.use("first_optional"), library.not_(library.call("nonzero_literal", builder.field(bin_op, "right")))
        )
        decimal_primitive, f64_primitive = library.variant("type_prim", "decimal"), library.variant("type_prim", "f64")
        return builder.sequence(
            builder.let("left_first", builder.field(library.get(builder.use("left_types"), library.int_(0)), "type")),
            builder.let("right_first", builder.field(library.get(builder.use("right_types"), library.int_(0)), "type")),
            builder.match_of(
                library.call("numeric_class", primitive(library, left_first)),
                "left_class",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    builder.match_of(
                        library.call("numeric_class", primitive(library, right_first)),
                        "right_class",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                builder.match_of(
                                    builder.field(left_first, "type", "custom"),
                                    "left_custom",
                                    builder.sequence(),
                                    (
                                        "some",
                                        builder.match_of(
                                            builder.field(right_first, "type", "custom"),
                                            "right_custom",
                                            builder.sequence(),
                                            (
                                                "some",
                                                library.if_(
                                                    library.not_(
                                                        library.equal(
                                                            builder.use("left_custom"), builder.use("right_custom")
                                                        )
                                                    ),
                                                    context_error(
                                                        library,
                                                        context,
                                                        path,
                                                        "Operator arms custom types don't match: left has type ",
                                                        builder.use("left_custom"),
                                                        " and right has ",
                                                        builder.use("right_custom"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "numeric_class",
                                    library.if_value(
                                        library.less(
                                            library.call("numeric_rank", builder.use("left_class")),
                                            library.call("numeric_rank", builder.use("right_class")),
                                        ),
                                        builder.use("right_class"),
                                        builder.use("left_class"),
                                    ),
                                ),
                                builder.let("int_type", int_type),
                                builder.let(
                                    "first_optional",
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
                                                builder.use("first_optional"),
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
                                        (
                                            tag,
                                            result(library.variant("type_prim", "u64"), builder.use("first_optional")),
                                        )
                                        for tag in [
                                            "bitwise_and",
                                            "bitwise_or",
                                            "bitwise_xor",
                                            "bitwise_shift_left",
                                            "bitwise_shift_right",
                                        ]
                                    ],
                                    *[
                                        (
                                            tag,
                                            result(library.variant("type_prim", "bool"), builder.use("first_optional")),
                                        )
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
                    "binding_type",
                    library.if_(
                        library.and_(
                            library.not_(
                                library.is_some(
                                    library.call(
                                        "numeric_class",
                                        primitive(library, builder.field(builder.use("binding_type"), "type")),
                                    )
                                )
                            ),
                            library.not_(
                                library.is_tag(
                                    primitive(library, builder.field(builder.use("binding_type"), "type")), ["any_null"]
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
        left_types, right_types = builder.use("left_types"), builder.use("right_types")
        left, right = builder.field(bin_op, "left"), builder.field(bin_op, "right")
        return builder.sequence(
            builder.let(
                "token",
                library.match(
                    operator,
                    "_",
                    [(tag, library.string(token)) for tag, token in BINARY_OPERATOR_TOKENS.items()],
                    library.string(""),
                ),
            ),
            builder.let("tuple_comparison", library.is_tag(operator, TUPLE_COMPARISONS)),
            builder.let(
                "operand_parent",
                library.if_value(
                    builder.use("tuple_comparison"),
                    library.variant("parent", "comparison"),
                    library.if_value(
                        library.is_tag(operator, ["plus", "minus"]),
                        library.variant("parent", "interval"),
                        library.variant("parent", "other"),
                    ),
                ),
            ),
            library.if_(
                library.not_(library.is_tag(operator, ["minus"])),
                library.call_method(context, "set_parent", builder.use("operand_parent")),
            ),
            builder.let("left_built", build(path_push(library, path, "Bin op left"), left)),
            library.call_method(context, "set_parent", builder.use("operand_parent")),
            builder.let("right_built", build(path_push(library, path, "Bin op right"), right)),
            builder.let("left_sql", wrapped(left, builder.use("left_built"))),
            builder.let("right_sql", wrapped(right, builder.use("right_built"))),
            builder.let("left_types", bool_to_int(builder.field(builder.use("left_built"), "type"))),
            builder.let("right_types", bool_to_int(builder.field(builder.use("right_built"), "type"))),
            builder.let(
                "interval_side",
                library.match(
                    library.accessor(left, "view"),
                    "left_interval",
                    [
                        (
                            "interval",
                            library.some(
                                "interval_side",
                                library.make_record(
                                    "interval_side",
                                    entry("types", right_types),
                                    entry("unit", builder.field(builder.use("left_interval"), "unit")),
                                ),
                            ),
                        )
                    ],
                    library.match(
                        library.accessor(right, "view"),
                        "right_interval",
                        [
                            (
                                "interval",
                                library.some(
                                    "interval_side",
                                    library.make_record(
                                        "interval_side",
                                        entry("types", left_types),
                                        entry("unit", builder.field(builder.use("right_interval"), "unit")),
                                    ),
                                ),
                            )
                        ],
                        library.none("interval_side"),
                    ),
                ),
            ),
            library.cell("computed_type", library.none("type")),
            builder.module_builder.labeled(
                "result_rules",
                builder.sequence(
                    library.if_(
                        library.is_tag(operator, ["plus", "minus"]),
                        builder.match_of(
                            builder.use("interval_side"),
                            "side",
                            builder.sequence(),
                            (
                                "some",
                                builder.sequence(interval_rule(), builder.module_builder.return_label("result_rules")),
                            ),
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
                        builder.module_builder.return_label("result_rules"),
                    ),
                    library.if_(
                        library.and_(
                            builder.use("tuple_comparison"),
                            library.or_(
                                library.less(library.int_(1), library.length(left_types)),
                                library.less(library.int_(1), library.length(right_types)),
                            ),
                        ),
                        library.if_(
                            library.and_(
                                library.less(library.int_(0), library.length(left_types)),
                                library.less(library.int_(0), library.length(right_types)),
                            ),
                            library.if_else(
                                library.equal(library.length(left_types), library.length(right_types)),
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
                        builder.module_builder.return_label("result_rules"),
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
                        builder.module_builder.return_label("result_rules"),
                    ),
                    library.if_(
                        library.and_(
                            library.equal(library.length(left_types), library.int_(1)),
                            library.equal(library.length(right_types), library.int_(1)),
                        ),
                        numeric_rule(),
                    ),
                    set_type(
                        library.call(
                            "check_same",
                            builder.tuple(library.call_method(context, "errs"), path, left_types, right_types),
                        )
                    ),
                ),
            ),
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), builder.use("left_sql")),
            tokens_push(library, builder.use("out"), builder.use("token")),
            tokens_push(library, builder.use("out"), builder.use("right_sql")),
            builder.let("operands_optional", any_optional(library, left_types, right_types)),
            library.if_(
                library.and_(
                    library.is_tag(operator, ["is", "is_not"]),
                    library.not_(library.is_tag(library.accessor(right, "view"), ["lit_bool", "lit_null"])),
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
                            library.is_tag(library.accessor(null_side, "view"), ["lit_null"]),
                            library.less(library.int_(0), library.length(other)),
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
                "result_type",
                library.match(
                    operator,
                    "_",
                    [
                        *[(tag, simple(library, "bool")) for tag in ["is", "is_not", "null_safe_equals"]],
                        *[
                            (tag, simple(library, "bool", builder.use("operands_optional")))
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
                        library.cell_value("computed_type"),
                        "computed",
                        [("some", builder.use("computed")), ("none", simple(library, "i32"))],
                    ),
                ),
            ),
            library.return_value(
                built(library, one_binding_type(library, builder.use("result_type")), text(library, builder.use("out")))
            ),
        )

    library.record("interval_side", [("types", ("list", "binding_type")), ("unit", "str")])
    library.function(
        "bin_op_build",
        ("tup", "query_context", ("list", "str"), "scope", "expr_bin_op"),
        "built",
        lambda: [library.if_(library.is_tag(operator, ["in", "not_in"]), in_branch()), other_branch()],
    )


# ---- windows


def declare_window(library):
    builder = library.builder
    context, path, scope = library.argument_element(0), library.argument_element(1), library.argument_element(2)

    def build(build_path, expr):
        return library.call("expr_build", builder.tuple(context, build_path, scope, expr))

    def window_spec_build():
        window_spec = library.argument_element(3)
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
            library.return_value(text(library, builder.use("out"))),
        ]

    library.function(
        "window_spec_build", ("tup", "query_context", ("list", "str"), "scope", "window_spec"), "str", window_spec_build
    )

    def frame_bound_build():
        def bounded(word):
            return library.block_value(
                builder.let("bound_tokens", new_tokens(library)),
                tokens_push(
                    library, builder.use("bound_tokens"), builder.field(build(path, builder.use("frame_bound")), "sql")
                ),
                tokens_push(library, builder.use("bound_tokens"), word),
                text(library, builder.use("bound_tokens")),
            )

        return [
            library.return_value(
                library.match(
                    library.argument_element(3),
                    "frame_bound",
                    [
                        ("unbounded_preceding", library.string("unbounded preceding")),
                        ("preceding", bounded("preceding")),
                        ("current_row", library.string("current row")),
                        ("following", bounded("following")),
                        ("unbounded_following", library.string("unbounded following")),
                    ],
                )
            )
        ]

    library.function(
        "frame_bound_build", ("tup", "query_context", ("list", "str"), "scope", "frame_bound"), "str", frame_bound_build
    )

    def window_frame_build():
        window_frame = library.argument_element(3)
        return [
            builder.let("out", new_tokens(library)),
            tokens_push(
                library,
                builder.use("out"),
                library.match(
                    builder.field(window_frame, "type"), "_", [(tag, library.string(tag)) for tag in FRAME_TYPES]
                ),
            ),
            builder.match_of(
                builder.field(window_frame, "end"),
                "frame_end",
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
                                builder.tuple(
                                    context, path_push(library, path, "End"), scope, builder.use("frame_end")
                                ),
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
            library.return_value(text(library, builder.use("out"))),
        ]

    library.function(
        "window_frame_build",
        ("tup", "query_context", ("list", "str"), "scope", "window_frame"),
        "str",
        window_frame_build,
    )


# ---- constructors


def declare_constructors(library):
    builder = library.builder

    def constructor_body(tag, payload=None):
        return lambda: [library.return_value(make_expr(library, tag, payload))]

    for tag, spec in LITERALS:
        library.function(tag, spec, "expr", constructor_body(tag, builder.use("arg")))
    library.function("lit_null", "type_simple", "expr", constructor_body("lit_null", builder.use("arg")))
    library.function("lit_array", ("list", "expr"), "expr", constructor_body("lit_array", builder.use("arg")))
    library.function("expr_paren", "expr", "expr", constructor_body("paren", builder.use("arg")))
    library.function("expr_star", "()", "expr", constructor_body("star"))
    library.function(
        "expr_param",
        ("tup", "str", "type"),
        "expr",
        constructor_body(
            "param",
            library.make_record(
                "param", entry("name", library.argument_element(0)), entry("type", library.argument_element(1))
            ),
        ),
    )
    library.function(
        "expr_param_list",
        ("tup", "str", ("list", "type")),
        "expr",
        constructor_body(
            "param_list",
            library.make_record(
                "param_list", entry("name", library.argument_element(0)), entry("types", library.argument_element(1))
            ),
        ),
    )
    library.function(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            library.return_value(
                library.make_record(
                    "field_ref",
                    entry("field_id", library.accessor(builder.use("arg"), "id")),
                    entry("table_id", library.accessor(library.accessor(builder.use("arg"), "table"), "id")),
                )
            )
        ],
    )
    library.function(
        "expr_field", "field", "expr", constructor_body("field", library.call("field_to_ref", builder.use("arg")))
    )
    # `(table_id, field_id)`
    library.function(
        "expr_field_ref",
        ("tup", "str", "str"),
        "expr",
        constructor_body(
            "field",
            library.make_record(
                "field_ref",
                entry("field_id", library.argument_element(1)),
                entry("table_id", library.argument_element(0)),
            ),
        ),
    )
    library.function(
        "expr_bin_op",
        ("tup", "expr", "bin_op", "expr"),
        "expr",
        constructor_body(
            "bin_op",
            library.make_record(
                "expr_bin_op",
                entry("left", library.argument_element(0)),
                entry("op", library.argument_element(1)),
                entry("right", library.argument_element(2)),
            ),
        ),
    )
    library.function(
        "expr_bin_op_chain",
        ("tup", "bin_op", ("list", "expr")),
        "expr",
        constructor_body(
            "bin_op_chain",
            library.make_record(
                "expr_bin_op_chain",
                entry("op", library.argument_element(0)),
                entry("exprs", library.argument_element(1)),
            ),
        ),
    )
    library.function(
        "expr_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        constructor_body(
            "prefix_op",
            library.make_record(
                "expr_prefix_op", entry("op", library.argument_element(0)), entry("right", library.argument_element(1))
            ),
        ),
    )
    library.function(
        "expr_between",
        ("tup", "expr", "bool", "expr", "expr"),
        "expr",
        constructor_body(
            "between",
            library.make_record(
                "expr_between",
                entry("e", library.argument_element(0)),
                entry("negated", library.argument_element(1)),
                entry("low", library.argument_element(2)),
                entry("high", library.argument_element(3)),
            ),
        ),
    )
    # `(func, args, compute_type, distinct)`
    library.function(
        "expr_call",
        ("tup", "str", ("list", "expr"), "compute_type", "bool"),
        "expr",
        constructor_body(
            "call",
            library.make_record(
                "expr_call",
                entry("func", library.argument_element(0)),
                entry("args", library.argument_element(1)),
                entry("compute_type", library.argument_element(2)),
                entry("distinct", library.argument_element(3)),
            ),
        ),
    )
    library.function(
        "expr_case",
        ("tup", ("opt", "expr"), ("list", ("tup", "expr", "expr")), ("opt", "expr")),
        "expr",
        lambda: [
            builder.let("branches", library.new_list("case_branch")),
            library.each(
                library.argument_element(1),
                "pair",
                library.push(
                    builder.use("branches"),
                    library.make_record(
                        "case_branch",
                        entry("cond", library.tuple_element(builder.use("pair"), 0)),
                        entry("res", library.tuple_element(builder.use("pair"), 1)),
                    ),
                ),
            ),
            library.return_value(
                make_expr(
                    library,
                    "case",
                    library.make_record(
                        "expr_case",
                        entry("operand", library.argument_element(0)),
                        entry("conditions", builder.use("branches")),
                        entry("else_", library.argument_element(2)),
                    ),
                )
            ),
        ],
    )
    library.function(
        "expr_cast",
        ("tup", "expr", "type", ("list", "uint")),
        "expr",
        constructor_body(
            "cast",
            library.make_record(
                "expr_cast",
                entry("e", library.argument_element(0)),
                entry("type", library.argument_element(1)),
                entry("type_args", library.argument_element(2)),
            ),
        ),
    )
    library.function(
        "expr_collate",
        ("tup", "expr", "str"),
        "expr",
        constructor_body(
            "collate",
            library.make_record(
                "expr_collate", entry("e", library.argument_element(0)), entry("collation", library.argument_element(1))
            ),
        ),
    )
    library.function("expr_exists", "select", "expr", constructor_body("exists", builder.use("arg")))
    library.function("expr_select", "select", "expr", constructor_body("select", builder.use("arg")))
    # `(unit, expr)`
    library.function(
        "expr_extract",
        ("tup", "str", "expr"),
        "expr",
        constructor_body(
            "extract",
            library.make_record(
                "expr_extract", entry("unit", library.argument_element(0)), entry("e", library.argument_element(1))
            ),
        ),
    )
    # `(value, unit)`
    library.function(
        "expr_interval",
        ("tup", "expr", "str"),
        "expr",
        constructor_body(
            "interval",
            library.make_record(
                "expr_interval", entry("value", library.argument_element(0)), entry("unit", library.argument_element(1))
            ),
        ),
    )
    # `(distinct, args, order_by, separator, limit)`
    library.function(
        "expr_group_concat",
        ("tup", "bool", ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "str"), ("opt", "expr")),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "group_concat",
                    library.make_record(
                        "expr_group_concat",
                        entry("distinct", library.argument_element(0)),
                        entry("args", library.argument_element(1)),
                        entry("order_by", library.call("order_bys", library.argument_element(2))),
                        entry("separator", library.argument_element(3)),
                        entry("limit", library.argument_element(4)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_like",
        ("tup", "expr", "bool", "expr", ("opt", "expr")),
        "expr",
        constructor_body(
            "like",
            library.make_record(
                "expr_like",
                entry("expr", library.argument_element(0)),
                entry("negated", library.argument_element(1)),
                entry("pattern", library.argument_element(2)),
                entry("escape", library.argument_element(3)),
            ),
        ),
    )
    # `(where_, what, expr)`
    library.function(
        "expr_trim",
        ("tup", ("opt", "trim_where"), ("opt", "expr"), "expr"),
        "expr",
        constructor_body(
            "trim",
            library.make_record(
                "expr_trim",
                entry("where", library.argument_element(0)),
                entry("what", library.argument_element(1)),
                entry("e", library.argument_element(2)),
            ),
        ),
    )
    library.function(
        "expr_window",
        ("tup", "expr", "window_over"),
        "expr",
        constructor_body(
            "window",
            library.make_record(
                "expr_window", entry("expr", library.argument_element(0)), entry("over", library.argument_element(1))
            ),
        ),
    )
    library.function(
        "window_over_named",
        "str",
        "window_over",
        lambda: [library.return_value(library.variant("window_over", "named", builder.use("arg")))],
    )
    # `(base, partition_by, order_by, frame)`
    library.function(
        "window_over_spec",
        ("tup", ("opt", "str"), ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "window_over",
        lambda: [
            library.return_value(
                library.variant(
                    "window_over",
                    "spec",
                    library.make_record(
                        "window_spec",
                        entry("base", library.argument_element(0)),
                        entry("partition_by", library.argument_element(1)),
                        entry("order_by", library.call("order_bys", library.argument_element(2))),
                        entry("frame", library.argument_element(3)),
                    ),
                )
            )
        ],
    )
    # `(base, partition_by, order_by, frame)`, a named window's spec
    library.function(
        "window_spec_new",
        ("tup", ("opt", "str"), ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "window_spec",
        lambda: [
            library.return_value(
                library.make_record(
                    "window_spec",
                    entry("base", library.argument_element(0)),
                    entry("partition_by", library.argument_element(1)),
                    entry("order_by", library.call("order_bys", library.argument_element(2))),
                    entry("frame", library.argument_element(3)),
                )
            )
        ],
    )
    # `(type, start, end)`
    library.function(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound")),
        "window_frame",
        lambda: [
            library.return_value(
                library.make_record(
                    "window_frame",
                    entry("end", library.argument_element(2)),
                    entry("start", library.argument_element(1)),
                    entry("type", library.argument_element(0)),
                )
            )
        ],
    )
    library.function(
        "order_bys",
        ("list", ("tup", "expr", "order")),
        ("list", "order_by"),
        lambda: [
            builder.let("out", library.new_list("order_by")),
            library.each(
                builder.use("arg"),
                "pair",
                library.push(
                    builder.use("out"),
                    library.make_record(
                        "order_by",
                        entry("expr", library.tuple_element(builder.use("pair"), 0)),
                        entry("order", library.tuple_element(builder.use("pair"), 1)),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )


# ---- helpers.rs


def declare_helpers(library):
    builder = library.builder

    def call_of(name, arguments, compute):
        return make_expr(
            library,
            "call",
            library.make_record(
                "expr_call",
                entry("func", name),
                entry("args", arguments),
                entry("compute_type", library.as_type(compute, "compute_type")),
                entry("distinct", library.false()),
            ),
        )

    library.function(
        "expr_and",
        ("list", "expr"),
        "expr",
        lambda: [
            library.return_value(
                library.call("expr_bin_op_chain", builder.tuple(library.variant("bin_op", "and"), builder.use("arg")))
            )
        ],
    )
    library.function(
        "expr_or",
        ("list", "expr"),
        "expr",
        lambda: [
            library.return_value(
                library.call("expr_bin_op_chain", builder.tuple(library.variant("bin_op", "or"), builder.use("arg")))
            )
        ],
    )
    # `(param_name, field)`
    library.function(
        "field_param",
        ("tup", "str", "field"),
        "expr",
        lambda: [
            library.return_value(
                library.call(
                    "expr_param",
                    builder.tuple(
                        library.argument_element(0),
                        builder.field(library.accessor(library.argument_element(1), "type"), "type"),
                    ),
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
        library.function(
            name + "_field",
            ("tup", "str", "field"),
            "expr",
            lambda operator=operator: [
                library.return_value(
                    library.call(
                        "expr_bin_op",
                        builder.tuple(
                            library.call("expr_field", library.argument_element(1)),
                            library.variant("bin_op", operator),
                            library.call(
                                "field_param", builder.tuple(library.argument_element(0), library.argument_element(1))
                            ),
                        ),
                    )
                )
            ],
        )
    library.function(
        "in_field",
        ("tup", "str", "field"),
        "expr",
        lambda: [
            library.return_value(
                library.call(
                    "expr_bin_op",
                    builder.tuple(
                        library.call("expr_field", library.argument_element(1)),
                        library.variant("bin_op", "in"),
                        library.call(
                            "expr_param_list",
                            builder.tuple(
                                library.argument_element(0),
                                library.new_list(
                                    "type",
                                    with_optional(
                                        library,
                                        builder.field(library.accessor(library.argument_element(1), "type"), "type"),
                                        library.false(),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            )
        ],
    )
    library.function(
        "set_field",
        ("tup", "str", "field"),
        ("tup", "field", "expr"),
        lambda: [
            library.return_value(
                builder.tuple(
                    library.argument_element(1),
                    library.call(
                        "field_param", builder.tuple(library.argument_element(0), library.argument_element(1))
                    ),
                )
            )
        ],
    )

    # compute types
    library.enum("fn_opt", FUNCTION_OPTIONALITIES)
    for tag in FUNCTION_OPTIONALITIES:
        library.function(
            "fn_opt_" + tag, "()", "fn_opt", lambda tag=tag: [library.return_value(library.variant("fn_opt", tag))]
        )
    compute_context, compute_path, compute_arguments = (
        library.argument_element(0),
        library.argument_element(1),
        library.argument_element(2),
    )

    def compute_error(*message):
        return context_error(library, compute_context, compute_path, *message)

    def scalar(i, path):
        return library.call(
            "assert_scalar",
            builder.tuple(library.call_method(compute_context, "errs"), path, library.get(compute_arguments, i)),
        )

    def return_no_binding_types():
        return library.return_value(library.new_list("binding_type"))

    def first_type():
        """`args.first().and_then(|a| a.0.first())`'s type as `argument_type`, or return the empty type."""
        return [
            library.if_(library.equal(library.length(compute_arguments), library.int_(0)), return_no_binding_types()),
            library.if_(
                library.equal(library.length(library.get(compute_arguments, library.int_(0))), library.int_(0)),
                return_no_binding_types(),
            ),
            builder.let(
                "argument_type",
                builder.field(library.get(library.get(compute_arguments, library.int_(0)), library.int_(0)), "type"),
            ),
        ]

    def first_scalar(then, on_none=None):
        """`args.first().and_then(|a| a.assert_scalar(errs, path))` as `argument_type`."""
        missing = [*(on_none or []), return_no_binding_types()]
        return [
            library.if_(library.equal(library.length(compute_arguments), library.int_(0)), *missing),
            builder.match_of(
                scalar(library.int_(0), compute_path),
                "argument_type",
                None,
                ("none", builder.sequence(*missing)),
                ("some", builder.sequence(*then())),
            ),
        ]

    def each_scalar(*statements):
        """For each argument that is a scalar: `i`, its path `argument_path`, its type `scalar_type`."""
        return library.range_(
            library.length(compute_arguments),
            "i",
            builder.let("argument_path", path_push(library, compute_path, "Arg ", library.to_string(builder.use("i")))),
            builder.match_of(
                scalar(builder.use("i"), builder.use("argument_path")),
                "scalar_type",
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
        return library.if_value(
            library.is_tag(primitive(library, type_), ["f32"]), with_prim(library, type_, "f64"), type_
        )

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
        library.object("compute_type_" + name, fields, getters=False)
        library.implement_interface("compute_type_" + name, "compute_type", [("compute", body)])

    def merge_general(destination):
        return library.cell_set(
            destination,
            library.some(
                "type",
                library.match(
                    library.cell_value(destination),
                    "merged",
                    [
                        (
                            "some",
                            library.call(
                                "check_general_same_type",
                                builder.tuple(
                                    compute_context,
                                    builder.use("argument_path"),
                                    builder.use("merged"),
                                    builder.use("scalar_type"),
                                ),
                            ),
                        ),
                        ("none", builder.use("scalar_type")),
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
                non_numeric(builder.use("argument_type")),
                compute_error(
                    library.inner("name"),
                    " needs a number, but got ",
                    primitive_debug(library, builder.use("argument_type")),
                ),
            ),
            library.return_value(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.if_value(
                            library.is_tag(
                                primitive(library, builder.use("argument_type")), ["any_float", "f32", "f64"]
                            ),
                            library.variant("type_prim", "f64"),
                            library.variant("type_prim", "decimal"),
                        ),
                        library.true(),
                    ),
                )
            ),
        ],
    )
    compute_type(
        "const", [("type", "type")], lambda: [library.return_value(one_binding_type(library, library.inner("type")))]
    )
    # max, min
    compute_type(
        "first_opt",
        [("x", "()")],
        lambda: [
            *first_type(),
            library.return_value(
                one_binding_type(library, with_optional(library, builder.use("argument_type"), library.true()))
            ),
        ],
    )
    compute_type(
        "coalesce",
        [("x", "()")],
        lambda: [
            library.cell("merged_type", library.none("type")),
            library.cell("all_optional", library.true()),
            each_scalar(
                library.cell_set(
                    "all_optional",
                    library.and_(library.cell_value("all_optional"), builder.field(builder.use("scalar_type"), "opt")),
                ),
                merge_general("merged_type"),
            ),
            builder.match_of(
                library.cell_value("merged_type"),
                "result_type",
                None,
                (
                    "none",
                    builder.sequence(
                        compute_error("coalesce requires at least one argument"), return_no_binding_types()
                    ),
                ),
                (
                    "some",
                    library.return_value(
                        one_binding_type(
                            library,
                            with_optional(library, builder.use("result_type"), library.cell_value("all_optional")),
                        )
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
                library.not_(library.equal(library.length(compute_arguments), library.int_(2))),
                compute_error("nullif requires exactly 2 arguments"),
                return_no_binding_types(),
            ),
            builder.match_of(
                scalar(library.int_(0), path_push(library, compute_path, "Arg 0")),
                "first_argument",
                None,
                ("none", return_no_binding_types()),
                (
                    "some",
                    builder.match_of(
                        scalar(library.int_(1), path_push(library, compute_path, "Arg 1")),
                        "second_argument",
                        None,
                        ("none", return_no_binding_types()),
                        (
                            "some",
                            builder.sequence(
                                library.drop(
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            compute_context,
                                            compute_path,
                                            builder.use("first_argument"),
                                            builder.use("second_argument"),
                                        ),
                                    )
                                ),
                                library.return_value(
                                    one_binding_type(
                                        library, with_optional(library, builder.use("first_argument"), library.true())
                                    )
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
                    library.not_(
                        library.is_tag(primitive(library, builder.use("argument_type")), ["string", "any_null"])
                    ),
                    compute_error(
                        "This function requires a string argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.return_value(
                    one_binding_type(
                        library, simple(library, "string", builder.field(builder.use("argument_type"), "opt"))
                    )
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
                    library.not_(
                        library.is_tag(
                            primitive(library, builder.use("argument_type")), ["string", "bytes", "any_null"]
                        )
                    ),
                    compute_error(
                        "length requires a string or bytes argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.return_value(
                    one_binding_type(
                        library, simple(library, "i32", builder.field(builder.use("argument_type"), "opt"))
                    )
                ),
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
                            primitive(library, builder.use("argument_type")),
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
                        "abs requires a numeric argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.return_value(one_binding_type(library, f32_to_f64(builder.use("argument_type")))),
            ]
        ),
    )
    compute_type(
        "fixed",
        [("ret", "type_prim"), ("opt", "fn_opt")],
        lambda: [
            library.cell("any_optional", library.false()),
            library.cell("first_optional", library.false()),
            library.cell("parsed", library.false()),
            each_scalar(
                library.cell_set(
                    "any_optional",
                    library.or_(library.cell_value("any_optional"), builder.field(builder.use("scalar_type"), "opt")),
                ),
                library.cell_set(
                    "parsed",
                    library.or_(
                        library.cell_value("parsed"),
                        library.not_(
                            library.is_some(library.call("temporal", primitive(library, builder.use("scalar_type"))))
                        ),
                    ),
                ),
                library.if_(
                    library.equal(builder.use("i"), library.int_(0)),
                    library.cell_set("first_optional", builder.field(builder.use("scalar_type"), "opt")),
                ),
            ),
            library.return_value(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.inner("ret"),
                        function_optionality_value(
                            library.inner("opt"),
                            library.cell_value("any_optional"),
                            library.cell_value("first_optional"),
                            library.or_(library.cell_value("any_optional"), library.cell_value("parsed")),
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
            library.cell("any_optional", library.false()),
            library.cell("first", library.none("type")),
            each_scalar(
                library.cell_set(
                    "any_optional",
                    library.or_(library.cell_value("any_optional"), builder.field(builder.use("scalar_type"), "opt")),
                ),
                library.if_(
                    library.not_(library.is_some(library.cell_value("first"))),
                    library.cell_set("first", library.some("type", builder.use("scalar_type"))),
                ),
            ),
            builder.match_of(
                library.cell_value("first"),
                "first_type",
                None,
                (
                    "none",
                    builder.sequence(
                        compute_error("This function requires at least one argument"), return_no_binding_types()
                    ),
                ),
                (
                    "some",
                    library.return_value(
                        one_binding_type(
                            library,
                            f32_to_f64(
                                with_optional(library, builder.use("first_type"), library.cell_value("any_optional"))
                            ),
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
            library.cell("merged_type", library.none("type")),
            each_scalar(merge_general("merged_type")),
            builder.match_of(
                library.cell_value("merged_type"),
                "result_type",
                None,
                (
                    "none",
                    builder.sequence(
                        compute_error("This function requires at least one argument"), return_no_binding_types()
                    ),
                ),
                ("some", library.return_value(one_binding_type(library, builder.use("result_type")))),
            ),
        ],
    )
    compute_type(
        "if",
        [("x", "()")],
        lambda: [
            library.if_(
                library.not_(library.equal(library.length(compute_arguments), library.int_(3))),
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
                "then_type",
                None,
                ("none", return_no_binding_types()),
                (
                    "some",
                    builder.match_of(
                        scalar(library.int_(2), path_push(library, compute_path, "Arg 2")),
                        "else_type",
                        None,
                        ("none", return_no_binding_types()),
                        (
                            "some",
                            library.return_value(
                                one_binding_type(
                                    library,
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            compute_context,
                                            compute_path,
                                            builder.use("then_type"),
                                            builder.use("else_type"),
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
                library.not_(library.accessor(compute_context, "in_duplicate_key_update")),
                compute_error(
                    "`values()` can only be used in `on duplicate key update` (elsewhere MariaDB returns null)"
                ),
            ),
            library.return_value(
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
            lambda: [
                library.return_value(
                    one_binding_type(library, with_optional(library, builder.use("argument_type"), library.true()))
                )
            ],
            on_none=[compute_error("This function requires at least one argument")],
        ),
    )
    compute_type(
        "mod",
        [("x", "()")],
        lambda: [
            library.cell("numeric_class", library.none("numeric_class")),
            library.cell("unsigned", library.false()),
            each_scalar(
                builder.match_of(
                    library.call("numeric_class", primitive(library, builder.use("scalar_type"))),
                    "argument_class",
                    None,
                    (
                        "none",
                        compute_error(
                            "mod requires numeric arguments, but got ",
                            primitive_debug(library, builder.use("scalar_type")),
                        ),
                    ),
                    (
                        "some",
                        builder.sequence(
                            library.cell_set(
                                "unsigned",
                                library.or_(
                                    library.cell_value("unsigned"),
                                    library.is_tag(builder.use("argument_class"), ["unsigned"]),
                                ),
                            ),
                            library.cell_set(
                                "numeric_class",
                                library.match(
                                    library.cell_value("numeric_class"),
                                    "previous_class",
                                    [
                                        (
                                            "some",
                                            library.if_value(
                                                library.less(
                                                    library.call("numeric_rank", builder.use("previous_class")),
                                                    library.call("numeric_rank", builder.use("argument_class")),
                                                ),
                                                library.some("numeric_class", builder.use("argument_class")),
                                                library.some("numeric_class", builder.use("previous_class")),
                                            ),
                                        ),
                                        ("none", library.some("numeric_class", builder.use("argument_class"))),
                                    ],
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "integer_type",
                library.if_value(
                    library.cell_value("unsigned"),
                    library.variant("type_prim", "u64"),
                    library.variant("type_prim", "i64"),
                ),
            ),
            library.return_value(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.match(
                            library.cell_value("numeric_class"),
                            "found_class",
                            [
                                (
                                    "some",
                                    library.match(
                                        builder.use("found_class"),
                                        "_",
                                        [
                                            ("float", library.variant("type_prim", "f64")),
                                            ("decimal", library.variant("type_prim", "decimal")),
                                        ],
                                        builder.use("integer_type"),
                                    ),
                                ),
                                ("none", builder.use("integer_type")),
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
                library.not_(library.equal(library.length(compute_arguments), library.int_(2))),
                compute_error(
                    "This function takes 2 arguments but got ", library.to_string(library.length(compute_arguments))
                ),
                return_no_binding_types(),
            ),
            builder.match_of(
                scalar(library.int_(0), path_push(library, compute_path, "Arg 0")),
                "argument_type",
                None,
                ("none", return_no_binding_types()),
                (
                    "some",
                    builder.match_of(
                        library.call("temporal", primitive(library, builder.use("argument_type"))),
                        "temporal_kind",
                        None,
                        (
                            "some",
                            library.return_value(
                                one_binding_type(
                                    library,
                                    library.if_value(
                                        library.and_(
                                            library.is_tag(builder.use("temporal_kind"), ["date"]),
                                            library.not_(library.inner("date_only")),
                                        ),
                                        simple(library, "any_datetime", library.true()),
                                        with_optional(library, builder.use("argument_type"), library.true()),
                                    ),
                                )
                            ),
                        ),
                        (
                            "none",
                            library.return_value(one_binding_type(library, simple(library, "string", library.true()))),
                        ),
                    ),
                ),
            ),
        ],
    )
    compute_type(
        "string",
        [("opt", "fn_opt")],
        lambda: [
            library.cell("any_optional", library.false()),
            library.cell("first_optional", library.false()),
            library.cell("binary", library.false()),
            each_scalar(
                library.cell_set(
                    "any_optional",
                    library.or_(library.cell_value("any_optional"), builder.field(builder.use("scalar_type"), "opt")),
                ),
                library.if_(
                    library.equal(builder.use("i"), library.int_(0)),
                    library.cell_set("first_optional", builder.field(builder.use("scalar_type"), "opt")),
                ),
                library.cell_set(
                    "binary",
                    library.or_(
                        library.cell_value("binary"),
                        library.is_tag(primitive(library, builder.use("scalar_type")), ["bytes"]),
                    ),
                ),
            ),
            library.return_value(
                one_binding_type(
                    library,
                    simple_of(
                        library,
                        library.if_value(
                            library.cell_value("binary"),
                            library.variant("type_prim", "bytes"),
                            library.variant("type_prim", "string"),
                        ),
                        function_optionality_value(
                            library.inner("opt"),
                            library.cell_value("any_optional"),
                            library.cell_value("first_optional"),
                            library.cell_value("any_optional"),
                        ),
                    ),
                )
            ),
        ],
    )

    def ct_new(name, *pairs):
        return library.new("compute_type_" + name, *(pairs or [entry("x", builder.tuple())]))

    for function_name in ["avg", "sum"]:
        library.function(
            "fn_" + function_name,
            "expr",
            "expr",
            lambda function_name=function_name: [
                library.return_value(
                    call_of(
                        library.string(function_name),
                        library.new_list("expr", builder.use("arg")),
                        ct_new("numeric_agg", entry("name", library.string(function_name))),
                    )
                )
            ],
        )
    for function_name in ["max", "min"]:
        library.function(
            "fn_" + function_name,
            "expr",
            "expr",
            lambda function_name=function_name: [
                library.return_value(
                    call_of(
                        library.string(function_name), library.new_list("expr", builder.use("arg")), ct_new("first_opt")
                    )
                )
            ],
        )
    library.function(
        "fn_count",
        "expr",
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library.string("count"),
                    library.new_list("expr", builder.use("arg")),
                    ct_new("const", entry("type", simple(library, "i64"))),
                )
            )
        ],
    )
    library.function(
        "fn_count_distinct",
        "expr",
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "call",
                    library.make_record(
                        "expr_call",
                        entry("func", library.string("count")),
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
        library.function(
            "fn_" + function_name,
            "()",
            "expr",
            lambda function_name=function_name: [
                library.return_value(
                    call_of(
                        library.string(function_name),
                        library.new_list("expr"),
                        ct_new("const", entry("type", simple(library, "i64"))),
                    )
                )
            ],
        )
    library.function(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [library.return_value(call_of(library.string("coalesce"), builder.use("arg"), ct_new("coalesce")))],
    )
    library.function(
        "fn_nullif",
        ("tup", "expr", "expr"),
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library.string("nullif"),
                    library.new_list("expr", library.argument_element(0), library.argument_element(1)),
                    ct_new("nullif"),
                )
            )
        ],
    )
    library.function(
        "fn_str_to_str",
        ("tup", "str", "expr"),
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library.argument_element(0),
                    library.new_list("expr", library.argument_element(1)),
                    ct_new("str_to_str"),
                )
            )
        ],
    )
    library.function(
        "fn_length",
        "expr",
        "expr",
        lambda: [
            library.return_value(
                call_of(library.string("length"), library.new_list("expr", builder.use("arg")), ct_new("length"))
            )
        ],
    )
    library.function(
        "fn_abs",
        "expr",
        "expr",
        lambda: [
            library.return_value(
                call_of(library.string("abs"), library.new_list("expr", builder.use("arg")), ct_new("abs"))
            )
        ],
    )
    library.function(
        "fn_fixed",
        ("tup", "str", ("list", "expr"), "type_prim", "fn_opt"),
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library.argument_element(0),
                    library.argument_element(1),
                    ct_new(
                        "fixed", entry("ret", library.argument_element(2)), entry("opt", library.argument_element(3))
                    ),
                )
            )
        ],
    )
    for function_name, compute_type_name in [
        ("same_as_first", "same_as_first"),
        ("greatest_least", "greatest_least"),
        ("window_value", "window_value"),
    ]:
        library.function(
            "fn_" + function_name,
            ("tup", "str", ("list", "expr")),
            "expr",
            lambda compute_type_name=compute_type_name: [
                library.return_value(
                    call_of(library.argument_element(0), library.argument_element(1), ct_new(compute_type_name))
                )
            ],
        )
    library.function(
        "fn_if",
        ("tup", "expr", "expr", "expr"),
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library.string("if"),
                    library.new_list(
                        "expr", library.argument_element(0), library.argument_element(1), library.argument_element(2)
                    ),
                    ct_new("if"),
                )
            )
        ],
    )
    library.function(
        "fn_values",
        "expr",
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library.string("values"),
                    library.new_list("expr", builder.use("arg")),
                    ct_new("values", entry("inner", library.as_type(ct_new("same_as_first"), "compute_type"))),
                )
            )
        ],
    )
    library.function(
        "fn_mod",
        ("list", "expr"),
        "expr",
        lambda: [library.return_value(call_of(library.string("mod"), builder.use("arg"), ct_new("mod")))],
    )
    library.function(
        "fn_date_add",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [
            builder.let(
                "date_only",
                library.if_value(
                    library.less(library.int_(1), library.length(library.argument_element(1))),
                    library.match(
                        library.accessor(library.get(library.argument_element(1), library.int_(1)), "view"),
                        "interval",
                        [("interval", library.call("date_unit", builder.field(builder.use("interval"), "unit")))],
                        library.true(),
                    ),
                    library.true(),
                ),
            ),
            library.return_value(
                call_of(
                    library.argument_element(0),
                    library.argument_element(1),
                    ct_new("date_add", entry("date_only", builder.use("date_only"))),
                )
            ),
        ],
    )
    library.function(
        "fn_string",
        ("tup", "str", ("list", "expr"), "fn_opt"),
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library.argument_element(0),
                    library.argument_element(1),
                    ct_new("string", entry("opt", library.argument_element(2))),
                )
            )
        ],
    )
    library.function(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [
            library.return_value(library.as_type(ct_new("const", entry("type", builder.use("arg"))), "compute_type"))
        ],
    )


# ---- `SerialExpr` equality (field defaults)


def declare_equal(library):
    builder = library.builder

    def expr_equal(left, right):
        return library.call("expr_equal", builder.tuple(left, right))

    def option_expr_equal(left, right):
        return library.call("option_expr_equal", builder.tuple(left, right))

    library.function(
        "ubytes_equal",
        ("tup", ("list", "ubyte"), ("list", "ubyte")),
        "bool",
        lambda: [
            library.if_(
                library.not_(
                    library.equal(
                        library.length(library.argument_element(0)), library.length(library.argument_element(1))
                    )
                ),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(library.argument_element(0)),
                "i",
                library.if_(
                    library.not_(
                        library.equal(
                            library.get(library.argument_element(0), builder.use("i")),
                            library.get(library.argument_element(1), builder.use("i")),
                        )
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    library.function(
        "uints_equal",
        ("tup", ("list", "uint"), ("list", "uint")),
        "bool",
        lambda: [
            library.if_(
                library.not_(
                    library.equal(
                        library.length(library.argument_element(0)), library.length(library.argument_element(1))
                    )
                ),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(library.argument_element(0)),
                "i",
                library.if_(
                    library.not_(
                        library.equal(
                            library.get(library.argument_element(0), builder.use("i")),
                            library.get(library.argument_element(1), builder.use("i")),
                        )
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    library.function(
        "exprs_equal",
        ("tup", ("list", "expr"), ("list", "expr")),
        "bool",
        lambda: [
            library.if_(
                library.not_(
                    library.equal(
                        library.length(library.argument_element(0)), library.length(library.argument_element(1))
                    )
                ),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(library.argument_element(0)),
                "i",
                library.if_(
                    library.not_(
                        expr_equal(
                            library.get(library.argument_element(0), builder.use("i")),
                            library.get(library.argument_element(1), builder.use("i")),
                        )
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    left, right = builder.use("left_payload"), builder.use("right_payload")
    payload_equal = {
        "between": lambda: library.and_(
            expr_equal(builder.field(left, "e"), builder.field(right, "e")),
            library.equal(builder.field(left, "negated"), builder.field(right, "negated")),
            expr_equal(builder.field(left, "low"), builder.field(right, "low")),
            expr_equal(builder.field(left, "high"), builder.field(right, "high")),
        ),
        "bin_op": lambda: library.and_(
            expr_equal(builder.field(left, "left"), builder.field(right, "left")),
            library.call("bin_op_equal", builder.tuple(builder.field(left, "op"), builder.field(right, "op"))),
            expr_equal(builder.field(left, "right"), builder.field(right, "right")),
        ),
        "bin_op_chain": lambda: library.and_(
            library.call("bin_op_equal", builder.tuple(builder.field(left, "op"), builder.field(right, "op"))),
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
            library.equal(builder.field(left, "collation"), builder.field(right, "collation")),
        ),
        "like": lambda: library.and_(
            expr_equal(builder.field(left, "expr"), builder.field(right, "expr")),
            library.equal(builder.field(left, "negated"), builder.field(right, "negated")),
            expr_equal(builder.field(left, "pattern"), builder.field(right, "pattern")),
            option_expr_equal(builder.field(left, "escape"), builder.field(right, "escape")),
        ),
        "lit_array": lambda: library.call("exprs_equal", builder.tuple(left, right)),
        "prefix_op": lambda: library.and_(
            library.call("prefix_op_equal", builder.tuple(builder.field(left, "op"), builder.field(right, "op"))),
            expr_equal(builder.field(left, "right"), builder.field(right, "right")),
        ),
        "lit_null": lambda: library.call("type_simple_equal", builder.tuple(left, right)),
        "lit_bytes": lambda: library.call("ubytes_equal", builder.tuple(left, right)),
    }

    def tag_equal(tag):
        equal = payload_equal.get(tag, lambda: library.equal(left, right))
        return library.match(
            library.accessor(library.argument_element(1), "view"), "right_payload", [(tag, equal())], library.false()
        )

    for enum_name, tags in [("bin_op", BINARY_OPERATORS), ("prefix_op", [tag for tag, _ in PREFIX_OPERATORS])]:
        library.function(
            enum_name + "_equal",
            ("tup", enum_name, enum_name),
            "bool",
            lambda tags=tags: [
                library.return_value(
                    enum_equal(library, tags, library.argument_element(0), library.argument_element(1))
                )
            ],
        )
    serial = [tag for tag in SERIAL_TAGS]
    # SerialExpr's PartialEq. A field default is a `SerialExpr` in the crate; an expression without a serial form
    # can't be one, so it compares unequal to everything (the default counts as changed).
    library.function(
        "expr_equal",
        ("tup", "expr", "expr"),
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    library.accessor(library.argument_element(0), "view"),
                    "left_payload",
                    [(tag, tag_equal(tag)) for tag in serial],
                    library.false(),
                )
            ),
        ],
    )
    library.function(
        "option_expr_equal",
        ("tup", ("opt", "expr"), ("opt", "expr")),
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "left_expr",
                    [
                        (
                            "some",
                            library.match(
                                library.argument_element(1),
                                "right_expr",
                                [
                                    ("some", expr_equal(builder.use("left_expr"), builder.use("right_expr"))),
                                    ("none", library.false()),
                                ],
                            ),
                        ),
                        ("none", library.is_tag(library.argument_element(1), ["none"])),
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
    library.function(
        "migration_default_sql",
        ("tup", "migrate_context", ("list", "str"), "str", "field", "expr"),
        "str",
        lambda: [
            builder.let("field_type", library.accessor(library.argument_element(3), "type")),
            builder.let("tables", library.new_map("str", "table_info")),
            builder.call_method(
                builder.use("tables"),
                "put",
                builder.tuple(
                    library.argument_element(2),
                    library.new(
                        "table_info",
                        entry("sql_name", library.argument_element(2)),
                        entry(
                            "fields",
                            library.new_list(
                                "field_info",
                                library.make_record(
                                    "field_info",
                                    entry("field_id", library.accessor(library.argument_element(3), "id")),
                                    entry("has_default", library.true()),
                                    entry("sql_name", library.accessor(library.argument_element(3), "id")),
                                    entry("type", builder.field(builder.use("field_type"), "type")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "query_context",
                library.call(
                    "query_context_new",
                    builder.tuple(library.accessor(library.argument_element(0), "errs"), builder.use("tables")),
                ),
            ),
            builder.let(
                "default_built",
                library.call(
                    "expr_build",
                    builder.tuple(
                        builder.use("query_context"),
                        library.argument_element(1),
                        library.call("scope_new"),
                        library.argument_element(4),
                    ),
                ),
            ),
            library.call(
                "check_assignable_expr",
                builder.tuple(
                    library.call_method(builder.use("query_context"), "errs"),
                    library.argument_element(1),
                    builder.field(builder.use("field_type"), "type"),
                    builder.field(builder.use("default_built"), "type"),
                    library.some("expr", library.argument_element(4)),
                ),
            ),
            library.if_(
                library.less(library.int_(0), library.length(library.accessor(builder.use("query_context"), "args"))),
                context_error(
                    library,
                    builder.use("query_context"),
                    library.argument_element(1),
                    "Default expressions must not have any parameters, but this has ",
                    library.to_string(library.length(library.accessor(builder.use("query_context"), "args"))),
                    " parameters",
                ),
            ),
            library.return_value(builder.field(builder.use("default_built"), "sql")),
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
