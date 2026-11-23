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
from .common import text, tid, tok, ts
from .expr_common import (
    any_opt,
    between_case,
    built,
    chain_body,
    empty_built,
    err,
    one_bt,
    order_list,
    outer_rev,
    pdebug,
    pp,
    prim,
    row_body,
    window_spec_body,
)
from .schema_common import SEP
from .mariadb_schema import INTS, PRIMS, TEMPORAL, camel, py_numeric_class, py_unify, table2

BINOPS = [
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
BINOP_TOKENS = {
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
TUPLE_CMP = [
    "equals",
    "not_equals",
    "less_than",
    "less_than_equal_to",
    "greater_than",
    "greater_than_equal_to",
    "null_safe_equals",
]
ARITH = ["plus", "minus", "multiply", "divide", "int_divide", "mod"]
ARITH_BITWISE = ARITH + ["bitwise_and", "bitwise_or", "bitwise_xor", "bitwise_shift_left", "bitwise_shift_right"]
PREFIX_OPS = [("bitwise_not", "~"), ("minus", "-"), ("not", "not")]
ORDERS = ["asc", "desc"]
TRIM_WHERES = ["both", "leading", "trailing"]
FRAME_TYPES = ["range", "rows"]
FN_OPTS = ["never", "any_arg", "first_arg", "always", "any_arg_or_parsed"]
PARENTS = ["other", "comparison", "in_list", "interval"]
# (expr_view tag = constructor, payload spec); `lit_u64` holds the u64's bits in a long, `lit_datetime` (the crate's
# `LitDatetimeChrono`, a `NaiveDateTime`) microseconds since 1970-01-01 00:00:00
LITS = [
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
LIT_TAGS = [t for t, _ in LITS] + ["lit_null"]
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
] + [t for t, _ in LITS if t not in ("lit_any_float", "lit_u64")]
# `is_computed`'s calls computed only when an argument is
PASS_THROUGH_FUNCS = [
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
NUMERIC_PRIMS = INTS + ["bool", "any_decimal", "decimal", "any_float", "f32", "f64"]
MARKER = "\x01"


def half_min_subnormal_digits():
    """The significant digits of 2^-1075 (half the smallest f64 subnormal, at 10^-324): a decimal literal at that
    magnitude parses to a nonzero f64 only when its digits are greater (ties go to the even zero)."""
    getcontext().prec = 3000
    text = format(Decimal(1) / Decimal(2**1075), "f").split(".")[1]
    assert len(text) - len(text.lstrip("0")) == 323
    return text.lstrip("0").rstrip("0")


# ---- builder shorthands shared by the parts below


def big_long(L, n):
    """A long literal exact beyond 2^53 (the number encoding's exact range), built from 32-bit halves."""
    if -(1 << 53) <= n <= (1 << 53):
        return L.long(n)
    return L.add(L.module_builder.operator_mul(L.long(n >> 32), L.long(1 << 32)), L.long(n & 0xFFFFFFFF))


def simple(L, tag, opt=None):
    """A non-custom type of the prim `tag`, `opt` an expr (default false)."""
    return L.mk(
        "type",
        entry("opt", opt if opt is not None else L.false()),
        entry("type", L.mk("type_simple", entry("custom", L.none("str")), entry("type", L.var("type_prim", tag)))),
    )


def simple_of(L, prim_value, opt):
    """A non-custom type of the prim value `prim_value`."""
    return L.mk(
        "type",
        entry("opt", opt),
        entry("type", L.mk("type_simple", entry("custom", L.none("str")), entry("type", prim_value))),
    )


def with_opt(L, t, opt):
    return L.mk("type", entry("opt", opt), entry("type", L.builder.field(t, "type")))


def with_prim(L, t, tag):
    """`t` with its simple type replaced by the non-custom prim `tag` (opt kept)."""
    return simple(L, tag, L.builder.field(t, "opt"))


def cerr(L, ctx, path, *msg):
    return err(L, L.m(ctx, "errs"), path, *msg)


def map_bt(L, list_, fn):
    """A new bt list of `fn(x)` (an expr over the element `x`) for each element."""
    builder = L.builder
    lbl = L.label("mb")
    return L.val(
        builder.let(lbl, L.new_list("bt")),
        L.each(list_, lbl + "x", L.push(builder.use(lbl), fn(builder.use(lbl + "x")))),
        builder.use(lbl),
    )


def bt_retype(L, x, t):
    return L.mk("bt", entry("binding", L.builder.field(x, "binding")), entry("type", t))


def quoted(L, x):
    """Rust's `{:?}` of a string."""
    return L.call("str_debug", x)


def mkexpr(L, tag, payload=None):
    return L.new("expr", entry("view", L.var("expr_view", tag, payload)))


def enum_eq(L, tags, a, b):
    return L.match(a, "_", [(t, L.is_tag(b, [t])) for t in tags])


def declare(L):
    L.cerr_ctx = partial(cerr, L)
    declare_types(L)
    declare_ctx(L)
    declare_checks(L)
    declare_literals(L)
    declare_build(L)
    declare_bin_op(L)
    declare_window(L)
    declare_constructors(L)
    declare_helpers(L)
    declare_eq(L)
    declare_migration(L)


# ---- the tree


def declare_types(L):
    builder = L.builder
    L.enum("binop", BINOPS)
    L.enum("prefix_op", [t for t, _ in PREFIX_OPS])
    L.enum("order", ORDERS)
    L.enum("trim_where", TRIM_WHERES)
    L.enum("parent", PARENTS)
    L.enum("frame_type", FRAME_TYPES)
    L.union(
        "frame_bound",
        [
            ("current_row", None),
            ("following", "expr"),
            ("preceding", "expr"),
            ("unbounded_following", None),
            ("unbounded_preceding", None),
        ],
    )
    L.record("window_frame", [("end", ("opt", "frame_bound")), ("start", "frame_bound"), ("type", "frame_type")])
    L.record(
        "window_spec",
        [
            ("base", ("opt", "str")),
            ("partition_by", ("list", "expr")),
            ("order_by", ("list", "order_by")),
            ("frame", ("opt", "window_frame")),
        ],
    )
    L.union("window_over", [("named", "str"), ("spec", "window_spec")])
    L.record("binding", [("id", "str"), ("table_id", "str")])
    L.record("bt", [("binding", "binding"), ("type", "type")])
    L.record("built", [("type", ("list", "bt")), ("sql", "str")])
    L.record("field_ref", [("field_id", "str"), ("table_id", "str")])
    L.record("param", [("name", "str"), ("type", "type")])
    L.record("param_list", [("name", "str"), ("types", ("list", "type"))])
    L.record("order_by", [("expr", "expr"), ("order", "order")])
    L.record("e_between", [("e", "expr"), ("negated", "bool"), ("low", "expr"), ("high", "expr")])
    L.record("e_bin_op", [("left", "expr"), ("op", "binop"), ("right", "expr")])
    L.record("e_bin_op_chain", [("op", "binop"), ("exprs", ("list", "expr"))])
    L.record(
        "e_call",
        [("func", "str"), ("args", ("list", "expr")), ("compute_type", "compute_type"), ("distinct", "bool")],
    )
    L.record("case_branch", [("cond", "expr"), ("res", "expr")])
    L.record(
        "e_case", [("operand", ("opt", "expr")), ("conditions", ("list", "case_branch")), ("else_", ("opt", "expr"))]
    )
    L.record("e_cast", [("e", "expr"), ("type", "type"), ("type_args", ("list", "uint"))])
    L.record("e_collate", [("e", "expr"), ("collation", "str")])
    L.record("e_extract", [("unit", "str"), ("e", "expr")])
    L.record(
        "e_group_concat",
        [
            ("distinct", "bool"),
            ("args", ("list", "expr")),
            ("order_by", ("list", "order_by")),
            ("separator", ("opt", "str")),
            ("limit", ("opt", "expr")),
        ],
    )
    L.record("e_interval", [("value", "expr"), ("unit", "str")])
    L.record("e_like", [("expr", "expr"), ("negated", "bool"), ("pattern", "expr"), ("escape", ("opt", "expr"))])
    L.record("e_prefix_op", [("op", "prefix_op"), ("right", "expr")])
    L.record("e_trim", [("where", ("opt", "trim_where")), ("what", ("opt", "expr")), ("e", "expr")])
    L.record("e_window", [("expr", "expr"), ("over", "window_over")])
    L.union(
        "expr_view",
        [
            ("between", "e_between"),
            ("bin_op", "e_bin_op"),
            ("bin_op_chain", "e_bin_op_chain"),
            ("call", "e_call"),
            ("case", "e_case"),
            ("cast", "e_cast"),
            ("collate", "e_collate"),
            ("exists", "select"),
            ("extract", "e_extract"),
            ("group_concat", "e_group_concat"),
            ("field", "field_ref"),
            ("interval", "e_interval"),
            ("like", "e_like"),
            ("lit_array", ("list", "expr")),
            ("lit_null", "type_simple"),
            *LITS,
            ("param", "param"),
            ("param_list", "param_list"),
            ("paren", "expr"),
            ("prefix_op", "e_prefix_op"),
            ("select", "select"),
            ("star", None),
            ("trim", "e_trim"),
            ("window", "e_window"),
        ],
    )
    L.obj("expr", [("view", "expr_view")])
    L.iface("compute_type", [("compute", ("tup", "qctx", ("list", "str"), ("list", ("list", "bt"))), ("list", "bt"))])

    # enum constructors and names
    for name, tags in [
        ("binop", BINOPS),
        ("prefix_op", [t for t, _ in PREFIX_OPS]),
        ("order", ORDERS),
        ("trim_where", TRIM_WHERES),
        ("frame_type", FRAME_TYPES),
    ]:
        for tag in tags:
            L.func(name + "_" + tag, "()", name, lambda name=name, tag=tag: [L.ret(L.var(name, tag))])
    for tag in ["current_row", "unbounded_following", "unbounded_preceding"]:
        L.func("frame_bound_" + tag, "()", "frame_bound", lambda tag=tag: [L.ret(L.var("frame_bound", tag))])
    for tag in ["following", "preceding"]:
        L.func(
            "frame_bound_" + tag,
            "expr",
            "frame_bound",
            lambda tag=tag: [L.ret(L.var("frame_bound", tag, builder.use("arg")))],
        )
    L.func(
        "binop_debug",
        "binop",
        "str",
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(camel(t))) for t in BINOPS]))],
    )
    L.func(
        "order_sql", "order", "str", lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(t)) for t in ORDERS]))]
    )


# ---- scopes, the context


def declare_ctx(L):
    builder, mb = L.builder, L.module_builder

    L.obj("scope", [("entries", ("list", "bt")), ("index", ("map", "str", "int_box"))])

    def bkey(b):
        return L.cat(builder.field(b, "table_id"), SEP, builder.field(b, "id"))

    L.func(
        "scope_new",
        "()",
        "scope",
        lambda: [
            L.ret(L.new("scope", entry("entries", L.new_list("bt")), entry("index", L.new_map("str", "int_box"))))
        ],
    )
    # `scope.insert(binding, type)`
    L.func(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            builder.let("k", bkey(L.a(1))),
            builder.let("ent", L.mk("bt", entry("binding", L.a(1)), entry("type", L.a(2)))),
            L.ifel(
                builder.call_method(L.g(L.a(0), "index"), "has", builder.use("k")),
                [
                    L.lset(
                        L.g(L.a(0), "entries"),
                        mb.as_(builder.call_method(L.g(L.a(0), "index"), "get", builder.use("k")), mb.types_int()),
                        builder.use("ent"),
                    )
                ],
                [
                    builder.call_method(
                        L.g(L.a(0), "index"),
                        "put",
                        builder.tuple(builder.use("k"), mb.as_(L.len_(L.g(L.a(0), "entries")), L.TL("int_box"))),
                    ),
                    L.push(L.g(L.a(0), "entries"), builder.use("ent")),
                ],
            ),
        ],
    )
    L.func(
        "scope_get",
        ("tup", "scope", "binding"),
        ("opt", "type"),
        lambda: [
            builder.let("k", bkey(L.a(1))),
            L.if_(
                builder.call_method(L.g(L.a(0), "index"), "has", builder.use("k")),
                L.ret(
                    L.some(
                        "type",
                        builder.field(
                            L.get(
                                L.g(L.a(0), "entries"),
                                mb.as_(
                                    builder.call_method(L.g(L.a(0), "index"), "get", builder.use("k")), mb.types_int()
                                ),
                            ),
                            "type",
                        ),
                    )
                ),
            ),
            L.ret(L.none("type")),
        ],
    )
    L.func(
        "scope_clone",
        "scope",
        "scope",
        lambda: [
            builder.let("s", L.call("scope_new")),
            L.each(
                L.g(builder.use("arg"), "entries"),
                "x",
                L.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("s"),
                        builder.field(builder.use("x"), "binding"),
                        builder.field(builder.use("x"), "type"),
                    ),
                ),
            ),
            L.ret(builder.use("s")),
        ],
    )
    # `ExprValName`'s Display
    L.func(
        "binding_text",
        "binding",
        "str",
        lambda: [
            L.ret(
                L.cond(
                    L.eq(L.arg("table_id"), L.s("")),
                    L.arg("id"),
                    L.cat(L.arg("table_id"), ".", L.arg("id")),
                )
            )
        ],
    )

    # `MariadbFieldInfo` (keyed by `field_id` in its table) and `MariadbTableInfo`
    L.record("field_info", [("field_id", "str"), ("has_default", "bool"), ("sql_name", "str"), ("type", "type")])
    L.obj("table_info", [("sql_name", "str"), ("fields", ("list", "field_info"))])
    L.func(
        "table_info_field",
        ("tup", "table_info", "str"),
        ("opt", "field_info"),
        lambda: [
            L.each(
                L.g(L.a(0), "fields"),
                "f",
                L.if_(
                    L.eq(builder.field(builder.use("f"), "field_id"), L.a(1)),
                    L.ret(L.some("field_info", builder.use("f"))),
                ),
            ),
            L.ret(L.none("field_info")),
        ],
    )

    # A parameter (the crate's `rust_args` entry): single (`types` = its one type) or list.
    L.record("arg_decl", [("name", "str"), ("list", "bool"), ("types", ("list", "type"))])
    # A marker's argument (the crate's `query_args` entry): a single parameter's name, a list parameter's
    # (name, element template, width), a table parameter's (name, column templates, column names, ordinality).
    L.record("query_arg_list", [("name", "str"), ("template", "str"), ("width", "int")])
    L.record(
        "query_arg_table",
        [("name", "str"), ("templates", ("list", "str")), ("names", ("list", "str")), ("with_ordinality", "bool")],
    )
    L.union("query_arg", [("single", "str"), ("list", "query_arg_list"), ("table", "query_arg_table")])
    L.obj(
        "qctx",
        [
            ("errs_cell", ("list", "errs")),
            ("expr_parent", "parent"),
            ("in_duplicate_key_update", "bool"),
            ("outer", ("list", "scope")),
            ("outer_len", "int"),
            ("args", ("list", "arg_decl")),
            ("arg_index", ("map", "str", "int_box")),
            ("list_index", ("map", "str", "int_box")),
            ("query_args", ("list", "query_arg")),
            ("table_aliases", ("map", "str", "str")),
            ("tables", ("map", "str", "table_info")),
        ],
    )
    # an object field is not settable: the swappable error sink is a one-element list
    L.method("qctx", "errs", "()", "errs", lambda: [L.ret(L.get(L.inner("errs_cell"), L.int_(0)))])
    L.method("qctx", "set_errs", "errs", None, lambda: [L.lset(L.inner("errs_cell"), L.int_(0), builder.use("arg"))])
    L.method("qctx", "set_parent", "parent", None, lambda: [mb.set(L.inner("expr_parent"), builder.use("arg"))])
    L.method(
        "qctx",
        "set_in_duplicate_key_update",
        "bool",
        None,
        lambda: [mb.set(L.inner("in_duplicate_key_update"), builder.use("arg"))],
    )
    L.method(
        "qctx",
        "push_outer",
        "scope",
        None,
        lambda: [
            L.ifel(
                L.lt(L.inner("outer_len"), L.len_(L.inner("outer"))),
                [L.lset(L.inner("outer"), L.inner("outer_len"), builder.use("arg"))],
                [L.push(L.inner("outer"), builder.use("arg"))],
            ),
            mb.set(L.inner("outer_len"), L.add(L.inner("outer_len"), L.int_(1))),
        ],
    )
    L.method(
        "qctx", "pop_outer", "()", None, lambda: [mb.set(L.inner("outer_len"), L.sub(L.inner("outer_len"), L.int_(1)))]
    )
    # `query_args.push(arg)`, giving its index
    L.method(
        "qctx",
        "push_query_arg",
        "query_arg",
        "int",
        lambda: [
            L.push(L.inner("query_args"), builder.use("arg")),
            L.ret(L.sub(L.len_(L.inner("query_args")), L.int_(1))),
        ],
    )
    L.func(
        "qctx_new",
        ("tup", "errs", ("map", "str", "table_info")),
        "qctx",
        lambda: [
            L.ret(
                L.new(
                    "qctx",
                    entry("errs_cell", L.new_list("errs", L.a(0))),
                    entry("expr_parent", L.var("parent", "other")),
                    entry("in_duplicate_key_update", L.false()),
                    entry("outer", L.new_list("scope")),
                    entry("outer_len", L.int_(0)),
                    entry("args", L.new_list("arg_decl")),
                    entry("arg_index", L.new_map("str", "int_box")),
                    entry("list_index", L.new_map("str", "int_box")),
                    entry("query_args", L.new_list("query_arg")),
                    entry("table_aliases", L.new_map("str", "str")),
                    entry("tables", L.a(1)),
                )
            )
        ],
    )


# ---- type checks


def py_general_unify(left, right):
    """`check_general_same_type`'s unification: `unify_types`, else the numeric widening."""
    u = py_unify(left, right)
    if u is not None:
        return u
    lc, rc = py_numeric_class(left), py_numeric_class(right)
    if lc is None or rc is None:
        return None
    cls = max(lc, rc, key=lambda c: NUMERIC_RANK[c])
    if cls == "float":
        return "f64"
    if cls == "decimal":
        return "decimal"
    signed = lc == "signed" or rc == "signed"
    mixed = lc != rc
    if mixed and (left == "u64" or right == "u64"):
        return "decimal"

    def rank(t):
        if t in ("bool", "i8", "u8"):
            return 1
        if t in ("i16", "u16"):
            return 2
        if t in ("i32", "u32"):
            return 3
        return 4

    r = max(rank(left), rank(right)) + (1 if mixed else 0)
    if signed:
        return {1: "i8", 2: "i16", 3: "i32"}.get(r, "i64")
    return {1: "u8", 2: "u16", 3: "u32"}.get(r, "u64")


def declare_checks(L):
    builder, mb = L.builder, L.module_builder

    def b2i(x):
        return mb.as_(x, mb.types_int())

    def custom_debug(o):
        return L.match(o, "cd", [("some", L.cat("Some(", quoted(L, builder.use("cd")), ")")), ("none", L.s("None"))])

    L.func(
        "type_simple_eq",
        ("tup", "type_simple", "type_simple"),
        "bool",
        lambda: [
            L.ret(
                L.and_(
                    L.call(
                        "opt_str_eq", builder.tuple(builder.field(L.a(0), "custom"), builder.field(L.a(1), "custom"))
                    ),
                    L.call("prim_eq", builder.tuple(builder.field(L.a(0), "type"), builder.field(L.a(1), "type"))),
                )
            )
        ],
    )
    L.func(
        "type_eq",
        ("tup", "type", "type"),
        "bool",
        lambda: [
            L.ret(
                L.and_(
                    L.eq(builder.field(L.a(0), "opt"), builder.field(L.a(1), "opt")),
                    L.call(
                        "type_simple_eq", builder.tuple(builder.field(L.a(0), "type"), builder.field(L.a(1), "type"))
                    ),
                )
            )
        ],
    )
    L.func(
        "types_eq",
        ("tup", ("list", "type"), ("list", "type")),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                L.if_(
                    L.not_(
                        L.call(
                            "type_eq", builder.tuple(L.get(L.a(0), builder.use("i")), L.get(L.a(1), builder.use("i")))
                        )
                    ),
                    L.ret(L.false()),
                ),
            ),
            L.ret(L.true()),
        ],
    )
    # `{:?}` of a `Vec<Type>`
    L.func(
        "types_debug",
        ("list", "type"),
        "str",
        lambda: [
            builder.let("parts", L.new_list("str")),
            L.each(builder.use("arg"), "t", L.push(builder.use("parts"), L.call("type_debug", builder.use("t")))),
            L.ret(L.cat("[", L.join(builder.use("parts"), ", "), "]")),
        ],
    )
    # `{:?}` of the `Vec<&SimpleSimpleType>` of a bt list
    L.func(
        "bt_prims_debug",
        ("list", "bt"),
        "str",
        lambda: [
            builder.let("parts", L.new_list("str")),
            L.each(
                builder.use("arg"),
                "x",
                L.push(builder.use("parts"), pdebug(L, builder.field(builder.use("x"), "type"))),
            ),
            L.ret(L.cat("[", L.join(builder.use("parts"), ", "), "]")),
        ],
    )
    # `ExprType::assert_scalar`
    L.func(
        "assert_scalar",
        ("tup", "errs", ("list", "str"), ("list", "bt")),
        ("opt", "type"),
        lambda: [
            L.if_(
                L.not_(L.eq(L.len_(L.a(2)), L.int_(1))),
                err(
                    L,
                    L.a(0),
                    L.a(1),
                    "Select outputs must be scalars, but got result with more than one field: ",
                    L.to_s(L.len_(L.a(2))),
                ),
                L.ret(L.none("type")),
            ),
            L.ret(L.some("type", builder.field(L.get(L.a(2), L.int_(0)), "type"))),
        ],
    )
    L.func(
        "numeric_rank",
        "numeric_class",
        "int",
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(c, L.int_(r)) for c, r in NUMERIC_RANK.items()]))],
    )
    L.func(
        "general_unify",
        ("tup", "type_prim", "type_prim"),
        ("opt", "type_prim"),
        lambda: [
            L.ret(
                table2(
                    L,
                    L.a(0),
                    L.a(1),
                    py_general_unify,
                    lambda v: L.none("type_prim") if v is None else L.some("type_prim", L.var("type_prim", v)),
                )
            )
        ],
    )
    # `unified_type((left, right, unified))`
    L.func(
        "unified_type",
        ("tup", "type", "type", "type_prim"),
        "type",
        lambda: [
            L.if_(L.call("prim_eq", builder.tuple(L.a(2), prim(L, L.a(0)))), L.ret(L.a(0))),
            L.if_(L.call("prim_eq", builder.tuple(L.a(2), prim(L, L.a(1)))), L.ret(L.a(1))),
            L.ret(
                L.mk(
                    "type",
                    entry("opt", builder.field(L.a(0), "opt")),
                    entry(
                        "type",
                        L.mk(
                            "type_simple",
                            entry(
                                "custom",
                                L.match(
                                    builder.field(L.a(0), "type", "custom"),
                                    "lc",
                                    [
                                        ("some", L.some("str", builder.use("lc"))),
                                        ("none", builder.field(L.a(1), "type", "custom")),
                                    ],
                                ),
                            ),
                            entry("type", L.a(2)),
                        ),
                    ),
                )
            ),
        ],
    )
    L.func(
        "check_general_same_type",
        ("tup", "qctx", ("list", "str"), "type", "type"),
        "type",
        lambda: [
            builder.let("l", L.a(2)),
            builder.let("r", L.a(3)),
            builder.match_of(
                L.call("general_unify", builder.tuple(prim(L, builder.use("l")), prim(L, builder.use("r")))),
                "u",
                None,
                (
                    "none",
                    builder.sequence(
                        cerr(
                            L,
                            L.a(0),
                            L.a(1),
                            "Operator arms types don't match: left has type ",
                            pdebug(L, builder.use("l")),
                            " and right has ",
                            pdebug(L, builder.use("r")),
                        ),
                        L.ret(builder.use("l")),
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
                                        L.if_(
                                            L.not_(L.eq(builder.use("lc"), builder.use("rc"))),
                                            cerr(
                                                L,
                                                L.a(0),
                                                L.a(1),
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
                            L.call("unified_type", builder.tuple(builder.use("l"), builder.use("r"), builder.use("u"))),
                        ),
                        L.ret(
                            with_opt(
                                L,
                                builder.use("out"),
                                L.or_(builder.field(builder.use("l"), "opt"), builder.field(builder.use("r"), "opt")),
                            )
                        ),
                    ),
                ),
            ),
        ],
    )
    L.func(
        "check_general_same",
        ("tup", "qctx", ("list", "str"), ("list", "bt"), ("list", "bt")),
        ("list", "bt"),
        lambda: [
            builder.let("l", L.a(2)),
            builder.let("r", L.a(3)),
            L.if_(
                L.not_(L.eq(L.len_(builder.use("l")), L.len_(builder.use("r")))),
                cerr(
                    L,
                    L.a(0),
                    L.a(1),
                    "Operator arms record type lengths don't match: left has ",
                    L.to_s(L.len_(builder.use("l"))),
                    " fields and right has ",
                    L.to_s(L.len_(builder.use("r"))),
                ),
                L.ret(builder.use("l")),
            ),
            L.if_(
                L.and_(L.eq(L.len_(builder.use("l")), L.int_(1)), L.eq(L.len_(builder.use("r")), L.int_(1))),
                L.ret(
                    L.new_list(
                        "bt",
                        bt_retype(
                            L,
                            L.get(builder.use("l"), L.int_(0)),
                            L.call(
                                "check_general_same_type",
                                builder.tuple(
                                    L.a(0),
                                    L.a(1),
                                    builder.field(L.get(builder.use("l"), L.int_(0)), "type"),
                                    builder.field(L.get(builder.use("r"), L.int_(0)), "type"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.let("out", L.new_list("bt")),
            L.range_(
                L.len_(builder.use("l")),
                "i",
                L.push(
                    builder.use("out"),
                    bt_retype(
                        L,
                        L.get(builder.use("l"), builder.use("i")),
                        L.call(
                            "check_general_same_type",
                            builder.tuple(
                                L.a(0),
                                pp(L, L.a(1), "Record pair ", L.to_s(builder.use("i"))),
                                builder.field(L.get(builder.use("l"), builder.use("i")), "type"),
                                builder.field(L.get(builder.use("r"), builder.use("i")), "type"),
                            ),
                        ),
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )
    L.func(
        "check_same",
        ("tup", "errs", ("list", "str"), ("list", "bt"), ("list", "bt")),
        ("opt", "type"),
        lambda: [
            builder.match_of(
                L.call("assert_scalar", builder.tuple(L.a(0), pp(L, L.a(1), "Left"), L.a(2))),
                "l",
                None,
                ("none", L.ret(L.none("type"))),
                (
                    "some",
                    builder.match_of(
                        L.call("assert_scalar", builder.tuple(L.a(0), pp(L, L.a(1), "Right"), L.a(3))),
                        "r",
                        None,
                        ("none", L.ret(L.none("type"))),
                        (
                            "some",
                            builder.sequence(
                                L.if_(
                                    L.and_(
                                        L.is_some(builder.field(builder.use("l"), "type", "custom")),
                                        L.is_some(builder.field(builder.use("r"), "type", "custom")),
                                        L.not_(
                                            L.call(
                                                "opt_str_eq",
                                                builder.tuple(
                                                    builder.field(builder.use("l"), "type", "custom"),
                                                    builder.field(builder.use("r"), "type", "custom"),
                                                ),
                                            )
                                        ),
                                    ),
                                    err(
                                        L,
                                        L.a(0),
                                        L.a(1),
                                        "Operator arms custom types don't match: left has type ",
                                        custom_debug(builder.field(builder.use("l"), "type", "custom")),
                                        " and right has ",
                                        custom_debug(builder.field(builder.use("r"), "type", "custom")),
                                    ),
                                ),
                                builder.match_of(
                                    L.call(
                                        "unify_types",
                                        builder.tuple(prim(L, builder.use("l")), prim(L, builder.use("r"))),
                                    ),
                                    "u",
                                    None,
                                    (
                                        "none",
                                        builder.sequence(
                                            err(
                                                L,
                                                L.a(0),
                                                L.a(1),
                                                "Operator arms types don't match: left has type ",
                                                pdebug(L, builder.use("l")),
                                                " and right has ",
                                                pdebug(L, builder.use("r")),
                                            ),
                                            L.ret(L.some("type", builder.use("l"))),
                                        ),
                                    ),
                                    (
                                        "some",
                                        builder.sequence(
                                            builder.let(
                                                "out",
                                                L.call(
                                                    "unified_type",
                                                    builder.tuple(builder.use("l"), builder.use("r"), builder.use("u")),
                                                ),
                                            ),
                                            L.ret(
                                                L.some(
                                                    "type",
                                                    with_opt(
                                                        L,
                                                        builder.use("out"),
                                                        L.or_(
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
    L.func(
        "check_bool",
        ("tup", "qctx", ("list", "str"), ("list", "bt")),
        None,
        lambda: [
            builder.match_of(
                L.call("assert_scalar", builder.tuple(L.m(L.a(0), "errs"), L.a(1), L.a(2))),
                "t",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    L.if_(
                        L.not_(L.is_tag(prim(L, builder.use("t")), NUMERIC_PRIMS + ["any_null"])),
                        cerr(L, L.a(0), L.a(1), "Expected a bool or number but got ", pdebug(L, builder.use("t"))),
                    ),
                ),
            )
        ],
    )

    # `s.to_ascii_lowercase() == lower` (`lower` lower-case ASCII)
    L.func(
        "str_ascii_ci_eq",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("ab", builder.call(mb.eval_str_utf8(), L.a(0))),
            builder.let("bb", builder.call(mb.eval_str_utf8(), L.a(1))),
            L.if_(L.not_(L.eq(L.len_(builder.use("ab")), L.len_(builder.use("bb")))), L.ret(L.false())),
            L.range_(
                L.len_(builder.use("ab")),
                "i",
                builder.let("x", b2i(L.get(builder.use("ab"), builder.use("i")))),
                builder.let("y", b2i(L.get(builder.use("bb"), builder.use("i")))),
                L.if_(
                    L.not_(
                        L.or_(
                            L.eq(builder.use("x"), builder.use("y")),
                            L.and_(
                                L.not_(L.lt(builder.use("x"), L.int_(65))),
                                L.not_(L.lt(L.int_(90), builder.use("x"))),
                                L.eq(L.add(builder.use("x"), L.int_(32)), builder.use("y")),
                            ),
                        )
                    ),
                    L.ret(L.false()),
                ),
            ),
            L.ret(L.true()),
        ],
    )
    L.func(
        "date_unit",
        "str",
        "bool",
        lambda: [
            L.ret(L.or_(*[L.call("str_ascii_ci_eq", builder.tuple(builder.use("arg"), L.s(u))) for u in DATE_UNITS]))
        ],
    )
    L.func(
        "to_sql_cast_type",
        "type_prim",
        "str",
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(CAST_TYPE[t])) for t in PRIMS]))],
    )

    def view(x):
        return L.g(x, "view")

    L.func(
        "is_sql_literal",
        "expr",
        "bool",
        lambda: [
            L.ret(
                L.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        *[(t, L.true()) for t in LIT_TAGS],
                        (
                            "lit_array",
                            L.val(
                                L.each(
                                    builder.use("v"),
                                    "el",
                                    L.if_(L.not_(L.call("is_sql_literal", builder.use("el"))), L.ret(L.false())),
                                ),
                                L.true(),
                            ),
                        ),
                        ("paren", L.call("is_sql_literal", builder.use("v"))),
                        (
                            "prefix_op",
                            L.cond(
                                L.is_tag(builder.field(builder.use("v"), "op"), ["minus"]),
                                L.call("is_sql_literal", builder.field(builder.use("v"), "right")),
                                L.false(),
                            ),
                        ),
                    ],
                    L.false(),
                )
            )
        ],
    )

    def any_computed(list_):
        lbl = L.label("ac")
        return builder.module_builder.labeled(
            lbl,
            builder.sequence(
                L.each(
                    list_,
                    "acx",
                    L.if_(L.call("is_computed", builder.use("acx")), builder.module_builder.return_to(lbl, L.true())),
                ),
                builder.module_builder.return_to(lbl, L.false()),
            ),
        )

    L.func(
        "is_computed",
        "expr",
        "bool",
        lambda: [
            L.ret(
                L.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        ("bin_op", L.is_tag(builder.field(builder.use("v"), "op"), ARITH_BITWISE)),
                        ("bin_op_chain", L.is_tag(builder.field(builder.use("v"), "op"), ARITH_BITWISE)),
                        ("prefix_op", L.is_tag(builder.field(builder.use("v"), "op"), ["minus", "bitwise_not"])),
                        ("cast", L.true()),
                        ("extract", L.true()),
                        (
                            "call",
                            L.cond(
                                L.or_(
                                    *[L.eq(builder.field(builder.use("v"), "func"), L.s(f)) for f in PASS_THROUGH_FUNCS]
                                ),
                                any_computed(builder.field(builder.use("v"), "args")),
                                L.true(),
                            ),
                        ),
                        (
                            "case",
                            L.or_(
                                L.val(
                                    L.each(
                                        builder.field(builder.use("v"), "conditions"),
                                        "cc",
                                        L.if_(
                                            L.call("is_computed", builder.field(builder.use("cc"), "res")),
                                            L.ret(L.true()),
                                        ),
                                    ),
                                    L.false(),
                                ),
                                L.match(
                                    builder.field(builder.use("v"), "else_"),
                                    "ce",
                                    [("some", L.call("is_computed", builder.use("ce"))), ("none", L.false())],
                                ),
                            ),
                        ),
                        ("paren", L.call("is_computed", builder.use("v"))),
                        ("collate", L.call("is_computed", builder.field(builder.use("v"), "e"))),
                        ("window", L.call("is_computed", builder.field(builder.use("v"), "expr"))),
                        # `s.returning.len() == 1 && is_computed(&s.returning[0].e)`, over the statement (phase B2)
                        ("select", L.call("select_computed", builder.use("v"))),
                    ],
                    L.false(),
                )
            )
        ],
    )
    # `check_assignable`'s `literal`: an integer literal's value; a u64 beyond i64 holds no value here, which
    # decides every destination the same as the value would (only u64 holds it, `numeric_assignable` agrees)
    L.func(
        "int_literal",
        "expr",
        ("opt", "long"),
        lambda: [
            L.ret(
                L.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        *[
                            (t, L.some("long", mb.as_(builder.use("v"), mb.types_long())))
                            for t in ["lit_i16", "lit_i32", "lit_any_int", "lit_i64", "lit_u32"]
                        ],
                        (
                            "lit_u64",
                            L.cond(L.lt(builder.use("v"), L.long(0)), L.none("long"), L.some("long", builder.use("v"))),
                        ),
                    ],
                    L.none("long"),
                )
            )
        ],
    )

    def zero_of(spec):
        return mb.as_(builder.number(0), L.TL(spec))

    L.func(
        "nonzero_literal",
        "expr",
        "bool",
        lambda: [
            L.ret(
                L.match(
                    view(builder.use("arg")),
                    "v",
                    [
                        *[
                            (t, L.not_(L.eq(builder.use("v"), zero_of(spec))))
                            for t, spec in [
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
                        ("lit_any_decimal", L.call("decimal_nonzero", builder.use("v"))),
                    ],
                    L.false(),
                )
            )
        ],
    )

    # `v.parse::<f64>().map(|v| v != 0.).unwrap_or(false)`: Rust's float grammar (sign, `inf`/`infinity`/`nan`, or
    # digits with an optional point and exponent); zero when every digit is, or when it underflows (below half the
    # smallest subnormal)
    half = half_min_subnormal_digits()

    def ch(c):
        return L.int_(ord(c))

    def at(i):
        return b2i(L.get(builder.use("bs"), i))

    def is_digit(x):
        return L.and_(L.not_(L.lt(x, ch("0"))), L.not_(L.lt(ch("9"), x)))

    def has_more():
        return L.lt(L.cv("i"), builder.use("n"))

    def adv():
        return L.cset("i", L.add(L.cv("i"), L.int_(1)))

    def scan_digits(int_part):
        lbl = L.label("dg")
        return builder.module_builder.labeled(
            lbl,
            builder.module_builder.loop(
                builder.sequence(
                    L.if_(L.not_(has_more()), builder.module_builder.return_label(lbl)),
                    builder.let("c", at(L.cv("i"))),
                    L.if_(L.not_(is_digit(builder.use("c"))), builder.module_builder.return_label(lbl)),
                    L.cset("any_digit", L.true()),
                    *([L.cset("int_len", L.add(L.cv("int_len"), L.int_(1)))] if int_part else []),
                    L.push(builder.use("digits"), L.sub(builder.use("c"), ch("0"))),
                    adv(),
                )
            ),
        )

    L.func(
        "decimal_nonzero",
        "str",
        "bool",
        lambda: [
            builder.let("bs", builder.call(mb.eval_str_utf8(), builder.use("arg"))),
            builder.let("n", L.len_(builder.use("bs"))),
            L.cell("i", L.int_(0)),
            L.if_(L.and_(has_more(), L.or_(L.eq(at(L.cv("i")), ch("+")), L.eq(at(L.cv("i")), ch("-")))), adv()),
            builder.let("rest", L.call("utf8_slice", builder.tuple(builder.use("bs"), L.cv("i")))),
            L.if_(
                L.or_(
                    *[
                        L.call("str_ascii_ci_eq", builder.tuple(builder.use("rest"), L.s(w)))
                        for w in ["inf", "infinity", "nan"]
                    ]
                ),
                L.ret(L.true()),
            ),
            builder.let("digits", L.new_list("int")),
            L.cell("int_len", L.int_(0)),
            L.cell("any_digit", L.false()),
            scan_digits(True),
            L.if_(L.and_(has_more(), L.eq(at(L.cv("i")), ch("."))), adv(), scan_digits(False)),
            L.if_(L.not_(L.cv("any_digit")), L.ret(L.false())),
            L.cell("exp", L.long(0)),
            L.if_(
                L.and_(has_more(), L.or_(L.eq(at(L.cv("i")), ch("e")), L.eq(at(L.cv("i")), ch("E")))),
                adv(),
                L.cell("neg", L.false()),
                L.if_(
                    L.and_(has_more(), L.or_(L.eq(at(L.cv("i")), ch("+")), L.eq(at(L.cv("i")), ch("-")))),
                    L.cset("neg", L.eq(at(L.cv("i")), ch("-"))),
                    adv(),
                ),
                L.cell("exp_digit", L.false()),
                builder.module_builder.labeled(
                    "ed",
                    builder.module_builder.loop(
                        builder.sequence(
                            L.if_(L.not_(has_more()), builder.module_builder.return_label("ed")),
                            builder.let("c", at(L.cv("i"))),
                            L.if_(L.not_(is_digit(builder.use("c"))), builder.module_builder.return_label("ed")),
                            L.cset("exp_digit", L.true()),
                            # saturates: beyond any exponent that matters
                            L.if_(
                                L.lt(L.cv("exp"), L.long(1000000000)),
                                L.cset(
                                    "exp",
                                    L.add(
                                        mb.operator_mul(L.cv("exp"), L.long(10)),
                                        mb.as_(L.sub(builder.use("c"), ch("0")), mb.types_long()),
                                    ),
                                ),
                            ),
                            adv(),
                        )
                    ),
                ),
                L.if_(L.not_(L.cv("exp_digit")), L.ret(L.false())),
                L.if_(L.cv("neg"), L.cset("exp", L.sub(L.long(0), L.cv("exp")))),
            ),
            L.if_(has_more(), L.ret(L.false())),
            # the first nonzero digit and its power of ten
            L.cell("first", L.int_(-1)),
            builder.module_builder.labeled(
                "fz",
                L.range_(
                    L.len_(builder.use("digits")),
                    "j",
                    L.if_(
                        L.not_(L.eq(L.get(builder.use("digits"), builder.use("j")), L.int_(0))),
                        L.cset("first", builder.use("j")),
                        builder.module_builder.return_label("fz"),
                    ),
                ),
            ),
            L.if_(L.lt(L.cv("first"), L.int_(0)), L.ret(L.false())),
            builder.let(
                "k",
                L.add(mb.as_(L.sub(L.sub(L.cv("int_len"), L.int_(1)), L.cv("first")), mb.types_long()), L.cv("exp")),
            ),
            L.if_(L.lt(L.long(-324), builder.use("k")), L.ret(L.true())),
            L.if_(L.lt(builder.use("k"), L.long(-324)), L.ret(L.false())),
            # at 10^-324: nonzero when the digits exceed 2^-1075's
            builder.let("half", builder.call(mb.eval_str_utf8(), L.s(half))),
            L.range_(
                L.len_(builder.use("half")),
                "h",
                builder.let("hd", L.sub(b2i(L.get(builder.use("half"), builder.use("h"))), ch("0"))),
                builder.let("di", L.add(L.cv("first"), builder.use("h"))),
                builder.let(
                    "dd",
                    L.cond(
                        L.lt(builder.use("di"), L.len_(builder.use("digits"))),
                        L.get(builder.use("digits"), builder.use("di")),
                        L.int_(0),
                    ),
                ),
                L.if_(L.lt(builder.use("hd"), builder.use("dd")), L.ret(L.true())),
                L.if_(L.lt(builder.use("dd"), builder.use("hd")), L.ret(L.false())),
            ),
            # equal so far: greater when any further digit is nonzero
            L.range_(
                L.len_(builder.use("digits")),
                "q",
                L.if_(
                    L.and_(
                        L.not_(L.lt(builder.use("q"), L.add(L.cv("first"), L.len_(builder.use("half"))))),
                        L.not_(L.eq(L.get(builder.use("digits"), builder.use("q")), L.int_(0))),
                    ),
                    L.ret(L.true()),
                ),
            ),
            L.ret(L.false()),
        ],
    )
    # the text of the bytes from `start`
    L.func(
        "utf8_slice",
        ("tup", ("list", "byte"), "int"),
        "str",
        lambda: [
            builder.let("out", builder.list_new(mb.types_byte())),
            L.range_(
                L.sub(L.len_(L.a(0)), L.a(1)),
                "i",
                L.push(builder.use("out"), L.get(L.a(0), L.add(L.a(1), builder.use("i")))),
            ),
            L.ret(L.call("utf8", builder.use("out"))),
        ],
    )

    # `check_assignable` over a built expression and its source
    L.func(
        "check_assignable_expr",
        ("tup", "errs", ("list", "str"), "type", ("list", "bt"), ("opt", "expr")),
        None,
        lambda: [
            builder.match_of(
                L.call("assert_scalar", builder.tuple(L.a(0), L.a(1), L.a(3))),
                "r",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    L.call(
                        "check_assignable",
                        builder.tuple(
                            L.a(0),
                            L.a(1),
                            L.a(2),
                            builder.use("r"),
                            L.match(
                                L.a(4), "s", [("some", L.call("is_computed", builder.use("s"))), ("none", L.false())]
                            ),
                            L.match(
                                L.a(4),
                                "s",
                                [("some", L.call("int_literal", builder.use("s"))), ("none", L.none("long"))],
                            ),
                            L.match(
                                L.a(4), "s", [("some", L.call("is_sql_literal", builder.use("s"))), ("none", L.false())]
                            ),
                        ),
                    ),
                ),
            )
        ],
    )
    L.func(
        "check_limit_arg",
        ("tup", "qctx", ("list", "str"), "expr"),
        None,
        lambda: [
            L.if_(
                L.not_(
                    L.is_tag(
                        view(L.a(2)), ["param", "lit_any_int", "lit_i16", "lit_i32", "lit_i64", "lit_u32", "lit_u64"]
                    )
                ),
                cerr(L, L.a(0), L.a(1), "MariaDB only accepts integer literals or parameters in `limit` and `offset`"),
            )
        ],
    )
    L.func(
        "check_limit_type",
        ("tup", "qctx", ("list", "str"), ("list", "bt")),
        None,
        lambda: [
            builder.match_of(
                L.call("assert_scalar", builder.tuple(L.m(L.a(0), "errs"), L.a(1), L.a(2))),
                "t",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    L.if_(
                        L.or_(
                            L.not_(L.is_tag(prim(L, builder.use("t")), INTS)), builder.field(builder.use("t"), "opt")
                        ),
                        cerr(
                            L,
                            L.a(0),
                            L.a(1),
                            "Limits must be non-optional integers, but the expression has type ",
                            L.call("type_debug", builder.use("t")),
                        ),
                    ),
                ),
            )
        ],
    )


# ---- literal text


def declare_literals(L):
    builder, mb = L.builder, L.module_builder

    def b2i(x):
        return mb.as_(x, mb.types_int())

    L.func(
        "str_has_byte",
        ("tup", "str", "int"),
        "bool",
        lambda: [
            L.each(
                builder.call(mb.eval_str_utf8(), L.a(0)),
                "b",
                L.if_(L.eq(b2i(builder.use("b")), L.a(1)), L.ret(L.true())),
            ),
            L.ret(L.false()),
        ],
    )
    digits = "0123456789abcdef"
    # `hex::encode` of a string's UTF-8 bytes
    L.func(
        "str_hex",
        "str",
        "str",
        lambda: [
            builder.let("hex", builder.call(mb.eval_str_utf8(), builder.string(digits))),
            builder.let("out", builder.list_new(mb.types_byte())),
            L.each(
                builder.call(mb.eval_str_utf8(), builder.use("arg")),
                "x",
                builder.let("x0", b2i(builder.use("x"))),
                builder.let(
                    "xi",
                    L.cond(
                        L.lt(builder.use("x0"), L.int_(0)), L.add(builder.use("x0"), L.int_(256)), builder.use("x0")
                    ),
                ),
                L.push(builder.use("out"), L.get(builder.use("hex"), mb.operator_div(builder.use("xi"), L.int_(16)))),
                L.push(builder.use("out"), L.get(builder.use("hex"), mb.operator_mod(builder.use("xi"), L.int_(16)))),
            ),
            L.ret(L.call("utf8", builder.use("out"))),
        ],
    )
    # A string literal's SQL (the crate's `Expr::LitString` build).
    L.func(
        "lit_string_sql",
        ("tup", "errs", ("list", "str"), "str"),
        "str",
        lambda: [
            L.if_(
                L.call("str_has_byte", builder.tuple(L.a(2), L.int_(ord(MARKER)))),
                err(L, L.a(0), L.a(1), "String literals can't contain the character \\u{1}"),
            ),
            L.if_(
                L.call("str_has_byte", builder.tuple(L.a(2), L.int_(ord("\\")))),
                L.ret(L.cat("_utf8mb4 x'", L.call("str_hex", L.a(2)), "'")),
            ),
            L.ret(L.cat("'", L.call("str_replace", builder.tuple(L.a(2), L.s("'"), L.s("''"))), "'")),
        ],
    )
    # `u64` text of a long's bits
    L.func(
        "u64_text",
        "long",
        "str",
        lambda: [
            L.if_(L.not_(L.lt(builder.use("arg"), L.long(0))), L.ret(L.to_s(builder.use("arg")))),
            # bits + 2^64 = (arg - i64::MIN) + 2^63
            builder.let("a", L.sub(builder.use("arg"), big_long(L, -(1 << 63)))),
            L.cell("q", L.add(mb.operator_div(builder.use("a"), L.long(10)), big_long(L, (1 << 63) // 10))),
            L.cell("r", L.add(mb.operator_mod(builder.use("a"), L.long(10)), L.long((1 << 63) % 10))),
            L.if_(
                L.not_(L.lt(L.cv("r"), L.long(10))),
                L.cset("q", L.add(L.cv("q"), L.long(1))),
                L.cset("r", L.sub(L.cv("r"), L.long(10))),
            ),
            L.ret(L.cat(L.to_s(L.cv("q")), L.to_s(L.cv("r")))),
        ],
    )

    def pad(x, width):
        return L.call("pad_long", builder.tuple(x, L.int_(width)))

    # chrono's `%Y-%m-%d %H:%M:%S%.6f` of a naive time in microseconds since the epoch
    L.func(
        "datetime_us_text",
        "long",
        "str",
        lambda: [
            builder.let("q", mb.operator_div(builder.use("arg"), L.long(1000))),
            builder.let(
                "ms",
                L.cond(
                    L.and_(
                        L.lt(builder.use("arg"), L.long(0)),
                        L.not_(L.eq(mb.operator_mul(builder.use("q"), L.long(1000)), builder.use("arg"))),
                    ),
                    L.sub(builder.use("q"), L.long(1)),
                    builder.use("q"),
                ),
            ),
            builder.let("sub", L.sub(builder.use("arg"), mb.operator_mul(builder.use("ms"), L.long(1000)))),
            builder.let("c", L.call("civil_of_ms", builder.use("ms"))),
            L.ret(
                L.cat(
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
                        L.add(mb.operator_mul(builder.field(builder.use("c"), "ms"), L.long(1000)), builder.use("sub")),
                        6,
                    ),
                )
            ),
        ],
    )


# ---- building


def declare_build(L):
    builder, mb = L.builder, L.module_builder
    ctx, path, scope = L.a(0), L.a(1), L.a(2)

    def build(c, pth, sc, x):
        return L.call("expr_build", builder.tuple(c, pth, sc, x))

    def sub(name, x, *seg):
        """`let name = build(x)` under the path segment `seg` (cat parts)."""
        return builder.let(name, build(ctx, pp(L, path, *seg), scope, x))

    def ret_one(tag, sql, opt=None):
        return L.ret(built(L, one_bt(L, simple(L, tag, opt)), sql))

    def ret_tokens(types, t):
        return L.ret(built(L, types, text(L, t)))

    def float_check(v):
        return L.if_(
            L.not_(L.eq(builder.field(L.call("float_digits", L.to_s(v)), "special"), L.s(""))),
            cerr(
                L,
                ctx,
                path,
                "MariaDB doesn't have NaN or infinite floats, but got ",
                L.call("float_display", L.to_s(v)),
            ),
        )

    def lit_case(tag):
        v = builder.use("v")
        if tag == "lit_bool":
            return ret_one("bool", L.cond(v, L.s("true"), L.s("false")))
        if tag == "lit_any_int":
            fits = L.and_(L.not_(L.lt(v, L.long(-(1 << 31)))), L.lt(v, L.long(1 << 31)))
            return L.ret(
                built(
                    L,
                    one_bt(
                        L,
                        simple_of(
                            L,
                            L.cond(
                                L.and_(L.lt(v, L.long(0)), fits),
                                L.var("type_prim", "i32"),
                                L.cond(fits, L.var("type_prim", "any_int"), L.var("type_prim", "i64")),
                            ),
                            L.false(),
                        ),
                    ),
                    L.to_s(v),
                )
            )
        if tag == "lit_any_decimal":
            return ret_one("any_decimal", v)
        if tag == "lit_any_float":
            return builder.sequence(float_check(v), ret_one("any_float", L.call("float_exp", L.to_s(v))))
        if tag in ("lit_i16", "lit_i32", "lit_i64", "lit_u32"):
            return ret_one(tag[4:], L.to_s(v))
        if tag == "lit_u64":
            return ret_one("u64", L.call("u64_text", v))
        if tag == "lit_f32":
            return builder.sequence(
                float_check(v), ret_one("f32", L.cat("cast(", L.call("float_exp", L.to_s(v)), " as float)"))
            )
        if tag == "lit_f64":
            return builder.sequence(float_check(v), ret_one("f64", L.call("float_exp", L.to_s(v))))
        if tag == "lit_string":
            return ret_one("string", L.call("lit_string_sql", builder.tuple(L.m(ctx, "errs"), path, v)))
        if tag == "lit_bytes":
            return ret_one("bytes", L.cat("x'", L.call("bytes_hex", v), "'"))
        if tag == "lit_datetime":
            return ret_one("datetime", L.cat("timestamp '", L.call("datetime_us_text", v), "'"))
        if tag in ("lit_date", "lit_time", "lit_timestamp"):
            keyword, ptag = {
                "lit_date": ("date", "any_date"),
                "lit_time": ("time", "any_time"),
                "lit_timestamp": ("timestamp", "any_datetime"),
            }[tag]
            return builder.sequence(
                builder.let("out", tok(L)),
                ts(L, builder.use("out"), keyword),
                ts(L, builder.use("out"), L.call("lit_string_sql", builder.tuple(L.m(ctx, "errs"), path, v))),
                L.ret(built(L, one_bt(L, simple(L, ptag)), text(L, builder.use("out")))),
            )
        raise ValueError(tag)

    def lit_array_case():
        v = builder.use("v")
        return builder.sequence(
            L.if_(
                L.not_(L.is_tag(builder.use("parent"), ["comparison", "in_list"])),
                cerr(
                    L, ctx, path, "MariaDB doesn't have arrays; lists can only be used with `in` or for comparing rows"
                ),
            ),
            L.if_(L.eq(L.len_(v), L.int_(0)), cerr(L, ctx, path, "MariaDB doesn't allow empty lists")),
            *row_body(L, ctx, path, scope, v),
        )

    def local_binding(name):
        return L.mk("binding", entry("id", name), entry("table_id", L.s("")))

    def marker(*parts):
        return L.cat(MARKER, *parts, MARKER)

    def param_case():
        v = builder.use("v")
        name = builder.field(v, "name")
        return builder.sequence(
            builder.let("out", tok(L)),
            builder.let("ppath", pp(L, path, "Param (", name, ")")),
            builder.let("t", builder.field(v, "type")),
            L.if_(
                builder.call_method(L.g(ctx, "list_index"), "has", name),
                cerr(L, ctx, builder.use("ppath"), "Parameter ", name, " is used both as a list and as a single value"),
            ),
            L.ifel(
                builder.call_method(L.g(ctx, "arg_index"), "has", name),
                [
                    builder.let(
                        "prev_t",
                        L.get(
                            builder.field(
                                L.get(
                                    L.g(ctx, "args"),
                                    mb.as_(builder.call_method(L.g(ctx, "arg_index"), "get", name), mb.types_int()),
                                ),
                                "types",
                            ),
                            L.int_(0),
                        ),
                    ),
                    L.if_(
                        L.not_(L.call("type_eq", builder.tuple(builder.use("t"), builder.use("prev_t")))),
                        cerr(
                            L,
                            ctx,
                            builder.use("ppath"),
                            "Parameter ",
                            name,
                            " specified with multiple types: ",
                            L.call("type_debug", builder.use("t")),
                            ", ",
                            L.call("type_debug", builder.use("prev_t")),
                        ),
                    ),
                ],
                [
                    builder.call_method(
                        L.g(ctx, "arg_index"),
                        "put",
                        builder.tuple(name, mb.as_(L.len_(L.g(ctx, "args")), L.TL("int_box"))),
                    ),
                    L.push(
                        L.g(ctx, "args"),
                        L.mk(
                            "arg_decl",
                            entry("name", name),
                            entry("list", L.false()),
                            entry("types", L.new_list("type", builder.use("t"))),
                        ),
                    ),
                ],
            ),
            builder.let("qi", L.m(ctx, "push_query_arg", L.var("query_arg", "single", name))),
            builder.let("mk", marker(L.to_s(builder.use("qi")))),
            L.ifel(
                L.is_tag(prim(L, builder.use("t")), ["decimal"]),
                [
                    ts(L, builder.use("out"), "cast("),
                    ts(L, builder.use("out"), builder.use("mk")),
                    ts(L, builder.use("out"), "as decimal(65, 30))"),
                ],
                [ts(L, builder.use("out"), builder.use("mk"))],
            ),
            ret_tokens(
                L.new_list("bt", L.mk("bt", entry("binding", local_binding(name)), entry("type", builder.use("t")))),
                builder.use("out"),
            ),
        )

    def param_list_case():
        v = builder.use("v")
        name = builder.field(v, "name")
        types = builder.field(v, "types")
        return builder.sequence(
            builder.let("out", tok(L)),
            builder.let("ppath", pp(L, path, "Param list (", name, ")")),
            L.if_(
                L.not_(L.is_tag(builder.use("parent"), ["in_list"])),
                cerr(
                    L,
                    ctx,
                    builder.use("ppath"),
                    "List parameters can only be used as the list in `in (...)` or `not in (...)`",
                ),
            ),
            L.if_(
                L.not_(L.call("list_param_values", builder.tuple(ctx, builder.use("ppath"), name, types))),
                L.ret(empty_built(L)),
            ),
            builder.let("width", L.len_(types)),
            builder.let("tpl", L.call("list_param_templates", types)),
            builder.let(
                "template",
                L.cond(
                    L.eq(builder.use("width"), L.int_(1)),
                    L.join(builder.use("tpl"), ""),
                    L.cat("(", L.join(builder.use("tpl"), ", "), ")"),
                ),
            ),
            builder.let(
                "qi",
                L.m(
                    ctx,
                    "push_query_arg",
                    L.var(
                        "query_arg",
                        "list",
                        L.mk(
                            "query_arg_list",
                            entry("name", name),
                            entry("template", builder.use("template")),
                            entry("width", builder.use("width")),
                        ),
                    ),
                ),
            ),
            ts(L, builder.use("out"), marker("L", L.to_s(builder.use("qi")))),
            builder.let("rt", L.new_list("bt")),
            L.each(
                types,
                "pt",
                L.push(
                    builder.use("rt"),
                    L.mk("bt", entry("binding", local_binding(name)), entry("type", builder.use("pt"))),
                ),
            ),
            ret_tokens(builder.use("rt"), builder.use("out")),
        )

    def field_ref_debug(f):
        return L.cat(
            "FieldRef { field_id: ",
            quoted(L, builder.field(f, "field_id")),
            ", table_id: ",
            quoted(L, builder.field(f, "table_id")),
            " }",
        )

    def field_case():
        v = builder.use("v")
        fid = builder.field(v, "field_id")
        tbl = builder.field(v, "table_id")

        def collect(sc):
            return L.each(
                L.g(sc, "entries"),
                "se",
                L.if_(
                    L.eq(builder.field(builder.use("se"), "binding", "id"), fid),
                    L.push(builder.use("found_list"), builder.field(builder.use("se"), "type")),
                ),
            )

        return builder.sequence(
            builder.let("name", L.mk("binding", entry("id", fid), entry("table_id", tbl))),
            L.cell("found", L.call("scope_get", builder.tuple(scope, builder.use("name")))),
            L.if_(
                L.not_(L.is_some(L.cv("found"))),
                builder.module_builder.labeled(
                    "os",
                    outer_rev(
                        L,
                        ctx,
                        "osc",
                        builder.match_of(
                            L.call("scope_get", builder.tuple(builder.use("osc"), builder.use("name"))),
                            "ot",
                            None,
                            (
                                "some",
                                builder.sequence(
                                    L.cset("found", L.some("type", builder.use("ot"))),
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
                L.match(
                    L.cv("found"),
                    "ft",
                    [
                        ("some", builder.use("ft")),
                        (
                            "none",
                            L.val(
                                L.if_(
                                    L.not_(L.eq(tbl, L.s(""))),
                                    builder.let("avail", L.new_list("str")),
                                    L.each(
                                        L.g(scope, "entries"),
                                        "se",
                                        L.push(
                                            builder.use("avail"),
                                            L.call("binding_text", builder.field(builder.use("se"), "binding")),
                                        ),
                                    ),
                                    builder.let("sorted", L.call("strs_sorted", builder.use("avail"))),
                                    builder.let("quoted", L.new_list("str")),
                                    L.each(
                                        builder.use("sorted"),
                                        "sx",
                                        L.push(builder.use("quoted"), quoted(L, builder.use("sx"))),
                                    ),
                                    cerr(
                                        L,
                                        ctx,
                                        path,
                                        "Expression references ",
                                        field_ref_debug(v),
                                        " but this field isn't available here (available fields: [",
                                        L.join(builder.use("quoted"), ", "),
                                        "])",
                                    ),
                                    L.ret(empty_built(L)),
                                ),
                                builder.let("found_list", L.new_list("type")),
                                collect(scope),
                                L.if_(
                                    L.eq(L.len_(builder.use("found_list")), L.int_(0)),
                                    builder.module_builder.labeled(
                                        "os2",
                                        outer_rev(
                                            L,
                                            ctx,
                                            "osc2",
                                            collect(builder.use("osc2")),
                                            L.if_(
                                                L.lt(L.int_(0), L.len_(builder.use("found_list"))),
                                                builder.module_builder.return_label("os2"),
                                            ),
                                        ),
                                    ),
                                ),
                                L.if_(
                                    L.lt(L.int_(1), L.len_(builder.use("found_list"))),
                                    cerr(
                                        L,
                                        ctx,
                                        path,
                                        "Field ",
                                        quoted(L, fid),
                                        " is ambiguous (found in multiple tables)",
                                    ),
                                    L.ret(empty_built(L)),
                                ),
                                L.if_(
                                    L.eq(L.len_(builder.use("found_list")), L.int_(0)),
                                    cerr(L, ctx, path, "Field ", quoted(L, fid), " not found in any table"),
                                    L.ret(empty_built(L)),
                                ),
                                L.get(builder.use("found_list"), L.int_(0)),
                            ),
                        ),
                    ],
                ),
            ),
            builder.let("out", tok(L)),
            L.ifel(
                L.eq(tbl, L.s("")),
                [tid(L, builder.use("out"), fid)],
                [
                    builder.let("aliases", L.g(ctx, "table_aliases")),
                    builder.let("aliased", builder.call_method(builder.use("aliases"), "has", tbl)),
                    builder.let(
                        "real_table",
                        L.cond(builder.use("aliased"), builder.call_method(builder.use("aliases"), "get", tbl), tbl),
                    ),
                    L.ifel(
                        builder.call_method(L.g(ctx, "tables"), "has", builder.use("real_table")),
                        [
                            builder.let(
                                "info", builder.call_method(L.g(ctx, "tables"), "get", builder.use("real_table"))
                            ),
                            tid(
                                L,
                                builder.use("out"),
                                L.cond(builder.use("aliased"), tbl, L.g(builder.use("info"), "sql_name")),
                            ),
                            ts(L, builder.use("out"), "."),
                            tid(
                                L,
                                builder.use("out"),
                                L.match(
                                    L.call("table_info_field", builder.tuple(builder.use("info"), fid)),
                                    "fi",
                                    [("some", builder.field(builder.use("fi"), "sql_name")), ("none", fid)],
                                ),
                            ),
                        ],
                        [
                            tid(L, builder.use("out"), tbl),
                            ts(L, builder.use("out"), "."),
                            tid(L, builder.use("out"), fid),
                        ],
                    ),
                ],
            ),
            ret_tokens(
                L.new_list("bt", L.mk("bt", entry("binding", builder.use("name")), entry("type", builder.use("t")))),
                builder.use("out"),
            ),
        )

    def wrapped_sql(x, b):
        """`b`'s SQL, parenthesized when the source `x` is a binary operation."""
        return L.cond(
            L.is_tag(L.g(x, "view"), ["bin_op", "bin_op_chain"]),
            L.cat("( ", builder.field(b, "sql"), " )"),
            builder.field(b, "sql"),
        )

    def chain_case():
        v = builder.use("v")
        op = builder.field(v, "op")
        return builder.sequence(
            L.if_(
                L.not_(L.is_tag(op, ["and", "or", "xor"])),
                cerr(
                    L,
                    ctx,
                    path,
                    "Operator chains are only supported for and/or/xor, not ",
                    L.call("binop_debug", op),
                ),
                L.ret(empty_built(L)),
            ),
            builder.let("token", L.match(op, "_", [(t, L.s(t)) for t in ["and", "or", "xor"]], L.s(""))),
            *chain_body(L, ctx, path, scope, v, simple, wrapped_sql),
        )

    def prefix_case():
        v = builder.use("v")
        op = builder.field(v, "op")
        negated = {"any_int": "i32", "f32": "f64"}
        for t in ["bool", "i8", "i16", "i32", "u8", "u16", "u32", "u64"]:
            negated[t] = "i64"

        def numeric_check(what):
            return L.if_(
                L.and_(
                    L.not_(L.is_some(L.call("numeric_class", prim(L, builder.use("x"))))),
                    L.not_(L.is_tag(prim(L, builder.use("x")), ["any_null"])),
                ),
                cerr(L, ctx, path, what, pdebug(L, builder.use("x"))),
            )

        return builder.sequence(
            builder.let("out", tok(L)),
            sub("rb", builder.field(v, "right"), "Prefix op"),
            builder.let("rt", builder.field(builder.use("rb"), "type")),
            L.cell("res_t", builder.use("rt")),
            builder.match_of(
                op,
                "_",
                None,
                (
                    "not",
                    builder.sequence(
                        L.call("check_bool", builder.tuple(ctx, path, builder.use("rt"))),
                        L.cset(
                            "res_t",
                            map_bt(
                                L,
                                builder.use("rt"),
                                lambda x: bt_retype(L, x, with_prim(L, builder.field(x, "type"), "bool")),
                            ),
                        ),
                    ),
                ),
                (
                    "bitwise_not",
                    builder.sequence(
                        builder.let("nt", L.new_list("bt")),
                        L.each(
                            builder.use("rt"),
                            "xb",
                            builder.let("x", builder.field(builder.use("xb"), "type")),
                            numeric_check("`~` needs a number, but got "),
                            L.push(
                                builder.use("nt"),
                                bt_retype(L, builder.use("xb"), with_prim(L, builder.use("x"), "u64")),
                            ),
                        ),
                        L.cset("res_t", builder.use("nt")),
                    ),
                ),
                (
                    "minus",
                    builder.sequence(
                        builder.let("nt", L.new_list("bt")),
                        L.each(
                            builder.use("rt"),
                            "xb",
                            builder.let("x", builder.field(builder.use("xb"), "type")),
                            numeric_check("Negation needs a number, but got "),
                            L.push(
                                builder.use("nt"),
                                bt_retype(
                                    L,
                                    builder.use("xb"),
                                    L.match(
                                        prim(L, builder.use("x")),
                                        "_",
                                        [(t, with_prim(L, builder.use("x"), n)) for t, n in negated.items()],
                                        builder.use("x"),
                                    ),
                                ),
                            ),
                        ),
                        L.cset("res_t", builder.use("nt")),
                    ),
                ),
            ),
            ts(L, builder.use("out"), L.match(op, "_", [(t, L.s(tk)) for t, tk in PREFIX_OPS])),
            ts(L, builder.use("out"), wrapped_sql(builder.field(v, "right"), builder.use("rb"))),
            ret_tokens(L.cv("res_t"), builder.use("out")),
        )

    def call_case():
        v = builder.use("v")
        return builder.sequence(
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), L.cat(builder.field(v, "func"), "(")),
            L.if_(builder.field(v, "distinct"), ts(L, builder.use("out"), "distinct")),
            builder.let(
                "date_fn",
                L.or_(
                    *[L.eq(builder.field(v, "func"), L.s(f)) for f in ["date_add", "date_sub", "adddate", "subdate"]]
                ),
            ),
            builder.let("arg_types", L.new_list(("list", "bt"))),
            L.cell("i", L.int_(0)),
            L.each(
                builder.field(v, "args"),
                "ca",
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, builder.use("out"), ",")),
                L.if_(
                    L.and_(L.eq(L.cv("i"), L.int_(1)), builder.use("date_fn")),
                    L.m(ctx, "set_parent", L.var("parent", "interval")),
                ),
                builder.let("cb", build(ctx, pp(L, path, "Call arg ", L.to_s(L.cv("i"))), scope, builder.use("ca"))),
                ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
                L.push(builder.use("arg_types"), builder.field(builder.use("cb"), "type")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            ts(L, builder.use("out"), ")"),
            ret_tokens(
                builder.call(
                    builder.field(L.TL("compute_type"), "compute"),
                    builder.tuple(builder.field(v, "compute_type"), ctx, path, builder.use("arg_types")),
                ),
                builder.use("out"),
            ),
        )

    def window_case():
        v = builder.use("v")
        return builder.sequence(
            builder.let("out", tok(L)),
            sub("wb", builder.field(v, "expr"), "Window expr"),
            ts(L, builder.use("out"), builder.field(builder.use("wb"), "sql")),
            ts(L, builder.use("out"), "over"),
            builder.match_of(
                builder.field(v, "over"),
                "ov",
                None,
                ("named", tid(L, builder.use("out"), builder.use("ov"))),
                (
                    "spec",
                    builder.sequence(
                        ts(L, builder.use("out"), "("),
                        ts(
                            L,
                            builder.use("out"),
                            L.call(
                                "window_spec_build", builder.tuple(ctx, pp(L, path, "Over"), scope, builder.use("ov"))
                            ),
                        ),
                        ts(L, builder.use("out"), ")"),
                    ),
                ),
            ),
            ret_tokens(builder.field(builder.use("wb"), "type"), builder.use("out")),
        )

    def subselect(seg):
        return [
            L.m(ctx, "push_outer", L.call("scope_clone", scope)),
            builder.let(
                "sb",
                L.call(
                    "select_build", builder.tuple(builder.use("v"), ctx, pp(L, path, seg), L.var("res_count", "many"))
                ),
            ),
            L.m(ctx, "pop_outer"),
        ]

    def select_case():
        return builder.sequence(
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), "("),
            builder.let("in_set_op", L.is_tag(builder.use("parent"), ["in_list"])),
            *subselect("Subselect"),
            ts(L, builder.use("out"), builder.field(builder.use("sb"), "sql")),
            ts(L, builder.use("out"), ")"),
            ret_tokens(
                L.cond(
                    builder.use("in_set_op"),
                    builder.field(builder.use("sb"), "type"),
                    map_bt(
                        L,
                        builder.field(builder.use("sb"), "type"),
                        lambda x: bt_retype(L, x, with_opt(L, builder.field(x, "type"), L.true())),
                    ),
                ),
                builder.use("out"),
            ),
        )

    def exists_case():
        return builder.sequence(
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), "exists ("),
            *subselect("Exists"),
            ts(L, builder.use("out"), builder.field(builder.use("sb"), "sql")),
            ts(L, builder.use("out"), ")"),
            ret_tokens(one_bt(L, simple(L, "bool")), builder.use("out")),
        )

    temporal_dt = [t for t in PRIMS if TEMPORAL.get(t) in ("datetime", "time")]
    temporal_any = [t for t in PRIMS if t in TEMPORAL]

    def cast_case():
        v = builder.use("v")
        ct = builder.field(v, "type")
        return builder.sequence(
            builder.let("out", tok(L)),
            sub("cb", builder.field(v, "e"), "Cast"),
            builder.let(
                "max_args",
                L.cond(
                    L.is_tag(prim(L, ct), ["any_decimal", "decimal"]),
                    L.int_(2),
                    L.cond(L.is_tag(prim(L, ct), ["string", "bytes"] + temporal_dt), L.int_(1), L.int_(0)),
                ),
            ),
            L.if_(
                L.lt(builder.use("max_args"), L.len_(builder.field(v, "type_args"))),
                cerr(
                    L,
                    ctx,
                    path,
                    "Cast to ",
                    pdebug(L, ct),
                    " takes at most ",
                    L.to_s(builder.use("max_args")),
                    " arguments but got ",
                    L.to_s(L.len_(builder.field(v, "type_args"))),
                ),
            ),
            L.if_(
                L.and_(
                    L.is_tag(prim(L, ct), ["any_decimal", "decimal"]),
                    L.eq(L.len_(builder.field(v, "type_args")), L.int_(0)),
                ),
                cerr(
                    L,
                    ctx,
                    path,
                    "Cast to decimal needs a precision (and usually a scale), since MariaDB's default `decimal(10,0)` "
                    "rounds to an integer",
                ),
            ),
            builder.let(
                "got",
                L.call(
                    "assert_scalar",
                    builder.tuple(L.m(ctx, "errs"), pp(L, path, "Cast"), builder.field(builder.use("cb"), "type")),
                ),
            ),
            L.if_(
                L.is_tag(prim(L, ct), ["bool", "i8", "i16", "i32", "u8", "u16", "u32"]),
                cerr(
                    L,
                    ctx,
                    path,
                    "MariaDB can't cast to ",
                    pdebug(L, ct),
                    ", integer casts (`signed`, `unsigned`) produce 64-bit integers",
                ),
            ),
            ts(L, builder.use("out"), "cast("),
            ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            ts(L, builder.use("out"), "as"),
            ts(L, builder.use("out"), L.call("to_sql_cast_type", prim(L, ct))),
            L.if_(
                L.lt(L.int_(0), L.len_(builder.field(v, "type_args"))),
                ts(L, builder.use("out"), "("),
                L.cell("ai", L.int_(0)),
                L.each(
                    builder.field(v, "type_args"),
                    "ta",
                    L.if_(L.lt(L.int_(0), L.cv("ai")), ts(L, builder.use("out"), ",")),
                    ts(L, builder.use("out"), L.to_s(builder.use("ta"))),
                    L.cset("ai", L.add(L.cv("ai"), L.int_(1))),
                ),
                ts(L, builder.use("out"), ")"),
            ),
            ts(L, builder.use("out"), ")"),
            ret_tokens(
                one_bt(
                    L,
                    with_opt(
                        L,
                        ct,
                        L.or_(
                            builder.field(ct, "opt"),
                            L.match(
                                builder.use("got"),
                                "g",
                                [("some", builder.field(builder.use("g"), "opt")), ("none", L.false())],
                            ),
                            L.is_tag(prim(L, ct), temporal_any),
                        ),
                    ),
                ),
                builder.use("out"),
            ),
        )

    L.order_list_into = partial(order_list, L, ctx, path, scope)

    def group_concat_case():
        v = builder.use("v")
        return builder.sequence(
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), "group_concat("),
            L.cell("binary", L.false()),
            L.if_(builder.field(v, "distinct"), ts(L, builder.use("out"), "distinct")),
            L.cell("i", L.int_(0)),
            L.each(
                builder.field(v, "args"),
                "ga",
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, builder.use("out"), ",")),
                builder.let("gpath", pp(L, path, "Arg ", L.to_s(L.cv("i")))),
                builder.let("gb", build(ctx, builder.use("gpath"), scope, builder.use("ga"))),
                builder.match_of(
                    L.call(
                        "assert_scalar",
                        builder.tuple(L.m(ctx, "errs"), builder.use("gpath"), builder.field(builder.use("gb"), "type")),
                    ),
                    "gt",
                    None,
                    ("some", L.cset("binary", L.or_(L.cv("binary"), L.is_tag(prim(L, builder.use("gt")), ["bytes"])))),
                    ("none", builder.sequence()),
                ),
                ts(L, builder.use("out"), builder.field(builder.use("gb"), "sql")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(builder.field(v, "order_by"))),
                ts(L, builder.use("out"), "order by"),
                order_list(L, ctx, path, scope, builder.use("out"), builder.field(v, "order_by"), "Order by "),
            ),
            builder.match_of(
                builder.field(v, "separator"),
                "sep",
                builder.sequence(),
                (
                    "some",
                    L.ifel(
                        L.call("str_has_byte", builder.tuple(builder.use("sep"), L.int_(ord("\\")))),
                        [
                            ts(L, builder.use("out"), "separator"),
                            ts(L, builder.use("out"), L.cat("x'", L.call("str_hex", builder.use("sep")), "'")),
                        ],
                        [
                            builder.let(
                                "sb",
                                build(
                                    ctx, pp(L, path, "Separator"), scope, mkexpr(L, "lit_string", builder.use("sep"))
                                ),
                            ),
                            ts(L, builder.use("out"), "separator"),
                            ts(L, builder.use("out"), builder.field(builder.use("sb"), "sql")),
                        ],
                    ),
                ),
            ),
            builder.match_of(
                builder.field(v, "limit"),
                "lim",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("lpath", pp(L, path, "Limit")),
                        L.call("check_limit_arg", builder.tuple(ctx, builder.use("lpath"), builder.use("lim"))),
                        builder.let("lb", build(ctx, builder.use("lpath"), scope, builder.use("lim"))),
                        L.call(
                            "check_limit_type",
                            builder.tuple(ctx, builder.use("lpath"), builder.field(builder.use("lb"), "type")),
                        ),
                        ts(L, builder.use("out"), "limit"),
                        ts(L, builder.use("out"), builder.field(builder.use("lb"), "sql")),
                    ),
                ),
            ),
            ts(L, builder.use("out"), ")"),
            ret_tokens(
                one_bt(
                    L,
                    simple_of(
                        L, L.cond(L.cv("binary"), L.var("type_prim", "bytes"), L.var("type_prim", "string")), L.true()
                    ),
                ),
                builder.use("out"),
            ),
        )

    def extract_case():
        v = builder.use("v")
        return builder.sequence(
            builder.let("out", tok(L)),
            sub("xb", builder.field(v, "e"), "Extract"),
            ts(L, builder.use("out"), "extract("),
            ts(L, builder.use("out"), builder.field(v, "unit")),
            ts(L, builder.use("out"), "from"),
            ts(L, builder.use("out"), builder.field(builder.use("xb"), "sql")),
            ts(L, builder.use("out"), ")"),
            ret_tokens(
                one_bt(L, simple(L, "i64", any_opt(L, builder.field(builder.use("xb"), "type")))), builder.use("out")
            ),
        )

    def interval_case():
        v = builder.use("v")
        return builder.sequence(
            L.if_(
                L.not_(L.is_tag(builder.use("parent"), ["interval"])),
                cerr(
                    L,
                    ctx,
                    path,
                    "MariaDB only allows `interval` as the second argument of `date_add`-style functions, or added to "
                    "or subtracted from a date (`x + interval ...`, `interval ... + x`, `x - interval ...`)",
                ),
            ),
            builder.let("out", tok(L)),
            sub("ib", builder.field(v, "value"), "Interval"),
            ts(L, builder.use("out"), "interval"),
            ts(L, builder.use("out"), builder.field(builder.use("ib"), "sql")),
            ts(L, builder.use("out"), builder.field(v, "unit")),
            ret_tokens(
                one_bt(L, simple(L, "any_null", any_opt(L, builder.field(builder.use("ib"), "type")))),
                builder.use("out"),
            ),
        )

    def trim_case():
        v = builder.use("v")
        return builder.sequence(
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), "trim("),
            L.cell("topt", L.false()),
            builder.match_of(
                builder.field(v, "where"),
                "tw",
                builder.sequence(),
                (
                    "some",
                    ts(L, builder.use("out"), L.match(builder.use("tw"), "_", [(t, L.s(t)) for t in TRIM_WHERES])),
                ),
            ),
            builder.match_of(
                builder.field(v, "what"),
                "what",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        sub("wb", builder.use("what"), "Trim characters"),
                        L.cset("topt", L.or_(L.cv("topt"), any_opt(L, builder.field(builder.use("wb"), "type")))),
                        ts(L, builder.use("out"), builder.field(builder.use("wb"), "sql")),
                    ),
                ),
            ),
            L.if_(
                L.or_(L.is_some(builder.field(v, "where")), L.is_some(builder.field(v, "what"))),
                ts(L, builder.use("out"), "from"),
            ),
            sub("tb", builder.field(v, "e"), "Trim"),
            L.cset("topt", L.or_(L.cv("topt"), any_opt(L, builder.field(builder.use("tb"), "type")))),
            L.cell("tbin", L.false()),
            L.each(
                builder.field(builder.use("tb"), "type"),
                "x",
                L.if_(L.is_tag(prim(L, builder.field(builder.use("x"), "type")), ["bytes"]), L.cset("tbin", L.true())),
            ),
            ts(L, builder.use("out"), builder.field(builder.use("tb"), "sql")),
            ts(L, builder.use("out"), ")"),
            ret_tokens(
                one_bt(
                    L,
                    simple_of(
                        L,
                        L.cond(L.cv("tbin"), L.var("type_prim", "bytes"), L.var("type_prim", "string")),
                        L.cv("topt"),
                    ),
                ),
                builder.use("out"),
            ),
        )

    def collate_case():
        v = builder.use("v")
        return builder.sequence(
            builder.let("out", tok(L)),
            sub("cb", builder.field(v, "e"), "Collate"),
            ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            ts(L, builder.use("out"), "collate"),
            tid(L, builder.use("out"), builder.field(v, "collation")),
            ret_tokens(builder.field(builder.use("cb"), "type"), builder.use("out")),
        )

    def like_case():
        v = builder.use("v")

        def check_str(bt_list, seg):
            return builder.match_of(
                L.call("assert_scalar", builder.tuple(L.m(ctx, "errs"), pp(L, path, seg), bt_list)),
                "gt",
                None,
                (
                    "some",
                    L.if_(
                        L.not_(L.is_tag(prim(L, builder.use("gt")), ["string", "bytes", "any_null"])),
                        cerr(
                            L,
                            ctx,
                            pp(L, path, seg),
                            "Expected a string or bytes but got ",
                            pdebug(L, builder.use("gt")),
                        ),
                    ),
                ),
                ("none", builder.sequence()),
            )

        return builder.sequence(
            builder.let("out", tok(L)),
            sub("lx", builder.field(v, "expr"), "Like expr"),
            sub("lp", builder.field(v, "pattern"), "Like pattern"),
            check_str(builder.field(builder.use("lx"), "type"), "Like expr"),
            check_str(builder.field(builder.use("lp"), "type"), "Like pattern"),
            L.cell(
                "aopt", any_opt(L, builder.field(builder.use("lx"), "type"), builder.field(builder.use("lp"), "type"))
            ),
            ts(L, builder.use("out"), builder.field(builder.use("lx"), "sql")),
            ts(L, builder.use("out"), L.cond(builder.field(v, "negated"), L.s("not like"), L.s("like"))),
            ts(L, builder.use("out"), builder.field(builder.use("lp"), "sql")),
            builder.match_of(
                builder.field(v, "escape"),
                "esc",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("epath", pp(L, path, "Like escape")),
                        builder.let("le", build(ctx, builder.use("epath"), scope, builder.use("esc"))),
                        builder.match_of(
                            L.call(
                                "assert_scalar",
                                builder.tuple(
                                    L.m(ctx, "errs"), builder.use("epath"), builder.field(builder.use("le"), "type")
                                ),
                            ),
                            "et",
                            None,
                            (
                                "some",
                                L.drop(
                                    L.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            ctx, builder.use("epath"), builder.use("et"), simple(L, "string")
                                        ),
                                    )
                                ),
                            ),
                            ("none", builder.sequence()),
                        ),
                        L.cset("aopt", L.or_(L.cv("aopt"), any_opt(L, builder.field(builder.use("le"), "type")))),
                        ts(L, builder.use("out"), "escape"),
                        ts(L, builder.use("out"), builder.field(builder.use("le"), "sql")),
                    ),
                ),
            ),
            ret_tokens(one_bt(L, simple(L, "bool", L.cv("aopt"))), builder.use("out")),
        )

    def case_case():
        v = builder.use("v")

        def merge(seg_path, b):
            return L.cset(
                "res_type",
                L.some(
                    ("list", "bt"),
                    L.match(
                        L.cv("res_type"),
                        "prt",
                        [
                            (
                                "some",
                                L.call(
                                    "check_general_same",
                                    builder.tuple(ctx, seg_path, builder.use("prt"), builder.field(b, "type")),
                                ),
                            ),
                            ("none", builder.field(b, "type")),
                        ],
                    ),
                ),
            )

        return builder.sequence(
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), "case"),
            builder.let(
                "op_type",
                L.match(
                    builder.field(v, "operand"),
                    "opnd",
                    [
                        (
                            "some",
                            L.val(
                                builder.let("ob", build(ctx, pp(L, path, "Case operand"), scope, builder.use("opnd"))),
                                ts(L, builder.use("out"), builder.field(builder.use("ob"), "sql")),
                                L.some(("list", "bt"), builder.field(builder.use("ob"), "type")),
                            ),
                        ),
                        ("none", L.none(("list", "bt"))),
                    ],
                ),
            ),
            L.cell("res_type", L.none(("list", "bt"))),
            L.cell("i", L.int_(0)),
            L.each(
                builder.field(v, "conditions"),
                "br",
                ts(L, builder.use("out"), "when"),
                builder.let("cpath", pp(L, path, "Case condition ", L.to_s(L.cv("i")))),
                builder.let("cb", build(ctx, builder.use("cpath"), scope, builder.field(builder.use("br"), "cond"))),
                builder.match_of(
                    builder.use("op_type"),
                    "opt_t",
                    None,
                    (
                        "some",
                        L.drop(
                            L.call(
                                "check_general_same",
                                builder.tuple(
                                    ctx,
                                    builder.use("cpath"),
                                    builder.use("opt_t"),
                                    builder.field(builder.use("cb"), "type"),
                                ),
                            )
                        ),
                    ),
                    (
                        "none",
                        L.call(
                            "check_bool",
                            builder.tuple(ctx, builder.use("cpath"), builder.field(builder.use("cb"), "type")),
                        ),
                    ),
                ),
                ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
                ts(L, builder.use("out"), "then"),
                builder.let("rpath", pp(L, path, "Case result ", L.to_s(L.cv("i")))),
                builder.let("rb", build(ctx, builder.use("rpath"), scope, builder.field(builder.use("br"), "res"))),
                merge(builder.use("rpath"), builder.use("rb")),
                ts(L, builder.use("out"), builder.field(builder.use("rb"), "sql")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            builder.match_of(
                builder.field(v, "else_"),
                "els",
                builder.match_of(
                    L.cv("res_type"),
                    "prt",
                    builder.sequence(),
                    (
                        "some",
                        L.cset(
                            "res_type",
                            L.some(
                                ("list", "bt"),
                                map_bt(
                                    L,
                                    builder.use("prt"),
                                    lambda x: bt_retype(L, x, with_opt(L, builder.field(x, "type"), L.true())),
                                ),
                            ),
                        ),
                    ),
                ),
                (
                    "some",
                    builder.sequence(
                        ts(L, builder.use("out"), "else"),
                        builder.let("epath", pp(L, path, "Case else")),
                        builder.let("eb", build(ctx, builder.use("epath"), scope, builder.use("els"))),
                        merge(builder.use("epath"), builder.use("eb")),
                        ts(L, builder.use("out"), builder.field(builder.use("eb"), "sql")),
                    ),
                ),
            ),
            ts(L, builder.use("out"), "end"),
            builder.match_of(
                L.cv("res_type"),
                "rt",
                None,
                ("some", ret_tokens(builder.use("rt"), builder.use("out"))),
                (
                    "none",
                    builder.sequence(
                        cerr(L, ctx, path, "Case must have at least one branch"),
                        ret_tokens(L.new_list("bt"), builder.use("out")),
                    ),
                ),
            ),
        )

    def paren_case():
        return builder.sequence(
            builder.let("out", tok(L)),
            sub("pb", builder.use("v"), "Paren"),
            ts(L, builder.use("out"), "("),
            ts(L, builder.use("out"), builder.field(builder.use("pb"), "sql")),
            ts(L, builder.use("out"), ")"),
            ret_tokens(builder.field(builder.use("pb"), "type"), builder.use("out")),
        )

    def expr_build():
        v = builder.use("v")
        return [
            builder.let("parent", L.g(ctx, "expr_parent")),
            L.m(ctx, "set_parent", L.var("parent", "other")),
            L.match(
                L.g(L.a(3), "view"),
                "v",
                [
                    ("lit_array", lit_array_case()),
                    (
                        "lit_null",
                        L.ret(built(L, one_bt(L, L.mk("type", entry("opt", L.true()), entry("type", v))), L.s("null"))),
                    ),
                    *[(tag, lit_case(tag)) for tag, _ in LITS],
                    ("param", param_case()),
                    ("param_list", param_list_case()),
                    ("field", field_case()),
                    (
                        "bin_op",
                        L.ret(L.call("bin_op_build", builder.tuple(ctx, path, scope, v))),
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
                            builder.let("out", tok(L)),
                            ts(L, builder.use("out"), "*"),
                            ret_tokens(L.new_list("bt"), builder.use("out")),
                        ),
                    ),
                    ("trim", trim_case()),
                    ("exists", exists_case()),
                    ("collate", collate_case()),
                    ("like", like_case()),
                    ("between", between_case(L, ctx, path, scope, simple)),
                    ("case", case_case()),
                    ("paren", paren_case()),
                ],
            ),
        ]

    L.func("expr_build", ("tup", "qctx", ("list", "str"), "scope", "expr"), "built", expr_build)

    L.func(
        "strs_sorted",
        ("list", "str"),
        ("list", "str"),
        lambda: [
            builder.let("out", L.new_list("str")),
            L.each(
                builder.use("arg"),
                "x",
                L.push(builder.use("out"), builder.use("x")),
                L.cell("j", L.sub(L.len_(builder.use("out")), L.int_(1))),
                builder.module_builder.labeled(
                    "ins",
                    builder.module_builder.loop(
                        builder.sequence(
                            L.if_(L.not_(L.lt(L.int_(0), L.cv("j"))), builder.module_builder.return_label("ins")),
                            builder.let("prev", L.get(builder.use("out"), L.sub(L.cv("j"), L.int_(1)))),
                            L.if_(
                                L.not_(L.call("str_lt", builder.tuple(builder.use("x"), builder.use("prev")))),
                                builder.module_builder.return_label("ins"),
                            ),
                            L.lset(builder.use("out"), L.cv("j"), builder.use("prev")),
                            L.lset(builder.use("out"), L.sub(L.cv("j"), L.int_(1)), builder.use("x")),
                            L.cset("j", L.sub(L.cv("j"), L.int_(1))),
                        )
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )

    # `list_param_templates(types)`
    L.func(
        "list_param_templates",
        ("list", "type"),
        ("list", "str"),
        lambda: [
            builder.let("out", L.new_list("str")),
            L.each(
                builder.use("arg"),
                "t",
                L.push(
                    builder.use("out"),
                    L.cond(
                        L.is_tag(prim(L, builder.use("t")), ["decimal"]), L.s("cast(? as decimal(65, 30))"), L.s("?")
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )
    # `list_param_values((ctx, path, name, types))`: registers the list parameter; false where the crate gives None
    L.func(
        "list_param_values",
        ("tup", "qctx", ("list", "str"), "str", ("list", "type")),
        "bool",
        lambda: [
            L.if_(
                L.eq(L.len_(L.a(3)), L.int_(0)),
                cerr(L, L.a(0), L.a(1), "List parameters need at least one element type"),
                L.ret(L.false()),
            ),
            L.if_(
                builder.call_method(L.g(L.a(0), "arg_index"), "has", L.a(2)),
                cerr(L, L.a(0), L.a(1), "Parameter ", L.a(2), " is used both as a list and as a single value"),
            ),
            L.if_(
                builder.call_method(L.g(L.a(0), "list_index"), "has", L.a(2)),
                builder.let(
                    "prev",
                    builder.field(
                        L.get(
                            L.g(L.a(0), "args"),
                            mb.as_(builder.call_method(L.g(L.a(0), "list_index"), "get", L.a(2)), mb.types_int()),
                        ),
                        "types",
                    ),
                ),
                L.if_(
                    L.not_(L.call("types_eq", builder.tuple(L.a(3), builder.use("prev")))),
                    cerr(
                        L,
                        L.a(0),
                        L.a(1),
                        "Parameter ",
                        L.a(2),
                        " specified with multiple types: ",
                        L.call("types_debug", L.a(3)),
                        ", ",
                        L.call("types_debug", builder.use("prev")),
                    ),
                ),
                L.ret(L.true()),
            ),
            builder.call_method(
                L.g(L.a(0), "list_index"),
                "put",
                builder.tuple(L.a(2), mb.as_(L.len_(L.g(L.a(0), "args")), L.TL("int_box"))),
            ),
            L.push(
                L.g(L.a(0), "args"),
                L.mk("arg_decl", entry("name", L.a(2)), entry("list", L.true()), entry("types", L.a(3))),
            ),
            L.ret(L.true()),
        ],
    )


# ---- binary operators (`Expr::BinOp`)


def declare_bin_op(L):
    builder, mb = L.builder, L.module_builder
    ctx, path, scope = L.a(0), L.a(1), L.a(2)
    x = L.a(3)
    op = builder.field(x, "op")

    def build(pth, ex):
        return L.call("expr_build", builder.tuple(ctx, pth, scope, ex))

    def bool_built(opt, out):
        return built(L, one_bt(L, simple(L, "bool", opt)), text(L, out))

    def len_mismatch(lt_, rt_):
        return cerr(
            L,
            ctx,
            path,
            "Operator ",
            L.call("binop_debug", op),
            " arms record type lengths don't match: left has ",
            L.to_s(L.len_(lt_)),
            " fields and right has ",
            L.to_s(L.len_(rt_)),
        )

    def in_branch():
        lt_, rt_ = builder.field(builder.use("lb"), "type"), builder.field(builder.use("rb"), "type")
        return builder.sequence(
            builder.let("token", L.cond(L.is_tag(op, ["in"]), L.s("in"), L.s("not in"))),
            L.m(ctx, "set_parent", L.var("parent", "comparison")),
            builder.let("lb", build(pp(L, path, "Operand 0"), builder.field(x, "left"))),
            L.m(ctx, "set_parent", L.var("parent", "in_list")),
            builder.let("rb", build(pp(L, path, "Operand 1"), builder.field(x, "right"))),
            L.ifel(
                L.and_(
                    L.is_tag(L.g(builder.field(x, "right"), "view"), ["param_list"]),
                    L.not_(L.eq(L.len_(rt_), L.len_(lt_))),
                ),
                [
                    cerr(
                        L,
                        ctx,
                        path,
                        "The list parameter has ",
                        L.to_s(L.len_(rt_)),
                        " values per element but the left side has ",
                        L.to_s(L.len_(lt_)),
                    )
                ],
                [
                    L.if_(
                        L.and_(L.lt(L.int_(0), L.len_(lt_)), L.lt(L.int_(0), L.len_(rt_))),
                        L.ifel(
                            L.eq(L.len_(rt_), L.len_(lt_)),
                            [L.drop(L.call("check_general_same", builder.tuple(ctx, path, lt_, rt_)))],
                            [
                                L.ifel(
                                    L.eq(mb.operator_mod(L.len_(rt_), L.len_(lt_)), L.int_(0)),
                                    [
                                        L.range_(
                                            mb.operator_div(L.len_(rt_), L.len_(lt_)),
                                            "si",
                                            builder.let("subr", L.new_list("bt")),
                                            L.range_(
                                                L.len_(lt_),
                                                "sj",
                                                L.push(
                                                    builder.use("subr"),
                                                    L.get(
                                                        rt_,
                                                        L.add(
                                                            mb.operator_mul(builder.use("si"), L.len_(lt_)),
                                                            builder.use("sj"),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            L.drop(
                                                L.call(
                                                    "check_general_same",
                                                    builder.tuple(
                                                        ctx,
                                                        pp(L, path, "Right set element ", L.to_s(builder.use("si"))),
                                                        lt_,
                                                        builder.use("subr"),
                                                    ),
                                                )
                                            ),
                                        )
                                    ],
                                    [len_mismatch(lt_, rt_)],
                                )
                            ],
                        ),
                    )
                ],
            ),
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), builder.field(builder.use("lb"), "sql")),
            ts(L, builder.use("out"), builder.use("token")),
            ts(L, builder.use("out"), builder.field(builder.use("rb"), "sql")),
            L.ret(bool_built(any_opt(L, lt_, rt_), builder.use("out"))),
        )

    def wrapped(ex, b):
        return L.cond(
            L.is_tag(L.g(ex, "view"), ["bin_op", "bin_op_chain"]),
            L.cat("( ", builder.field(b, "sql"), " )"),
            builder.field(b, "sql"),
        )

    def bool_to_int(list_):
        return L.cond(
            L.is_tag(op, ARITH),
            map_bt(
                L,
                list_,
                lambda b: L.cond(
                    L.is_tag(prim(L, builder.field(b, "type")), ["bool"]),
                    bt_retype(L, b, with_prim(L, builder.field(b, "type"), "any_int")),
                    b,
                ),
            ),
            list_,
        )

    def set_t(value):
        return L.cset("t", value)

    def interval_rule():
        tt = builder.use("tt")
        return builder.match_of(
            L.call("assert_scalar", builder.tuple(L.m(ctx, "errs"), path, builder.field(builder.use("side"), "types"))),
            "st",
            None,
            ("none", set_t(L.none("type"))),
            (
                "some",
                builder.sequence(
                    builder.let("tt", with_opt(L, builder.use("st"), L.true())),
                    builder.match_of(
                        L.call("temporal", prim(L, tt)),
                        "tk",
                        None,
                        (
                            "some",
                            set_t(
                                L.some(
                                    "type",
                                    L.cond(
                                        L.and_(
                                            L.is_tag(builder.use("tk"), ["date"]),
                                            L.not_(L.call("date_unit", builder.field(builder.use("side"), "unit"))),
                                        ),
                                        with_prim(L, tt, "any_datetime"),
                                        tt,
                                    ),
                                )
                            ),
                        ),
                        (
                            "none",
                            builder.sequence(
                                L.if_(
                                    L.not_(L.is_tag(prim(L, tt), ["string", "any_null"])),
                                    cerr(
                                        L,
                                        ctx,
                                        path,
                                        "Interval arithmetic needs a date, datetime, time, or string, but got ",
                                        pdebug(L, tt),
                                    ),
                                ),
                                set_t(L.some("type", tt)),
                            ),
                        ),
                    ),
                ),
            ),
        )

    def numeric_rule():
        """The closure over two numeric scalars: the operator's result type, or none for check_same."""
        lt1 = builder.use("l1")
        rt1 = builder.use("r1")
        cls = builder.use("cls")
        int_type = L.cond(
            L.or_(L.is_tag(builder.use("lc"), ["unsigned"]), L.is_tag(builder.use("rc"), ["unsigned"])),
            L.var("type_prim", "u64"),
            L.var("type_prim", "i64"),
        )

        def by_class(signed, unsigned, decimal, float_):
            return L.match(
                cls, "_", [("signed", signed), ("unsigned", unsigned), ("decimal", decimal), ("float", float_)]
            )

        def res(prim_value, opt):
            return builder.sequence(
                set_t(L.some("type", simple_of(L, prim_value, opt))), builder.module_builder.return_label("tc")
            )

        not_nonzero = L.or_(builder.use("aopt1"), L.not_(L.call("nonzero_literal", builder.field(x, "right"))))
        dec, f64 = L.var("type_prim", "decimal"), L.var("type_prim", "f64")
        return builder.sequence(
            builder.let("l1", builder.field(L.get(builder.use("lt_"), L.int_(0)), "type")),
            builder.let("r1", builder.field(L.get(builder.use("rt_"), L.int_(0)), "type")),
            builder.match_of(
                L.call("numeric_class", prim(L, lt1)),
                "lc",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    builder.match_of(
                        L.call("numeric_class", prim(L, rt1)),
                        "rc",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                builder.match_of(
                                    builder.field(lt1, "type", "custom"),
                                    "lcu",
                                    builder.sequence(),
                                    (
                                        "some",
                                        builder.match_of(
                                            builder.field(rt1, "type", "custom"),
                                            "rcu",
                                            builder.sequence(),
                                            (
                                                "some",
                                                L.if_(
                                                    L.not_(L.eq(builder.use("lcu"), builder.use("rcu"))),
                                                    cerr(
                                                        L,
                                                        ctx,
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
                                    L.cond(
                                        L.lt(
                                            L.call("numeric_rank", builder.use("lc")),
                                            L.call("numeric_rank", builder.use("rc")),
                                        ),
                                        builder.use("rc"),
                                        builder.use("lc"),
                                    ),
                                ),
                                builder.let("int_type", int_type),
                                builder.let("aopt1", L.or_(builder.field(lt1, "opt"), builder.field(rt1, "opt"))),
                                builder.match_of(
                                    op,
                                    "_",
                                    builder.sequence(),
                                    *[
                                        (
                                            t,
                                            res(
                                                by_class(builder.use("int_type"), builder.use("int_type"), dec, f64),
                                                builder.use("aopt1"),
                                            ),
                                        )
                                        for t in ["plus", "minus", "multiply"]
                                    ],
                                    ("divide", res(by_class(dec, dec, dec, f64), not_nonzero)),
                                    (
                                        "mod",
                                        res(
                                            by_class(builder.use("int_type"), builder.use("int_type"), dec, f64),
                                            not_nonzero,
                                        ),
                                    ),
                                    (
                                        "int_divide",
                                        res(
                                            by_class(
                                                builder.use("int_type"),
                                                L.var("type_prim", "u64"),
                                                builder.use("int_type"),
                                                builder.use("int_type"),
                                            ),
                                            not_nonzero,
                                        ),
                                    ),
                                    *[
                                        (t, res(L.var("type_prim", "u64"), builder.use("aopt1")))
                                        for t in [
                                            "bitwise_and",
                                            "bitwise_or",
                                            "bitwise_xor",
                                            "bitwise_shift_left",
                                            "bitwise_shift_right",
                                        ]
                                    ],
                                    *[
                                        (t, res(L.var("type_prim", "bool"), builder.use("aopt1")))
                                        for t in TUPLE_CMP + ["is", "is_not"]
                                    ],
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )

    def non_numeric(list_):
        lbl = L.label("nn")
        return builder.module_builder.labeled(
            lbl,
            builder.sequence(
                L.each(
                    list_,
                    "nx",
                    L.if_(
                        L.and_(
                            L.not_(
                                L.is_some(L.call("numeric_class", prim(L, builder.field(builder.use("nx"), "type"))))
                            ),
                            L.not_(L.is_tag(prim(L, builder.field(builder.use("nx"), "type")), ["any_null"])),
                        ),
                        builder.module_builder.return_to(lbl, L.true()),
                    ),
                ),
                builder.module_builder.return_to(lbl, L.false()),
            ),
        )

    def other_branch():
        lt_, rt_ = builder.use("lt_"), builder.use("rt_")
        left, right = builder.field(x, "left"), builder.field(x, "right")
        return builder.sequence(
            builder.let("token", L.match(op, "_", [(t, L.s(tk)) for t, tk in BINOP_TOKENS.items()], L.s(""))),
            builder.let("tuple_cmp", L.is_tag(op, TUPLE_CMP)),
            builder.let(
                "operand_parent",
                L.cond(
                    builder.use("tuple_cmp"),
                    L.var("parent", "comparison"),
                    L.cond(L.is_tag(op, ["plus", "minus"]), L.var("parent", "interval"), L.var("parent", "other")),
                ),
            ),
            L.if_(L.not_(L.is_tag(op, ["minus"])), L.m(ctx, "set_parent", builder.use("operand_parent"))),
            builder.let("lb", build(pp(L, path, "Bin op left"), left)),
            L.m(ctx, "set_parent", builder.use("operand_parent")),
            builder.let("rb", build(pp(L, path, "Bin op right"), right)),
            builder.let("lsql", wrapped(left, builder.use("lb"))),
            builder.let("rsql", wrapped(right, builder.use("rb"))),
            builder.let("lt_", bool_to_int(builder.field(builder.use("lb"), "type"))),
            builder.let("rt_", bool_to_int(builder.field(builder.use("rb"), "type"))),
            builder.let(
                "interval_side",
                L.match(
                    L.g(left, "view"),
                    "liv",
                    [
                        (
                            "interval",
                            L.some(
                                "interval_side",
                                L.mk(
                                    "interval_side",
                                    entry("types", rt_),
                                    entry("unit", builder.field(builder.use("liv"), "unit")),
                                ),
                            ),
                        )
                    ],
                    L.match(
                        L.g(right, "view"),
                        "riv",
                        [
                            (
                                "interval",
                                L.some(
                                    "interval_side",
                                    L.mk(
                                        "interval_side",
                                        entry("types", lt_),
                                        entry("unit", builder.field(builder.use("riv"), "unit")),
                                    ),
                                ),
                            )
                        ],
                        L.none("interval_side"),
                    ),
                ),
            ),
            L.cell("t", L.none("type")),
            builder.module_builder.labeled(
                "tc",
                builder.sequence(
                    L.if_(
                        L.is_tag(op, ["plus", "minus"]),
                        builder.match_of(
                            builder.use("interval_side"),
                            "side",
                            builder.sequence(),
                            ("some", builder.sequence(interval_rule(), builder.module_builder.return_label("tc"))),
                        ),
                    ),
                    L.if_(
                        L.is_tag(op, ["and", "or", "xor"]),
                        L.call("check_bool", builder.tuple(ctx, pp(L, path, "Bin op left"), lt_)),
                        L.call("check_bool", builder.tuple(ctx, pp(L, path, "Bin op right"), rt_)),
                        set_t(L.some("type", simple(L, "bool", any_opt(L, lt_, rt_)))),
                        builder.module_builder.return_label("tc"),
                    ),
                    L.if_(
                        L.and_(
                            builder.use("tuple_cmp"),
                            L.or_(L.lt(L.int_(1), L.len_(lt_)), L.lt(L.int_(1), L.len_(rt_))),
                        ),
                        L.if_(
                            L.and_(L.lt(L.int_(0), L.len_(lt_)), L.lt(L.int_(0), L.len_(rt_))),
                            L.ifel(
                                L.eq(L.len_(lt_), L.len_(rt_)),
                                [L.drop(L.call("check_general_same", builder.tuple(ctx, path, lt_, rt_)))],
                                [len_mismatch(lt_, rt_)],
                            ),
                        ),
                        builder.module_builder.return_label("tc"),
                    ),
                    L.if_(
                        L.and_(L.is_tag(op, ARITH_BITWISE), L.or_(non_numeric(lt_), non_numeric(rt_))),
                        cerr(
                            L,
                            ctx,
                            path,
                            "Operator ",
                            L.call("binop_debug", op),
                            " needs numbers, but got ",
                            L.call("bt_prims_debug", lt_),
                            " and ",
                            L.call("bt_prims_debug", rt_),
                            "; MariaDB would convert these to numbers (for dates use functions like `datediff`, "
                            "`timediff` or `date_add`)",
                        ),
                        builder.module_builder.return_label("tc"),
                    ),
                    L.if_(
                        L.and_(L.eq(L.len_(lt_), L.int_(1)), L.eq(L.len_(rt_), L.int_(1))),
                        numeric_rule(),
                    ),
                    set_t(L.call("check_same", builder.tuple(L.m(ctx, "errs"), path, lt_, rt_))),
                ),
            ),
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), builder.use("lsql")),
            ts(L, builder.use("out"), builder.use("token")),
            ts(L, builder.use("out"), builder.use("rsql")),
            builder.let("aopt", any_opt(L, lt_, rt_)),
            L.if_(
                L.and_(
                    L.is_tag(op, ["is", "is_not"]),
                    L.not_(L.is_tag(L.g(right, "view"), ["lit_bool", "lit_null"])),
                ),
                cerr(L, ctx, path, "MariaDB only allows `true`, `false`, `unknown` or `null` after `is`"),
            ),
            L.if_(
                L.is_tag(op, ["is", "is_not", "null_safe_equals"]),
                *[
                    L.if_(
                        L.and_(
                            L.is_tag(L.g(null_side, "view"), ["lit_null"]),
                            L.lt(L.int_(0), L.len_(other)),
                            L.not_(any_opt(L, other)),
                        ),
                        cerr(
                            L,
                            ctx,
                            path,
                            "Comparing a non-optional value with null using ",
                            L.call("binop_debug", op),
                            ", this is always the same result",
                        ),
                    )
                    for null_side, other in [(right, lt_), (left, rt_)]
                ],
            ),
            builder.let(
                "res_t",
                L.match(
                    op,
                    "_",
                    [
                        *[(t, simple(L, "bool")) for t in ["is", "is_not", "null_safe_equals"]],
                        *[
                            (t, simple(L, "bool", builder.use("aopt")))
                            for t in [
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
                    L.match(L.cv("t"), "tt", [("some", builder.use("tt")), ("none", simple(L, "i32"))]),
                ),
            ),
            L.ret(built(L, one_bt(L, builder.use("res_t")), text(L, builder.use("out")))),
        )

    L.record("interval_side", [("types", ("list", "bt")), ("unit", "str")])
    L.func(
        "bin_op_build",
        ("tup", "qctx", ("list", "str"), "scope", "e_bin_op"),
        "built",
        lambda: [L.if_(L.is_tag(op, ["in", "not_in"]), in_branch()), other_branch()],
    )


# ---- windows


def declare_window(L):
    builder = L.builder
    ctx, path, scope = L.a(0), L.a(1), L.a(2)

    def build(pth, ex):
        return L.call("expr_build", builder.tuple(ctx, pth, scope, ex))

    def window_spec_build():
        sp = L.a(3)
        return [
            builder.let("out", tok(L)),
            builder.match_of(
                builder.field(sp, "base"),
                "base",
                builder.sequence(),
                ("some", tid(L, builder.use("out"), builder.use("base"))),
            ),
            L.cell("first", L.not_(L.is_some(builder.field(sp, "base")))),
            *window_spec_body(L, ctx, path, scope, sp, L.order_list_into),
            L.ret(text(L, builder.use("out"))),
        ]

    L.func("window_spec_build", ("tup", "qctx", ("list", "str"), "scope", "window_spec"), "str", window_spec_build)

    def frame_bound_build():
        def bounded(word):
            return L.val(
                builder.let("fo", tok(L)),
                ts(L, builder.use("fo"), builder.field(build(path, builder.use("fb")), "sql")),
                ts(L, builder.use("fo"), word),
                text(L, builder.use("fo")),
            )

        return [
            L.ret(
                L.match(
                    L.a(3),
                    "fb",
                    [
                        ("unbounded_preceding", L.s("unbounded preceding")),
                        ("preceding", bounded("preceding")),
                        ("current_row", L.s("current row")),
                        ("following", bounded("following")),
                        ("unbounded_following", L.s("unbounded following")),
                    ],
                )
            )
        ]

    L.func("frame_bound_build", ("tup", "qctx", ("list", "str"), "scope", "frame_bound"), "str", frame_bound_build)

    def window_frame_build():
        fr = L.a(3)
        return [
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), L.match(builder.field(fr, "type"), "_", [(t, L.s(t)) for t in FRAME_TYPES])),
            builder.match_of(
                builder.field(fr, "end"),
                "fe",
                None,
                (
                    "some",
                    builder.sequence(
                        ts(L, builder.use("out"), "between"),
                        ts(
                            L,
                            builder.use("out"),
                            L.call(
                                "frame_bound_build",
                                builder.tuple(ctx, pp(L, path, "Start"), scope, builder.field(fr, "start")),
                            ),
                        ),
                        ts(L, builder.use("out"), "and"),
                        ts(
                            L,
                            builder.use("out"),
                            L.call(
                                "frame_bound_build", builder.tuple(ctx, pp(L, path, "End"), scope, builder.use("fe"))
                            ),
                        ),
                    ),
                ),
                (
                    "none",
                    ts(
                        L,
                        builder.use("out"),
                        L.call(
                            "frame_bound_build",
                            builder.tuple(ctx, pp(L, path, "Start"), scope, builder.field(fr, "start")),
                        ),
                    ),
                ),
            ),
            L.ret(text(L, builder.use("out"))),
        ]

    L.func("window_frame_build", ("tup", "qctx", ("list", "str"), "scope", "window_frame"), "str", window_frame_build)


# ---- constructors


def declare_constructors(L):
    builder = L.builder

    def ret(tag, payload=None):
        return lambda: [L.ret(mkexpr(L, tag, payload))]

    for tag, spec in LITS:
        L.func(tag, spec, "expr", ret(tag, builder.use("arg")))
    L.func("lit_null", "type_simple", "expr", ret("lit_null", builder.use("arg")))
    L.func("lit_array", ("list", "expr"), "expr", ret("lit_array", builder.use("arg")))
    L.func("e_paren", "expr", "expr", ret("paren", builder.use("arg")))
    L.func("e_star", "()", "expr", ret("star"))
    L.func(
        "e_param",
        ("tup", "str", "type"),
        "expr",
        ret("param", L.mk("param", entry("name", L.a(0)), entry("type", L.a(1)))),
    )
    L.func(
        "e_param_list",
        ("tup", "str", ("list", "type")),
        "expr",
        ret("param_list", L.mk("param_list", entry("name", L.a(0)), entry("types", L.a(1)))),
    )
    L.func(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            L.ret(
                L.mk(
                    "field_ref",
                    entry("field_id", L.g(builder.use("arg"), "id")),
                    entry("table_id", L.g(L.g(builder.use("arg"), "table"), "id")),
                )
            )
        ],
    )
    L.func("e_field", "field", "expr", ret("field", L.call("field_to_ref", builder.use("arg"))))
    # `(table_id, field_id)`
    L.func(
        "e_field_ref",
        ("tup", "str", "str"),
        "expr",
        ret("field", L.mk("field_ref", entry("field_id", L.a(1)), entry("table_id", L.a(0)))),
    )
    L.func(
        "e_bin_op",
        ("tup", "expr", "binop", "expr"),
        "expr",
        ret("bin_op", L.mk("e_bin_op", entry("left", L.a(0)), entry("op", L.a(1)), entry("right", L.a(2)))),
    )
    L.func(
        "e_bin_op_chain",
        ("tup", "binop", ("list", "expr")),
        "expr",
        ret("bin_op_chain", L.mk("e_bin_op_chain", entry("op", L.a(0)), entry("exprs", L.a(1)))),
    )
    L.func(
        "e_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        ret("prefix_op", L.mk("e_prefix_op", entry("op", L.a(0)), entry("right", L.a(1)))),
    )
    L.func(
        "e_between",
        ("tup", "expr", "bool", "expr", "expr"),
        "expr",
        ret(
            "between",
            L.mk(
                "e_between", entry("e", L.a(0)), entry("negated", L.a(1)), entry("low", L.a(2)), entry("high", L.a(3))
            ),
        ),
    )
    # `(func, args, compute_type, distinct)`
    L.func(
        "e_call",
        ("tup", "str", ("list", "expr"), "compute_type", "bool"),
        "expr",
        ret(
            "call",
            L.mk(
                "e_call",
                entry("func", L.a(0)),
                entry("args", L.a(1)),
                entry("compute_type", L.a(2)),
                entry("distinct", L.a(3)),
            ),
        ),
    )
    L.func(
        "e_case",
        ("tup", ("opt", "expr"), ("list", ("tup", "expr", "expr")), ("opt", "expr")),
        "expr",
        lambda: [
            builder.let("conds", L.new_list("case_branch")),
            L.each(
                L.a(1),
                "c",
                L.push(
                    builder.use("conds"),
                    L.mk(
                        "case_branch", entry("cond", L.at(builder.use("c"), 0)), entry("res", L.at(builder.use("c"), 1))
                    ),
                ),
            ),
            L.ret(
                mkexpr(
                    L,
                    "case",
                    L.mk(
                        "e_case",
                        entry("operand", L.a(0)),
                        entry("conditions", builder.use("conds")),
                        entry("else_", L.a(2)),
                    ),
                )
            ),
        ],
    )
    L.func(
        "e_cast",
        ("tup", "expr", "type", ("list", "uint")),
        "expr",
        ret("cast", L.mk("e_cast", entry("e", L.a(0)), entry("type", L.a(1)), entry("type_args", L.a(2)))),
    )
    L.func(
        "e_collate",
        ("tup", "expr", "str"),
        "expr",
        ret("collate", L.mk("e_collate", entry("e", L.a(0)), entry("collation", L.a(1)))),
    )
    L.func("e_exists", "select", "expr", ret("exists", builder.use("arg")))
    L.func("e_select", "select", "expr", ret("select", builder.use("arg")))
    # `(unit, expr)`
    L.func(
        "e_extract",
        ("tup", "str", "expr"),
        "expr",
        ret("extract", L.mk("e_extract", entry("unit", L.a(0)), entry("e", L.a(1)))),
    )
    # `(value, unit)`
    L.func(
        "e_interval",
        ("tup", "expr", "str"),
        "expr",
        ret("interval", L.mk("e_interval", entry("value", L.a(0)), entry("unit", L.a(1)))),
    )
    # `(distinct, args, order_by, separator, limit)`
    L.func(
        "e_group_concat",
        ("tup", "bool", ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "str"), ("opt", "expr")),
        "expr",
        lambda: [
            L.ret(
                mkexpr(
                    L,
                    "group_concat",
                    L.mk(
                        "e_group_concat",
                        entry("distinct", L.a(0)),
                        entry("args", L.a(1)),
                        entry("order_by", L.call("order_bys", L.a(2))),
                        entry("separator", L.a(3)),
                        entry("limit", L.a(4)),
                    ),
                )
            )
        ],
    )
    L.func(
        "e_like",
        ("tup", "expr", "bool", "expr", ("opt", "expr")),
        "expr",
        ret(
            "like",
            L.mk(
                "e_like",
                entry("expr", L.a(0)),
                entry("negated", L.a(1)),
                entry("pattern", L.a(2)),
                entry("escape", L.a(3)),
            ),
        ),
    )
    # `(where_, what, expr)`
    L.func(
        "e_trim",
        ("tup", ("opt", "trim_where"), ("opt", "expr"), "expr"),
        "expr",
        ret("trim", L.mk("e_trim", entry("where", L.a(0)), entry("what", L.a(1)), entry("e", L.a(2)))),
    )
    L.func(
        "e_window",
        ("tup", "expr", "window_over"),
        "expr",
        ret("window", L.mk("e_window", entry("expr", L.a(0)), entry("over", L.a(1)))),
    )
    L.func(
        "window_over_named", "str", "window_over", lambda: [L.ret(L.var("window_over", "named", builder.use("arg")))]
    )
    # `(base, partition_by, order_by, frame)`
    L.func(
        "window_over_spec",
        ("tup", ("opt", "str"), ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "window_over",
        lambda: [
            L.ret(
                L.var(
                    "window_over",
                    "spec",
                    L.mk(
                        "window_spec",
                        entry("base", L.a(0)),
                        entry("partition_by", L.a(1)),
                        entry("order_by", L.call("order_bys", L.a(2))),
                        entry("frame", L.a(3)),
                    ),
                )
            )
        ],
    )
    # `(base, partition_by, order_by, frame)`, a named window's spec
    L.func(
        "window_spec_new",
        ("tup", ("opt", "str"), ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "window_spec",
        lambda: [
            L.ret(
                L.mk(
                    "window_spec",
                    entry("base", L.a(0)),
                    entry("partition_by", L.a(1)),
                    entry("order_by", L.call("order_bys", L.a(2))),
                    entry("frame", L.a(3)),
                )
            )
        ],
    )
    # `(type, start, end)`
    L.func(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound")),
        "window_frame",
        lambda: [L.ret(L.mk("window_frame", entry("end", L.a(2)), entry("start", L.a(1)), entry("type", L.a(0))))],
    )
    L.func(
        "order_bys",
        ("list", ("tup", "expr", "order")),
        ("list", "order_by"),
        lambda: [
            builder.let("out", L.new_list("order_by")),
            L.each(
                builder.use("arg"),
                "o",
                L.push(
                    builder.use("out"),
                    L.mk(
                        "order_by", entry("expr", L.at(builder.use("o"), 0)), entry("order", L.at(builder.use("o"), 1))
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )


# ---- helpers.rs


def declare_helpers(L):
    builder = L.builder

    def call_of(name, args, compute):
        return mkexpr(
            L,
            "call",
            L.mk(
                "e_call",
                entry("func", name),
                entry("args", args),
                entry("compute_type", L.up(compute, "compute_type")),
                entry("distinct", L.false()),
            ),
        )

    L.func(
        "expr_and",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(L.call("e_bin_op_chain", builder.tuple(L.var("binop", "and"), builder.use("arg"))))],
    )
    L.func(
        "expr_or",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(L.call("e_bin_op_chain", builder.tuple(L.var("binop", "or"), builder.use("arg"))))],
    )
    # `(param_name, field)`
    L.func(
        "field_param",
        ("tup", "str", "field"),
        "expr",
        lambda: [L.ret(L.call("e_param", builder.tuple(L.a(0), builder.field(L.g(L.a(1), "type"), "type"))))],
    )
    for name, op in [
        ("eq", "equals"),
        ("gt", "greater_than"),
        ("gte", "greater_than_equal_to"),
        ("lt", "less_than"),
        ("lte", "less_than_equal_to"),
    ]:
        L.func(
            name + "_field",
            ("tup", "str", "field"),
            "expr",
            lambda op=op: [
                L.ret(
                    L.call(
                        "e_bin_op",
                        builder.tuple(
                            L.call("e_field", L.a(1)),
                            L.var("binop", op),
                            L.call("field_param", builder.tuple(L.a(0), L.a(1))),
                        ),
                    )
                )
            ],
        )
    L.func(
        "in_field",
        ("tup", "str", "field"),
        "expr",
        lambda: [
            L.ret(
                L.call(
                    "e_bin_op",
                    builder.tuple(
                        L.call("e_field", L.a(1)),
                        L.var("binop", "in"),
                        L.call(
                            "e_param_list",
                            builder.tuple(
                                L.a(0),
                                L.new_list("type", with_opt(L, builder.field(L.g(L.a(1), "type"), "type"), L.false())),
                            ),
                        ),
                    ),
                )
            )
        ],
    )
    L.func(
        "set_field",
        ("tup", "str", "field"),
        ("tup", "field", "expr"),
        lambda: [L.ret(builder.tuple(L.a(1), L.call("field_param", builder.tuple(L.a(0), L.a(1)))))],
    )

    # compute types
    L.enum("fn_opt", FN_OPTS)
    for tag in FN_OPTS:
        L.func("fn_opt_" + tag, "()", "fn_opt", lambda tag=tag: [L.ret(L.var("fn_opt", tag))])
    cctx, cpath, cargs = L.a(0), L.a(1), L.a(2)

    def cerr_(*msg):
        return cerr(L, cctx, cpath, *msg)

    def scalar(i, pth):
        return L.call("assert_scalar", builder.tuple(L.m(cctx, "errs"), pth, L.get(cargs, i)))

    def none_bt():
        return L.ret(L.new_list("bt"))

    def first_type():
        """`args.first().and_then(|a| a.0.first())`'s type as `t`, or return the empty type."""
        return [
            L.if_(L.eq(L.len_(cargs), L.int_(0)), none_bt()),
            L.if_(L.eq(L.len_(L.get(cargs, L.int_(0))), L.int_(0)), none_bt()),
            builder.let("t", builder.field(L.get(L.get(cargs, L.int_(0)), L.int_(0)), "type")),
        ]

    def first_scalar(then, on_none=None):
        """`args.first().and_then(|a| a.assert_scalar(errs, path))` as `t`."""
        missing = [*(on_none or []), none_bt()]
        return [
            L.if_(L.eq(L.len_(cargs), L.int_(0)), *missing),
            builder.match_of(
                scalar(L.int_(0), cpath),
                "t",
                None,
                ("none", builder.sequence(*missing)),
                ("some", builder.sequence(*then())),
            ),
        ]

    def each_scalar(*stmts):
        """For each argument that is a scalar: `i`, its path `apath`, its type `at`."""
        return L.range_(
            L.len_(cargs),
            "i",
            builder.let("apath", pp(L, cpath, "Arg ", L.to_s(builder.use("i")))),
            builder.match_of(
                scalar(builder.use("i"), builder.use("apath")),
                "at",
                None,
                ("none", builder.sequence()),
                ("some", builder.sequence(*stmts)),
            ),
        )

    def non_numeric(t):
        return L.and_(
            L.not_(L.is_some(L.call("numeric_class", prim(L, t)))), L.not_(L.is_tag(prim(L, t), ["any_null"]))
        )

    def f32_to_f64(t):
        return L.cond(L.is_tag(prim(L, t), ["f32"]), with_prim(L, t, "f64"), t)

    def fn_opt_value(opt, any_, first, parsed):
        return L.match(
            opt,
            "_",
            [
                ("never", L.false()),
                ("any_arg", any_),
                ("first_arg", first),
                ("always", L.true()),
                ("any_arg_or_parsed", parsed),
            ],
        )

    def ct(name, fields, body):
        L.obj("ct_" + name, fields, getters=False)
        L.impl_iface("ct_" + name, "compute_type", [("compute", body)])

    def merge_general(dest):
        return L.cset(
            dest,
            L.some(
                "type",
                L.match(
                    L.cv(dest),
                    "pt",
                    [
                        (
                            "some",
                            L.call(
                                "check_general_same_type",
                                builder.tuple(cctx, builder.use("apath"), builder.use("pt"), builder.use("at")),
                            ),
                        ),
                        ("none", builder.use("at")),
                    ],
                ),
            ),
        )

    # avg, sum
    ct(
        "numeric_agg",
        [("name", "str")],
        lambda: [
            *first_type(),
            L.if_(
                non_numeric(builder.use("t")),
                cerr_(L.inner("name"), " needs a number, but got ", pdebug(L, builder.use("t"))),
            ),
            L.ret(
                one_bt(
                    L,
                    simple_of(
                        L,
                        L.cond(
                            L.is_tag(prim(L, builder.use("t")), ["any_float", "f32", "f64"]),
                            L.var("type_prim", "f64"),
                            L.var("type_prim", "decimal"),
                        ),
                        L.true(),
                    ),
                )
            ),
        ],
    )
    ct("const", [("type", "type")], lambda: [L.ret(one_bt(L, L.inner("type")))])
    # max, min
    ct("first_opt", [("x", "()")], lambda: [*first_type(), L.ret(one_bt(L, with_opt(L, builder.use("t"), L.true())))])
    ct(
        "coalesce",
        [("x", "()")],
        lambda: [
            L.cell("out_t", L.none("type")),
            L.cell("all_opt", L.true()),
            each_scalar(
                L.cset("all_opt", L.and_(L.cv("all_opt"), builder.field(builder.use("at"), "opt"))),
                merge_general("out_t"),
            ),
            builder.match_of(
                L.cv("out_t"),
                "ot",
                None,
                ("none", builder.sequence(cerr_("coalesce requires at least one argument"), none_bt())),
                ("some", L.ret(one_bt(L, with_opt(L, builder.use("ot"), L.cv("all_opt"))))),
            ),
        ],
    )
    ct(
        "nullif",
        [("x", "()")],
        lambda: [
            L.if_(L.not_(L.eq(L.len_(cargs), L.int_(2))), cerr_("nullif requires exactly 2 arguments"), none_bt()),
            builder.match_of(
                scalar(L.int_(0), pp(L, cpath, "Arg 0")),
                "na",
                None,
                ("none", none_bt()),
                (
                    "some",
                    builder.match_of(
                        scalar(L.int_(1), pp(L, cpath, "Arg 1")),
                        "nb",
                        None,
                        ("none", none_bt()),
                        (
                            "some",
                            builder.sequence(
                                L.drop(
                                    L.call(
                                        "check_general_same_type",
                                        builder.tuple(cctx, cpath, builder.use("na"), builder.use("nb")),
                                    )
                                ),
                                L.ret(one_bt(L, with_opt(L, builder.use("na"), L.true()))),
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )
    ct(
        "str_to_str",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [
                L.if_(
                    L.not_(L.is_tag(prim(L, builder.use("t")), ["string", "any_null"])),
                    cerr_("This function requires a string argument, but got ", pdebug(L, builder.use("t"))),
                ),
                L.ret(one_bt(L, simple(L, "string", builder.field(builder.use("t"), "opt")))),
            ]
        ),
    )
    ct(
        "length",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [
                L.if_(
                    L.not_(L.is_tag(prim(L, builder.use("t")), ["string", "bytes", "any_null"])),
                    cerr_("length requires a string or bytes argument, but got ", pdebug(L, builder.use("t"))),
                ),
                L.ret(one_bt(L, simple(L, "i32", builder.field(builder.use("t"), "opt")))),
            ]
        ),
    )
    ct(
        "abs",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [
                L.if_(
                    L.not_(
                        L.is_tag(
                            prim(L, builder.use("t")),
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
                    cerr_("abs requires a numeric argument, but got ", pdebug(L, builder.use("t"))),
                ),
                L.ret(one_bt(L, f32_to_f64(builder.use("t")))),
            ]
        ),
    )
    ct(
        "fixed",
        [("ret", "type_prim"), ("opt", "fn_opt")],
        lambda: [
            L.cell("aopt", L.false()),
            L.cell("first_opt", L.false()),
            L.cell("parsed", L.false()),
            each_scalar(
                L.cset("aopt", L.or_(L.cv("aopt"), builder.field(builder.use("at"), "opt"))),
                L.cset(
                    "parsed", L.or_(L.cv("parsed"), L.not_(L.is_some(L.call("temporal", prim(L, builder.use("at"))))))
                ),
                L.if_(L.eq(builder.use("i"), L.int_(0)), L.cset("first_opt", builder.field(builder.use("at"), "opt"))),
            ),
            L.ret(
                one_bt(
                    L,
                    simple_of(
                        L,
                        L.inner("ret"),
                        fn_opt_value(
                            L.inner("opt"), L.cv("aopt"), L.cv("first_opt"), L.or_(L.cv("aopt"), L.cv("parsed"))
                        ),
                    ),
                )
            ),
        ],
    )
    ct(
        "same_as_first",
        [("x", "()")],
        lambda: [
            L.cell("aopt", L.false()),
            L.cell("first", L.none("type")),
            each_scalar(
                L.cset("aopt", L.or_(L.cv("aopt"), builder.field(builder.use("at"), "opt"))),
                L.if_(L.not_(L.is_some(L.cv("first"))), L.cset("first", L.some("type", builder.use("at")))),
            ),
            builder.match_of(
                L.cv("first"),
                "ft",
                None,
                ("none", builder.sequence(cerr_("This function requires at least one argument"), none_bt())),
                ("some", L.ret(one_bt(L, f32_to_f64(with_opt(L, builder.use("ft"), L.cv("aopt")))))),
            ),
        ],
    )
    ct(
        "greatest_least",
        [("x", "()")],
        lambda: [
            L.cell("out_t", L.none("type")),
            each_scalar(merge_general("out_t")),
            builder.match_of(
                L.cv("out_t"),
                "ot",
                None,
                ("none", builder.sequence(cerr_("This function requires at least one argument"), none_bt())),
                ("some", L.ret(one_bt(L, builder.use("ot")))),
            ),
        ],
    )
    ct(
        "if",
        [("x", "()")],
        lambda: [
            L.if_(L.not_(L.eq(L.len_(cargs), L.int_(3))), cerr_("if requires exactly 3 arguments"), none_bt()),
            L.call("check_bool", builder.tuple(cctx, pp(L, cpath, "Arg 0"), L.get(cargs, L.int_(0)))),
            builder.match_of(
                scalar(L.int_(1), pp(L, cpath, "Arg 1")),
                "ia",
                None,
                ("none", none_bt()),
                (
                    "some",
                    builder.match_of(
                        scalar(L.int_(2), pp(L, cpath, "Arg 2")),
                        "ib",
                        None,
                        ("none", none_bt()),
                        (
                            "some",
                            L.ret(
                                one_bt(
                                    L,
                                    L.call(
                                        "check_general_same_type",
                                        builder.tuple(cctx, cpath, builder.use("ia"), builder.use("ib")),
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )
    ct(
        "values",
        [("inner", "compute_type")],
        lambda: [
            L.if_(
                L.not_(L.g(cctx, "in_duplicate_key_update")),
                cerr_("`values()` can only be used in `on duplicate key update` (elsewhere MariaDB returns null)"),
            ),
            L.ret(
                builder.call(
                    builder.field(L.TL("compute_type"), "compute"), builder.tuple(L.inner("inner"), cctx, cpath, cargs)
                )
            ),
        ],
    )
    ct(
        "window_value",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [L.ret(one_bt(L, with_opt(L, builder.use("t"), L.true())))],
            on_none=[cerr_("This function requires at least one argument")],
        ),
    )
    ct(
        "mod",
        [("x", "()")],
        lambda: [
            L.cell("cls", L.none("numeric_class")),
            L.cell("unsigned", L.false()),
            each_scalar(
                builder.match_of(
                    L.call("numeric_class", prim(L, builder.use("at"))),
                    "c",
                    None,
                    ("none", cerr_("mod requires numeric arguments, but got ", pdebug(L, builder.use("at")))),
                    (
                        "some",
                        builder.sequence(
                            L.cset("unsigned", L.or_(L.cv("unsigned"), L.is_tag(builder.use("c"), ["unsigned"]))),
                            L.cset(
                                "cls",
                                L.match(
                                    L.cv("cls"),
                                    "pc",
                                    [
                                        (
                                            "some",
                                            L.cond(
                                                L.lt(
                                                    L.call("numeric_rank", builder.use("pc")),
                                                    L.call("numeric_rank", builder.use("c")),
                                                ),
                                                L.some("numeric_class", builder.use("c")),
                                                L.some("numeric_class", builder.use("pc")),
                                            ),
                                        ),
                                        ("none", L.some("numeric_class", builder.use("c"))),
                                    ],
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("int_t", L.cond(L.cv("unsigned"), L.var("type_prim", "u64"), L.var("type_prim", "i64"))),
            L.ret(
                one_bt(
                    L,
                    simple_of(
                        L,
                        L.match(
                            L.cv("cls"),
                            "mc",
                            [
                                (
                                    "some",
                                    L.match(
                                        builder.use("mc"),
                                        "_",
                                        [
                                            ("float", L.var("type_prim", "f64")),
                                            ("decimal", L.var("type_prim", "decimal")),
                                        ],
                                        builder.use("int_t"),
                                    ),
                                ),
                                ("none", builder.use("int_t")),
                            ],
                        ),
                        L.true(),
                    ),
                )
            ),
        ],
    )
    ct(
        "date_add",
        [("date_only", "bool")],
        lambda: [
            L.if_(
                L.not_(L.eq(L.len_(cargs), L.int_(2))),
                cerr_("This function takes 2 arguments but got ", L.to_s(L.len_(cargs))),
                none_bt(),
            ),
            builder.match_of(
                scalar(L.int_(0), pp(L, cpath, "Arg 0")),
                "t",
                None,
                ("none", none_bt()),
                (
                    "some",
                    builder.match_of(
                        L.call("temporal", prim(L, builder.use("t"))),
                        "tk",
                        None,
                        (
                            "some",
                            L.ret(
                                one_bt(
                                    L,
                                    L.cond(
                                        L.and_(L.is_tag(builder.use("tk"), ["date"]), L.not_(L.inner("date_only"))),
                                        simple(L, "any_datetime", L.true()),
                                        with_opt(L, builder.use("t"), L.true()),
                                    ),
                                )
                            ),
                        ),
                        ("none", L.ret(one_bt(L, simple(L, "string", L.true())))),
                    ),
                ),
            ),
        ],
    )
    ct(
        "string",
        [("opt", "fn_opt")],
        lambda: [
            L.cell("aopt", L.false()),
            L.cell("first_opt", L.false()),
            L.cell("binary", L.false()),
            each_scalar(
                L.cset("aopt", L.or_(L.cv("aopt"), builder.field(builder.use("at"), "opt"))),
                L.if_(L.eq(builder.use("i"), L.int_(0)), L.cset("first_opt", builder.field(builder.use("at"), "opt"))),
                L.cset("binary", L.or_(L.cv("binary"), L.is_tag(prim(L, builder.use("at")), ["bytes"]))),
            ),
            L.ret(
                one_bt(
                    L,
                    simple_of(
                        L,
                        L.cond(L.cv("binary"), L.var("type_prim", "bytes"), L.var("type_prim", "string")),
                        fn_opt_value(L.inner("opt"), L.cv("aopt"), L.cv("first_opt"), L.cv("aopt")),
                    ),
                )
            ),
        ],
    )

    def ct_new(name, *pairs):
        return L.new("ct_" + name, *(pairs or [entry("x", builder.tuple())]))

    for fname in ["avg", "sum"]:
        L.func(
            "fn_" + fname,
            "expr",
            "expr",
            lambda fname=fname: [
                L.ret(
                    call_of(
                        L.s(fname),
                        L.new_list("expr", builder.use("arg")),
                        ct_new("numeric_agg", entry("name", L.s(fname))),
                    )
                )
            ],
        )
    for fname in ["max", "min"]:
        L.func(
            "fn_" + fname,
            "expr",
            "expr",
            lambda fname=fname: [
                L.ret(call_of(L.s(fname), L.new_list("expr", builder.use("arg")), ct_new("first_opt")))
            ],
        )
    L.func(
        "fn_count",
        "expr",
        "expr",
        lambda: [
            L.ret(
                call_of(
                    L.s("count"),
                    L.new_list("expr", builder.use("arg")),
                    ct_new("const", entry("type", simple(L, "i64"))),
                )
            )
        ],
    )
    L.func(
        "fn_count_distinct",
        "expr",
        "expr",
        lambda: [
            L.ret(
                mkexpr(
                    L,
                    "call",
                    L.mk(
                        "e_call",
                        entry("func", L.s("count")),
                        entry("args", L.new_list("expr", builder.use("arg"))),
                        entry("compute_type", L.up(ct_new("const", entry("type", simple(L, "i64"))), "compute_type")),
                        entry("distinct", L.true()),
                    ),
                )
            )
        ],
    )
    for fname in ["dense_rank", "rank", "row_number"]:
        L.func(
            "fn_" + fname,
            "()",
            "expr",
            lambda fname=fname: [
                L.ret(call_of(L.s(fname), L.new_list("expr"), ct_new("const", entry("type", simple(L, "i64")))))
            ],
        )
    L.func(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(call_of(L.s("coalesce"), builder.use("arg"), ct_new("coalesce")))],
    )
    L.func(
        "fn_nullif",
        ("tup", "expr", "expr"),
        "expr",
        lambda: [L.ret(call_of(L.s("nullif"), L.new_list("expr", L.a(0), L.a(1)), ct_new("nullif")))],
    )
    L.func(
        "fn_str_to_str",
        ("tup", "str", "expr"),
        "expr",
        lambda: [L.ret(call_of(L.a(0), L.new_list("expr", L.a(1)), ct_new("str_to_str")))],
    )
    L.func(
        "fn_length",
        "expr",
        "expr",
        lambda: [L.ret(call_of(L.s("length"), L.new_list("expr", builder.use("arg")), ct_new("length")))],
    )
    L.func(
        "fn_abs",
        "expr",
        "expr",
        lambda: [L.ret(call_of(L.s("abs"), L.new_list("expr", builder.use("arg")), ct_new("abs")))],
    )
    L.func(
        "fn_fixed",
        ("tup", "str", ("list", "expr"), "type_prim", "fn_opt"),
        "expr",
        lambda: [L.ret(call_of(L.a(0), L.a(1), ct_new("fixed", entry("ret", L.a(2)), entry("opt", L.a(3)))))],
    )
    for fname, ctn in [
        ("same_as_first", "same_as_first"),
        ("greatest_least", "greatest_least"),
        ("window_value", "window_value"),
    ]:
        L.func(
            "fn_" + fname,
            ("tup", "str", ("list", "expr")),
            "expr",
            lambda ctn=ctn: [L.ret(call_of(L.a(0), L.a(1), ct_new(ctn)))],
        )
    L.func(
        "fn_if",
        ("tup", "expr", "expr", "expr"),
        "expr",
        lambda: [L.ret(call_of(L.s("if"), L.new_list("expr", L.a(0), L.a(1), L.a(2)), ct_new("if")))],
    )
    L.func(
        "fn_values",
        "expr",
        "expr",
        lambda: [
            L.ret(
                call_of(
                    L.s("values"),
                    L.new_list("expr", builder.use("arg")),
                    ct_new("values", entry("inner", L.up(ct_new("same_as_first"), "compute_type"))),
                )
            )
        ],
    )
    L.func("fn_mod", ("list", "expr"), "expr", lambda: [L.ret(call_of(L.s("mod"), builder.use("arg"), ct_new("mod")))])
    L.func(
        "fn_date_add",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [
            builder.let(
                "date_only",
                L.cond(
                    L.lt(L.int_(1), L.len_(L.a(1))),
                    L.match(
                        L.g(L.get(L.a(1), L.int_(1)), "view"),
                        "iv",
                        [("interval", L.call("date_unit", builder.field(builder.use("iv"), "unit")))],
                        L.true(),
                    ),
                    L.true(),
                ),
            ),
            L.ret(call_of(L.a(0), L.a(1), ct_new("date_add", entry("date_only", builder.use("date_only"))))),
        ],
    )
    L.func(
        "fn_string",
        ("tup", "str", ("list", "expr"), "fn_opt"),
        "expr",
        lambda: [L.ret(call_of(L.a(0), L.a(1), ct_new("string", entry("opt", L.a(2)))))],
    )
    L.func(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [L.ret(L.up(ct_new("const", entry("type", builder.use("arg"))), "compute_type"))],
    )


# ---- `SerialExpr` equality (field defaults)


def declare_eq(L):
    builder = L.builder

    def eq(a, b):
        return L.call("expr_eq", builder.tuple(a, b))

    def opt_eq(a, b):
        return L.call("opt_expr_eq", builder.tuple(a, b))

    L.func(
        "ubytes_eq",
        ("tup", ("list", "ubyte"), ("list", "ubyte")),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                L.if_(L.not_(L.eq(L.get(L.a(0), builder.use("i")), L.get(L.a(1), builder.use("i")))), L.ret(L.false())),
            ),
            L.ret(L.true()),
        ],
    )
    L.func(
        "uints_eq",
        ("tup", ("list", "uint"), ("list", "uint")),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                L.if_(L.not_(L.eq(L.get(L.a(0), builder.use("i")), L.get(L.a(1), builder.use("i")))), L.ret(L.false())),
            ),
            L.ret(L.true()),
        ],
    )
    L.func(
        "exprs_eq",
        ("tup", ("list", "expr"), ("list", "expr")),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                L.if_(L.not_(eq(L.get(L.a(0), builder.use("i")), L.get(L.a(1), builder.use("i")))), L.ret(L.false())),
            ),
            L.ret(L.true()),
        ],
    )
    x, y = builder.use("x"), builder.use("y")
    payload_eq = {
        "between": lambda: L.and_(
            eq(builder.field(x, "e"), builder.field(y, "e")),
            L.eq(builder.field(x, "negated"), builder.field(y, "negated")),
            eq(builder.field(x, "low"), builder.field(y, "low")),
            eq(builder.field(x, "high"), builder.field(y, "high")),
        ),
        "bin_op": lambda: L.and_(
            eq(builder.field(x, "left"), builder.field(y, "left")),
            enum_eq(L, BINOPS, builder.field(x, "op"), builder.field(y, "op")),
            eq(builder.field(x, "right"), builder.field(y, "right")),
        ),
        "bin_op_chain": lambda: L.and_(
            enum_eq(L, BINOPS, builder.field(x, "op"), builder.field(y, "op")),
            L.call("exprs_eq", builder.tuple(builder.field(x, "exprs"), builder.field(y, "exprs"))),
        ),
        "cast": lambda: L.and_(
            eq(builder.field(x, "e"), builder.field(y, "e")),
            L.call("type_eq", builder.tuple(builder.field(x, "type"), builder.field(y, "type"))),
            L.call("uints_eq", builder.tuple(builder.field(x, "type_args"), builder.field(y, "type_args"))),
        ),
        "collate": lambda: L.and_(
            eq(builder.field(x, "e"), builder.field(y, "e")),
            L.eq(builder.field(x, "collation"), builder.field(y, "collation")),
        ),
        "like": lambda: L.and_(
            eq(builder.field(x, "expr"), builder.field(y, "expr")),
            L.eq(builder.field(x, "negated"), builder.field(y, "negated")),
            eq(builder.field(x, "pattern"), builder.field(y, "pattern")),
            opt_eq(builder.field(x, "escape"), builder.field(y, "escape")),
        ),
        "lit_array": lambda: L.call("exprs_eq", builder.tuple(x, y)),
        "prefix_op": lambda: L.and_(
            enum_eq(L, [t for t, _ in PREFIX_OPS], builder.field(x, "op"), builder.field(y, "op")),
            eq(builder.field(x, "right"), builder.field(y, "right")),
        ),
        "lit_null": lambda: L.call("type_simple_eq", builder.tuple(x, y)),
        "lit_bytes": lambda: L.call("ubytes_eq", builder.tuple(x, y)),
    }

    def tag_eq(tag):
        fn = payload_eq.get(tag, lambda: L.eq(x, y))
        return L.match(L.g(L.a(1), "view"), "y", [(tag, fn())], L.false())

    serial = [t for t in SERIAL_TAGS]
    # SerialExpr's PartialEq. A field default is a `SerialExpr` in the crate; an expression without a serial form
    # can't be one, so it compares unequal to everything (the default counts as changed).
    L.func(
        "expr_eq",
        ("tup", "expr", "expr"),
        "bool",
        lambda: [
            L.ret(L.match(L.g(L.a(0), "view"), "x", [(t, tag_eq(t)) for t in serial], L.false())),
        ],
    )
    L.func(
        "opt_expr_eq",
        ("tup", ("opt", "expr"), ("opt", "expr")),
        "bool",
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "ox",
                    [
                        (
                            "some",
                            L.match(
                                L.a(1), "oy", [("some", eq(builder.use("ox"), builder.use("oy"))), ("none", L.false())]
                            ),
                        ),
                        ("none", L.is_tag(L.a(1), ["none"])),
                    ],
                )
            )
        ],
    )


# ---- a field default's SQL (`column_definition`)


def declare_migration(L):
    builder = L.builder
    # `(migrate_ctx, path, table_id, field, default expr)` -> the default's SQL (`column_definition` wraps it in
    # `default ( ... )`)
    L.func(
        "migration_default_sql",
        ("tup", "migrate_ctx", ("list", "str"), "str", "field", "expr"),
        "str",
        lambda: [
            builder.let("ft", L.g(L.a(3), "type")),
            builder.let("tables", L.new_map("str", "table_info")),
            builder.call_method(
                builder.use("tables"),
                "put",
                builder.tuple(
                    L.a(2),
                    L.new(
                        "table_info",
                        entry("sql_name", L.a(2)),
                        entry(
                            "fields",
                            L.new_list(
                                "field_info",
                                L.mk(
                                    "field_info",
                                    entry("field_id", L.g(L.a(3), "id")),
                                    entry("has_default", L.true()),
                                    entry("sql_name", L.g(L.a(3), "id")),
                                    entry("type", builder.field(builder.use("ft"), "type")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("qctx", L.call("qctx_new", builder.tuple(L.g(L.a(0), "errs"), builder.use("tables")))),
            builder.let(
                "res", L.call("expr_build", builder.tuple(builder.use("qctx"), L.a(1), L.call("scope_new"), L.a(4)))
            ),
            L.call(
                "check_assignable_expr",
                builder.tuple(
                    L.m(builder.use("qctx"), "errs"),
                    L.a(1),
                    builder.field(builder.use("ft"), "type"),
                    builder.field(builder.use("res"), "type"),
                    L.some("expr", L.a(4)),
                ),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(L.g(builder.use("qctx"), "args"))),
                cerr(
                    L,
                    builder.use("qctx"),
                    L.a(1),
                    "Default expressions must not have any parameters, but this has ",
                    L.to_s(L.len_(L.g(builder.use("qctx"), "args"))),
                    " parameters",
                ),
            ),
            L.ret(builder.field(builder.use("res"), "sql")),
        ],
    )


def export_pairs(L):
    """The `expr` export record's fields (types, constructors, helpers) for mariadb_query.exports."""
    builder = L.builder

    def f(name):
        return entry(name, builder.field(builder.use("F_" + name), "func"))

    names = (
        [t for t, _ in LITS]
        + ["lit_null", "lit_array", "e_paren", "e_star", "e_param", "e_param_list", "e_field", "e_field_ref"]
        + ["e_bin_op", "e_bin_op_chain", "e_prefix_op", "e_between", "e_call", "e_case", "e_cast", "e_collate"]
        + ["e_exists", "e_select", "e_extract", "e_interval", "e_group_concat", "e_like", "e_trim", "e_window"]
        + ["window_over_named", "window_over_spec", "window_frame", "expr_and", "expr_or", "field_param"]
        + ["eq_field", "gt_field", "gte_field", "lt_field", "lte_field", "in_field", "set_field", "compute_type_const"]
        + ["fn_" + n for n in ["avg", "sum", "max", "min", "count", "count_distinct", "dense_rank", "rank"]]
        + ["fn_" + n for n in ["row_number", "coalesce", "nullif", "str_to_str", "length", "abs", "fixed"]]
        + ["fn_" + n for n in ["same_as_first", "greatest_least", "window_value", "if", "values", "mod"]]
        + ["fn_date_add", "fn_string"]
        + ["binop_" + t for t in BINOPS]
        + ["prefix_op_" + t for t, _ in PREFIX_OPS]
        + ["order_" + t for t in ORDERS]
        + ["trim_where_" + t for t in TRIM_WHERES]
        + ["frame_type_" + t for t in FRAME_TYPES]
        + [
            "frame_bound_" + t
            for t in ["current_row", "following", "preceding", "unbounded_following", "unbounded_preceding"]
        ]
        + ["fn_opt_" + t for t in FN_OPTS]
    )
    return [
        entry("type", L.T("expr")),
        entry("view_type", L.T("expr_view")),
        entry("compute_type", L.T("compute_type")),
        entry("qctx_type", L.T("qctx")),
        entry("bt_type", L.T("bt")),
        entry("trim_where_type", L.T("trim_where")),
        entry("frame_bound_type", L.T("frame_bound")),
        entry("window_frame_type", L.T("window_frame")),
        entry("window_spec", builder.field(builder.use("F_window_spec_new"), "func")),
        *[f(n) for n in names],
    ]
