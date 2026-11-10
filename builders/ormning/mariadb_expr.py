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

from ..eco_mb import p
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
    return L.add(L.mb.operator_mul(L.long(n >> 32), L.long(1 << 32)), L.long(n & 0xFFFFFFFF))


def simple(L, tag, opt=None):
    """A non-custom type of the prim `tag`, `opt` an expr (default false)."""
    return L.mk(
        "type",
        p("opt", opt if opt is not None else L.false()),
        p("type", L.mk("type_simple", p("custom", L.none("str")), p("type", L.var("type_prim", tag)))),
    )


def simple_of(L, prim_value, opt):
    """A non-custom type of the prim value `prim_value`."""
    return L.mk(
        "type", p("opt", opt), p("type", L.mk("type_simple", p("custom", L.none("str")), p("type", prim_value)))
    )


def with_opt(L, t, opt):
    return L.mk("type", p("opt", opt), p("type", L.e.fld(t, "type")))


def with_prim(L, t, tag):
    """`t` with its simple type replaced by the non-custom prim `tag` (opt kept)."""
    return simple(L, tag, L.e.fld(t, "opt"))


def cerr(L, ctx, path, *msg):
    return err(L, L.m(ctx, "errs"), path, *msg)


def map_bt(L, list_, fn):
    """A new bt list of `fn(x)` (an expr over the element `x`) for each element."""
    e = L.e
    lbl = L.label("mb")
    return L.val(
        e.let(lbl, L.new_list("bt")),
        L.each(list_, lbl + "x", L.push(e.v(lbl), fn(e.v(lbl + "x")))),
        e.v(lbl),
    )


def bt_retype(L, x, t):
    return L.mk("bt", p("binding", L.e.fld(x, "binding")), p("type", t))


def quoted(L, x):
    """Rust's `{:?}` of a string."""
    return L.call("str_debug", x)


def mkexpr(L, tag, payload=None):
    return L.new("expr", p("view", L.var("expr_view", tag, payload)))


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
    e = L.e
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
            "frame_bound_" + tag, "expr", "frame_bound", lambda tag=tag: [L.ret(L.var("frame_bound", tag, e.v("arg")))]
        )
    L.func(
        "binop_debug", "binop", "str", lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(camel(t))) for t in BINOPS]))]
    )
    L.func("order_sql", "order", "str", lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(t)) for t in ORDERS]))])


# ---- scopes, the context


def declare_ctx(L):
    e, mb = L.e, L.mb

    L.obj("scope", [("entries", ("list", "bt")), ("index", ("map", "str", "int_box"))])

    def bkey(b):
        return L.cat(e.fld(b, "table_id"), SEP, e.fld(b, "id"))

    L.func(
        "scope_new",
        "()",
        "scope",
        lambda: [L.ret(L.new("scope", p("entries", L.new_list("bt")), p("index", L.new_map("str", "int_box"))))],
    )
    # `scope.insert(binding, type)`
    L.func(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            e.let("k", bkey(L.a(1))),
            e.let("ent", L.mk("bt", p("binding", L.a(1)), p("type", L.a(2)))),
            L.ifel(
                e.call_m(L.g(L.a(0), "index"), "has", e.v("k")),
                [
                    L.lset(
                        L.g(L.a(0), "entries"),
                        mb.as_(e.call_m(L.g(L.a(0), "index"), "get", e.v("k")), mb.types_int()),
                        e.v("ent"),
                    )
                ],
                [
                    e.call_m(
                        L.g(L.a(0), "index"),
                        "put",
                        e.tup(e.v("k"), mb.as_(L.len_(L.g(L.a(0), "entries")), L.TL("int_box"))),
                    ),
                    L.push(L.g(L.a(0), "entries"), e.v("ent")),
                ],
            ),
        ],
    )
    L.func(
        "scope_get",
        ("tup", "scope", "binding"),
        ("opt", "type"),
        lambda: [
            e.let("k", bkey(L.a(1))),
            L.if_(
                e.call_m(L.g(L.a(0), "index"), "has", e.v("k")),
                L.ret(
                    L.some(
                        "type",
                        e.fld(
                            L.get(
                                L.g(L.a(0), "entries"),
                                mb.as_(e.call_m(L.g(L.a(0), "index"), "get", e.v("k")), mb.types_int()),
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
            e.let("s", L.call("scope_new")),
            L.each(
                L.g(e.v("arg"), "entries"),
                "x",
                L.call("scope_put", e.tup(e.v("s"), e.fld(e.v("x"), "binding"), e.fld(e.v("x"), "type"))),
            ),
            L.ret(e.v("s")),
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
                L.if_(L.eq(e.fld(e.v("f"), "field_id"), L.a(1)), L.ret(L.some("field_info", e.v("f")))),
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
    L.method("qctx", "set_errs", "errs", None, lambda: [L.lset(L.inner("errs_cell"), L.int_(0), e.v("arg"))])
    L.method("qctx", "set_parent", "parent", None, lambda: [mb.set(L.inner("expr_parent"), e.v("arg"))])
    L.method(
        "qctx",
        "set_in_duplicate_key_update",
        "bool",
        None,
        lambda: [mb.set(L.inner("in_duplicate_key_update"), e.v("arg"))],
    )
    L.method(
        "qctx",
        "push_outer",
        "scope",
        None,
        lambda: [
            L.ifel(
                L.lt(L.inner("outer_len"), L.len_(L.inner("outer"))),
                [L.lset(L.inner("outer"), L.inner("outer_len"), e.v("arg"))],
                [L.push(L.inner("outer"), e.v("arg"))],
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
        lambda: [L.push(L.inner("query_args"), e.v("arg")), L.ret(L.sub(L.len_(L.inner("query_args")), L.int_(1)))],
    )
    L.func(
        "qctx_new",
        ("tup", "errs", ("map", "str", "table_info")),
        "qctx",
        lambda: [
            L.ret(
                L.new(
                    "qctx",
                    p("errs_cell", L.new_list("errs", L.a(0))),
                    p("expr_parent", L.var("parent", "other")),
                    p("in_duplicate_key_update", L.false()),
                    p("outer", L.new_list("scope")),
                    p("outer_len", L.int_(0)),
                    p("args", L.new_list("arg_decl")),
                    p("arg_index", L.new_map("str", "int_box")),
                    p("list_index", L.new_map("str", "int_box")),
                    p("query_args", L.new_list("query_arg")),
                    p("table_aliases", L.new_map("str", "str")),
                    p("tables", L.a(1)),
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
    e, mb = L.e, L.mb

    def b2i(x):
        return mb.as_(x, mb.types_int())

    def custom_debug(o):
        return L.match(o, "cd", [("some", L.cat("Some(", quoted(L, e.v("cd")), ")")), ("none", L.s("None"))])

    L.func(
        "type_simple_eq",
        ("tup", "type_simple", "type_simple"),
        "bool",
        lambda: [
            L.ret(
                L.and_(
                    L.call("opt_str_eq", e.tup(e.fld(L.a(0), "custom"), e.fld(L.a(1), "custom"))),
                    L.call("prim_eq", e.tup(e.fld(L.a(0), "type"), e.fld(L.a(1), "type"))),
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
                    L.eq(e.fld(L.a(0), "opt"), e.fld(L.a(1), "opt")),
                    L.call("type_simple_eq", e.tup(e.fld(L.a(0), "type"), e.fld(L.a(1), "type"))),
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
                    L.not_(L.call("type_eq", e.tup(L.get(L.a(0), e.v("i")), L.get(L.a(1), e.v("i"))))),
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
            e.let("parts", L.new_list("str")),
            L.each(e.v("arg"), "t", L.push(e.v("parts"), L.call("type_debug", e.v("t")))),
            L.ret(L.cat("[", L.join(e.v("parts"), ", "), "]")),
        ],
    )
    # `{:?}` of the `Vec<&SimpleSimpleType>` of a bt list
    L.func(
        "bt_prims_debug",
        ("list", "bt"),
        "str",
        lambda: [
            e.let("parts", L.new_list("str")),
            L.each(e.v("arg"), "x", L.push(e.v("parts"), pdebug(L, e.fld(e.v("x"), "type")))),
            L.ret(L.cat("[", L.join(e.v("parts"), ", "), "]")),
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
            L.ret(L.some("type", e.fld(L.get(L.a(2), L.int_(0)), "type"))),
        ],
    )
    L.func(
        "numeric_rank",
        "numeric_class",
        "int",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(c, L.int_(r)) for c, r in NUMERIC_RANK.items()]))],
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
            L.if_(L.call("prim_eq", e.tup(L.a(2), prim(L, L.a(0)))), L.ret(L.a(0))),
            L.if_(L.call("prim_eq", e.tup(L.a(2), prim(L, L.a(1)))), L.ret(L.a(1))),
            L.ret(
                L.mk(
                    "type",
                    p("opt", e.fld(L.a(0), "opt")),
                    p(
                        "type",
                        L.mk(
                            "type_simple",
                            p(
                                "custom",
                                L.match(
                                    e.fld(L.a(0), "type", "custom"),
                                    "lc",
                                    [("some", L.some("str", e.v("lc"))), ("none", e.fld(L.a(1), "type", "custom"))],
                                ),
                            ),
                            p("type", L.a(2)),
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
            e.let("l", L.a(2)),
            e.let("r", L.a(3)),
            e.match_of(
                L.call("general_unify", e.tup(prim(L, e.v("l")), prim(L, e.v("r")))),
                "u",
                None,
                (
                    "none",
                    e.seq(
                        cerr(
                            L,
                            L.a(0),
                            L.a(1),
                            "Operator arms types don't match: left has type ",
                            pdebug(L, e.v("l")),
                            " and right has ",
                            pdebug(L, e.v("r")),
                        ),
                        L.ret(e.v("l")),
                    ),
                ),
                (
                    "some",
                    e.seq(
                        e.match_of(
                            e.fld(e.v("l"), "type", "custom"),
                            "lc",
                            e.seq(),
                            (
                                "some",
                                e.match_of(
                                    e.fld(e.v("r"), "type", "custom"),
                                    "rc",
                                    e.seq(),
                                    (
                                        "some",
                                        L.if_(
                                            L.not_(L.eq(e.v("lc"), e.v("rc"))),
                                            cerr(
                                                L,
                                                L.a(0),
                                                L.a(1),
                                                "Operator arms custom types don't match: left has type ",
                                                e.v("lc"),
                                                " and right has ",
                                                e.v("rc"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.let("out", L.call("unified_type", e.tup(e.v("l"), e.v("r"), e.v("u")))),
                        L.ret(with_opt(L, e.v("out"), L.or_(e.fld(e.v("l"), "opt"), e.fld(e.v("r"), "opt")))),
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
            e.let("l", L.a(2)),
            e.let("r", L.a(3)),
            L.if_(
                L.not_(L.eq(L.len_(e.v("l")), L.len_(e.v("r")))),
                cerr(
                    L,
                    L.a(0),
                    L.a(1),
                    "Operator arms record type lengths don't match: left has ",
                    L.to_s(L.len_(e.v("l"))),
                    " fields and right has ",
                    L.to_s(L.len_(e.v("r"))),
                ),
                L.ret(e.v("l")),
            ),
            L.if_(
                L.and_(L.eq(L.len_(e.v("l")), L.int_(1)), L.eq(L.len_(e.v("r")), L.int_(1))),
                L.ret(
                    L.new_list(
                        "bt",
                        bt_retype(
                            L,
                            L.get(e.v("l"), L.int_(0)),
                            L.call(
                                "check_general_same_type",
                                e.tup(
                                    L.a(0),
                                    L.a(1),
                                    e.fld(L.get(e.v("l"), L.int_(0)), "type"),
                                    e.fld(L.get(e.v("r"), L.int_(0)), "type"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            e.let("out", L.new_list("bt")),
            L.range_(
                L.len_(e.v("l")),
                "i",
                L.push(
                    e.v("out"),
                    bt_retype(
                        L,
                        L.get(e.v("l"), e.v("i")),
                        L.call(
                            "check_general_same_type",
                            e.tup(
                                L.a(0),
                                pp(L, L.a(1), "Record pair ", L.to_s(e.v("i"))),
                                e.fld(L.get(e.v("l"), e.v("i")), "type"),
                                e.fld(L.get(e.v("r"), e.v("i")), "type"),
                            ),
                        ),
                    ),
                ),
            ),
            L.ret(e.v("out")),
        ],
    )
    L.func(
        "check_same",
        ("tup", "errs", ("list", "str"), ("list", "bt"), ("list", "bt")),
        ("opt", "type"),
        lambda: [
            e.match_of(
                L.call("assert_scalar", e.tup(L.a(0), pp(L, L.a(1), "Left"), L.a(2))),
                "l",
                None,
                ("none", L.ret(L.none("type"))),
                (
                    "some",
                    e.match_of(
                        L.call("assert_scalar", e.tup(L.a(0), pp(L, L.a(1), "Right"), L.a(3))),
                        "r",
                        None,
                        ("none", L.ret(L.none("type"))),
                        (
                            "some",
                            e.seq(
                                L.if_(
                                    L.and_(
                                        L.is_some(e.fld(e.v("l"), "type", "custom")),
                                        L.is_some(e.fld(e.v("r"), "type", "custom")),
                                        L.not_(
                                            L.call(
                                                "opt_str_eq",
                                                e.tup(
                                                    e.fld(e.v("l"), "type", "custom"), e.fld(e.v("r"), "type", "custom")
                                                ),
                                            )
                                        ),
                                    ),
                                    err(
                                        L,
                                        L.a(0),
                                        L.a(1),
                                        "Operator arms custom types don't match: left has type ",
                                        custom_debug(e.fld(e.v("l"), "type", "custom")),
                                        " and right has ",
                                        custom_debug(e.fld(e.v("r"), "type", "custom")),
                                    ),
                                ),
                                e.match_of(
                                    L.call("unify_types", e.tup(prim(L, e.v("l")), prim(L, e.v("r")))),
                                    "u",
                                    None,
                                    (
                                        "none",
                                        e.seq(
                                            err(
                                                L,
                                                L.a(0),
                                                L.a(1),
                                                "Operator arms types don't match: left has type ",
                                                pdebug(L, e.v("l")),
                                                " and right has ",
                                                pdebug(L, e.v("r")),
                                            ),
                                            L.ret(L.some("type", e.v("l"))),
                                        ),
                                    ),
                                    (
                                        "some",
                                        e.seq(
                                            e.let("out", L.call("unified_type", e.tup(e.v("l"), e.v("r"), e.v("u")))),
                                            L.ret(
                                                L.some(
                                                    "type",
                                                    with_opt(
                                                        L,
                                                        e.v("out"),
                                                        L.or_(e.fld(e.v("l"), "opt"), e.fld(e.v("r"), "opt")),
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
            e.match_of(
                L.call("assert_scalar", e.tup(L.m(L.a(0), "errs"), L.a(1), L.a(2))),
                "t",
                None,
                ("none", e.seq()),
                (
                    "some",
                    L.if_(
                        L.not_(L.is_tag(prim(L, e.v("t")), NUMERIC_PRIMS + ["any_null"])),
                        cerr(L, L.a(0), L.a(1), "Expected a bool or number but got ", pdebug(L, e.v("t"))),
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
            e.let("ab", e.call(mb.eval_str_utf8(), L.a(0))),
            e.let("bb", e.call(mb.eval_str_utf8(), L.a(1))),
            L.if_(L.not_(L.eq(L.len_(e.v("ab")), L.len_(e.v("bb")))), L.ret(L.false())),
            L.range_(
                L.len_(e.v("ab")),
                "i",
                e.let("x", b2i(L.get(e.v("ab"), e.v("i")))),
                e.let("y", b2i(L.get(e.v("bb"), e.v("i")))),
                L.if_(
                    L.not_(
                        L.or_(
                            L.eq(e.v("x"), e.v("y")),
                            L.and_(
                                L.not_(L.lt(e.v("x"), L.int_(65))),
                                L.not_(L.lt(L.int_(90), e.v("x"))),
                                L.eq(L.add(e.v("x"), L.int_(32)), e.v("y")),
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
        lambda: [L.ret(L.or_(*[L.call("str_ascii_ci_eq", e.tup(e.v("arg"), L.s(u))) for u in DATE_UNITS]))],
    )
    L.func(
        "to_sql_cast_type",
        "type_prim",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(CAST_TYPE[t])) for t in PRIMS]))],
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
                    view(e.v("arg")),
                    "v",
                    [
                        *[(t, L.true()) for t in LIT_TAGS],
                        (
                            "lit_array",
                            L.val(
                                L.each(
                                    e.v("v"), "el", L.if_(L.not_(L.call("is_sql_literal", e.v("el"))), L.ret(L.false()))
                                ),
                                L.true(),
                            ),
                        ),
                        ("paren", L.call("is_sql_literal", e.v("v"))),
                        (
                            "prefix_op",
                            L.cond(
                                L.is_tag(e.fld(e.v("v"), "op"), ["minus"]),
                                L.call("is_sql_literal", e.fld(e.v("v"), "right")),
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
        return e.mb.labeled(
            lbl,
            e.seq(
                L.each(list_, "acx", L.if_(L.call("is_computed", e.v("acx")), e.mb.return_to(lbl, L.true()))),
                e.mb.return_to(lbl, L.false()),
            ),
        )

    L.func(
        "is_computed",
        "expr",
        "bool",
        lambda: [
            L.ret(
                L.match(
                    view(e.v("arg")),
                    "v",
                    [
                        ("bin_op", L.is_tag(e.fld(e.v("v"), "op"), ARITH_BITWISE)),
                        ("bin_op_chain", L.is_tag(e.fld(e.v("v"), "op"), ARITH_BITWISE)),
                        ("prefix_op", L.is_tag(e.fld(e.v("v"), "op"), ["minus", "bitwise_not"])),
                        ("cast", L.true()),
                        ("extract", L.true()),
                        (
                            "call",
                            L.cond(
                                L.or_(*[L.eq(e.fld(e.v("v"), "func"), L.s(f)) for f in PASS_THROUGH_FUNCS]),
                                any_computed(e.fld(e.v("v"), "args")),
                                L.true(),
                            ),
                        ),
                        (
                            "case",
                            L.or_(
                                L.val(
                                    L.each(
                                        e.fld(e.v("v"), "conditions"),
                                        "cc",
                                        L.if_(L.call("is_computed", e.fld(e.v("cc"), "res")), L.ret(L.true())),
                                    ),
                                    L.false(),
                                ),
                                L.match(
                                    e.fld(e.v("v"), "else_"),
                                    "ce",
                                    [("some", L.call("is_computed", e.v("ce"))), ("none", L.false())],
                                ),
                            ),
                        ),
                        ("paren", L.call("is_computed", e.v("v"))),
                        ("collate", L.call("is_computed", e.fld(e.v("v"), "e"))),
                        ("window", L.call("is_computed", e.fld(e.v("v"), "expr"))),
                        # `s.returning.len() == 1 && is_computed(&s.returning[0].e)`, over the statement (phase B2)
                        ("select", L.call("select_computed", e.v("v"))),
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
                    view(e.v("arg")),
                    "v",
                    [
                        *[
                            (t, L.some("long", mb.as_(e.v("v"), mb.types_long())))
                            for t in ["lit_i16", "lit_i32", "lit_any_int", "lit_i64", "lit_u32"]
                        ],
                        (
                            "lit_u64",
                            L.cond(L.lt(e.v("v"), L.long(0)), L.none("long"), L.some("long", e.v("v"))),
                        ),
                    ],
                    L.none("long"),
                )
            )
        ],
    )

    def zero_of(spec):
        return mb.as_(e.n(0), L.TL(spec))

    L.func(
        "nonzero_literal",
        "expr",
        "bool",
        lambda: [
            L.ret(
                L.match(
                    view(e.v("arg")),
                    "v",
                    [
                        *[
                            (t, L.not_(L.eq(e.v("v"), zero_of(spec))))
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
                        ("lit_any_decimal", L.call("decimal_nonzero", e.v("v"))),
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
        return b2i(L.get(e.v("bs"), i))

    def is_digit(x):
        return L.and_(L.not_(L.lt(x, ch("0"))), L.not_(L.lt(ch("9"), x)))

    def has_more():
        return L.lt(L.cv("i"), e.v("n"))

    def adv():
        return L.cset("i", L.add(L.cv("i"), L.int_(1)))

    def scan_digits(int_part):
        lbl = L.label("dg")
        return e.mb.labeled(
            lbl,
            e.mb.loop(
                e.seq(
                    L.if_(L.not_(has_more()), e.mb.return_label(lbl)),
                    e.let("c", at(L.cv("i"))),
                    L.if_(L.not_(is_digit(e.v("c"))), e.mb.return_label(lbl)),
                    L.cset("any_digit", L.true()),
                    *([L.cset("int_len", L.add(L.cv("int_len"), L.int_(1)))] if int_part else []),
                    L.push(e.v("digits"), L.sub(e.v("c"), ch("0"))),
                    adv(),
                )
            ),
        )

    L.func(
        "decimal_nonzero",
        "str",
        "bool",
        lambda: [
            e.let("bs", e.call(mb.eval_str_utf8(), e.v("arg"))),
            e.let("n", L.len_(e.v("bs"))),
            L.cell("i", L.int_(0)),
            L.if_(L.and_(has_more(), L.or_(L.eq(at(L.cv("i")), ch("+")), L.eq(at(L.cv("i")), ch("-")))), adv()),
            e.let("rest", L.call("utf8_slice", e.tup(e.v("bs"), L.cv("i")))),
            L.if_(
                L.or_(*[L.call("str_ascii_ci_eq", e.tup(e.v("rest"), L.s(w))) for w in ["inf", "infinity", "nan"]]),
                L.ret(L.true()),
            ),
            e.let("digits", L.new_list("int")),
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
                e.mb.labeled(
                    "ed",
                    e.mb.loop(
                        e.seq(
                            L.if_(L.not_(has_more()), e.mb.return_label("ed")),
                            e.let("c", at(L.cv("i"))),
                            L.if_(L.not_(is_digit(e.v("c"))), e.mb.return_label("ed")),
                            L.cset("exp_digit", L.true()),
                            # saturates: beyond any exponent that matters
                            L.if_(
                                L.lt(L.cv("exp"), L.long(1000000000)),
                                L.cset(
                                    "exp",
                                    L.add(
                                        mb.operator_mul(L.cv("exp"), L.long(10)),
                                        mb.as_(L.sub(e.v("c"), ch("0")), mb.types_long()),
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
            e.mb.labeled(
                "fz",
                L.range_(
                    L.len_(e.v("digits")),
                    "j",
                    L.if_(
                        L.not_(L.eq(L.get(e.v("digits"), e.v("j")), L.int_(0))),
                        L.cset("first", e.v("j")),
                        e.mb.return_label("fz"),
                    ),
                ),
            ),
            L.if_(L.lt(L.cv("first"), L.int_(0)), L.ret(L.false())),
            e.let(
                "k",
                L.add(mb.as_(L.sub(L.sub(L.cv("int_len"), L.int_(1)), L.cv("first")), mb.types_long()), L.cv("exp")),
            ),
            L.if_(L.lt(L.long(-324), e.v("k")), L.ret(L.true())),
            L.if_(L.lt(e.v("k"), L.long(-324)), L.ret(L.false())),
            # at 10^-324: nonzero when the digits exceed 2^-1075's
            e.let("half", e.call(mb.eval_str_utf8(), L.s(half))),
            L.range_(
                L.len_(e.v("half")),
                "h",
                e.let("hd", L.sub(b2i(L.get(e.v("half"), e.v("h"))), ch("0"))),
                e.let("di", L.add(L.cv("first"), e.v("h"))),
                e.let(
                    "dd",
                    L.cond(L.lt(e.v("di"), L.len_(e.v("digits"))), L.get(e.v("digits"), e.v("di")), L.int_(0)),
                ),
                L.if_(L.lt(e.v("hd"), e.v("dd")), L.ret(L.true())),
                L.if_(L.lt(e.v("dd"), e.v("hd")), L.ret(L.false())),
            ),
            # equal so far: greater when any further digit is nonzero
            L.range_(
                L.len_(e.v("digits")),
                "q",
                L.if_(
                    L.and_(
                        L.not_(L.lt(e.v("q"), L.add(L.cv("first"), L.len_(e.v("half"))))),
                        L.not_(L.eq(L.get(e.v("digits"), e.v("q")), L.int_(0))),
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
            e.let("out", e.list_new(mb.types_byte())),
            L.range_(
                L.sub(L.len_(L.a(0)), L.a(1)),
                "i",
                L.push(e.v("out"), L.get(L.a(0), L.add(L.a(1), e.v("i")))),
            ),
            L.ret(L.call("utf8", e.v("out"))),
        ],
    )

    # `check_assignable` over a built expression and its source
    L.func(
        "check_assignable_expr",
        ("tup", "errs", ("list", "str"), "type", ("list", "bt"), ("opt", "expr")),
        None,
        lambda: [
            e.match_of(
                L.call("assert_scalar", e.tup(L.a(0), L.a(1), L.a(3))),
                "r",
                None,
                ("none", e.seq()),
                (
                    "some",
                    L.call(
                        "check_assignable",
                        e.tup(
                            L.a(0),
                            L.a(1),
                            L.a(2),
                            e.v("r"),
                            L.match(L.a(4), "s", [("some", L.call("is_computed", e.v("s"))), ("none", L.false())]),
                            L.match(L.a(4), "s", [("some", L.call("int_literal", e.v("s"))), ("none", L.none("long"))]),
                            L.match(L.a(4), "s", [("some", L.call("is_sql_literal", e.v("s"))), ("none", L.false())]),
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
            e.match_of(
                L.call("assert_scalar", e.tup(L.m(L.a(0), "errs"), L.a(1), L.a(2))),
                "t",
                None,
                ("none", e.seq()),
                (
                    "some",
                    L.if_(
                        L.or_(L.not_(L.is_tag(prim(L, e.v("t")), INTS)), e.fld(e.v("t"), "opt")),
                        cerr(
                            L,
                            L.a(0),
                            L.a(1),
                            "Limits must be non-optional integers, but the expression has type ",
                            L.call("type_debug", e.v("t")),
                        ),
                    ),
                ),
            )
        ],
    )


# ---- literal text


def declare_literals(L):
    e, mb = L.e, L.mb

    def b2i(x):
        return mb.as_(x, mb.types_int())

    L.func(
        "str_has_byte",
        ("tup", "str", "int"),
        "bool",
        lambda: [
            L.each(e.call(mb.eval_str_utf8(), L.a(0)), "b", L.if_(L.eq(b2i(e.v("b")), L.a(1)), L.ret(L.true()))),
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
            e.let("hex", e.call(mb.eval_str_utf8(), e.s(digits))),
            e.let("out", e.list_new(mb.types_byte())),
            L.each(
                e.call(mb.eval_str_utf8(), e.v("arg")),
                "x",
                e.let("x0", b2i(e.v("x"))),
                e.let("xi", L.cond(L.lt(e.v("x0"), L.int_(0)), L.add(e.v("x0"), L.int_(256)), e.v("x0"))),
                L.push(e.v("out"), L.get(e.v("hex"), mb.operator_div(e.v("xi"), L.int_(16)))),
                L.push(e.v("out"), L.get(e.v("hex"), mb.operator_mod(e.v("xi"), L.int_(16)))),
            ),
            L.ret(L.call("utf8", e.v("out"))),
        ],
    )
    # A string literal's SQL (the crate's `Expr::LitString` build).
    L.func(
        "lit_string_sql",
        ("tup", "errs", ("list", "str"), "str"),
        "str",
        lambda: [
            L.if_(
                L.call("str_has_byte", e.tup(L.a(2), L.int_(ord(MARKER)))),
                err(L, L.a(0), L.a(1), "String literals can't contain the character \\u{1}"),
            ),
            L.if_(
                L.call("str_has_byte", e.tup(L.a(2), L.int_(ord("\\")))),
                L.ret(L.cat("_utf8mb4 x'", L.call("str_hex", L.a(2)), "'")),
            ),
            L.ret(L.cat("'", L.call("str_replace", e.tup(L.a(2), L.s("'"), L.s("''"))), "'")),
        ],
    )
    # `u64` text of a long's bits
    L.func(
        "u64_text",
        "long",
        "str",
        lambda: [
            L.if_(L.not_(L.lt(e.v("arg"), L.long(0))), L.ret(L.to_s(e.v("arg")))),
            # bits + 2^64 = (arg - i64::MIN) + 2^63
            e.let("a", L.sub(e.v("arg"), big_long(L, -(1 << 63)))),
            L.cell("q", L.add(mb.operator_div(e.v("a"), L.long(10)), big_long(L, (1 << 63) // 10))),
            L.cell("r", L.add(mb.operator_mod(e.v("a"), L.long(10)), L.long((1 << 63) % 10))),
            L.if_(
                L.not_(L.lt(L.cv("r"), L.long(10))),
                L.cset("q", L.add(L.cv("q"), L.long(1))),
                L.cset("r", L.sub(L.cv("r"), L.long(10))),
            ),
            L.ret(L.cat(L.to_s(L.cv("q")), L.to_s(L.cv("r")))),
        ],
    )

    def pad(x, width):
        return L.call("pad_long", e.tup(x, L.int_(width)))

    # chrono's `%Y-%m-%d %H:%M:%S%.6f` of a naive time in microseconds since the epoch
    L.func(
        "datetime_us_text",
        "long",
        "str",
        lambda: [
            e.let("q", mb.operator_div(e.v("arg"), L.long(1000))),
            e.let(
                "ms",
                L.cond(
                    L.and_(
                        L.lt(e.v("arg"), L.long(0)),
                        L.not_(L.eq(mb.operator_mul(e.v("q"), L.long(1000)), e.v("arg"))),
                    ),
                    L.sub(e.v("q"), L.long(1)),
                    e.v("q"),
                ),
            ),
            e.let("sub", L.sub(e.v("arg"), mb.operator_mul(e.v("ms"), L.long(1000)))),
            e.let("c", L.call("civil_of_ms", e.v("ms"))),
            L.ret(
                L.cat(
                    pad(e.fld(e.v("c"), "year"), 4),
                    "-",
                    pad(e.fld(e.v("c"), "month"), 2),
                    "-",
                    pad(e.fld(e.v("c"), "day"), 2),
                    " ",
                    pad(e.fld(e.v("c"), "hour"), 2),
                    ":",
                    pad(e.fld(e.v("c"), "minute"), 2),
                    ":",
                    pad(e.fld(e.v("c"), "second"), 2),
                    ".",
                    pad(L.add(mb.operator_mul(e.fld(e.v("c"), "ms"), L.long(1000)), e.v("sub")), 6),
                )
            ),
        ],
    )


# ---- building


def declare_build(L):
    e, mb = L.e, L.mb
    ctx, path, scope = L.a(0), L.a(1), L.a(2)

    def build(c, pth, sc, x):
        return L.call("expr_build", e.tup(c, pth, sc, x))

    def sub(name, x, *seg):
        """`let name = build(x)` under the path segment `seg` (cat parts)."""
        return e.let(name, build(ctx, pp(L, path, *seg), scope, x))

    def ret_one(tag, sql, opt=None):
        return L.ret(built(L, one_bt(L, simple(L, tag, opt)), sql))

    def ret_tokens(types, t):
        return L.ret(built(L, types, text(L, t)))

    def float_check(v):
        return L.if_(
            L.not_(L.eq(e.fld(L.call("float_digits", L.to_s(v)), "special"), L.s(""))),
            cerr(
                L,
                ctx,
                path,
                "MariaDB doesn't have NaN or infinite floats, but got ",
                L.call("float_display", L.to_s(v)),
            ),
        )

    def lit_case(tag):
        v = e.v("v")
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
            return e.seq(float_check(v), ret_one("any_float", L.call("float_exp", L.to_s(v))))
        if tag in ("lit_i16", "lit_i32", "lit_i64", "lit_u32"):
            return ret_one(tag[4:], L.to_s(v))
        if tag == "lit_u64":
            return ret_one("u64", L.call("u64_text", v))
        if tag == "lit_f32":
            return e.seq(float_check(v), ret_one("f32", L.cat("cast(", L.call("float_exp", L.to_s(v)), " as float)")))
        if tag == "lit_f64":
            return e.seq(float_check(v), ret_one("f64", L.call("float_exp", L.to_s(v))))
        if tag == "lit_string":
            return ret_one("string", L.call("lit_string_sql", e.tup(L.m(ctx, "errs"), path, v)))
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
            return e.seq(
                e.let("out", tok(L)),
                ts(L, e.v("out"), keyword),
                ts(L, e.v("out"), L.call("lit_string_sql", e.tup(L.m(ctx, "errs"), path, v))),
                L.ret(built(L, one_bt(L, simple(L, ptag)), text(L, e.v("out")))),
            )
        raise ValueError(tag)

    def lit_array_case():
        v = e.v("v")
        return e.seq(
            L.if_(
                L.not_(L.is_tag(e.v("parent"), ["comparison", "in_list"])),
                cerr(
                    L, ctx, path, "MariaDB doesn't have arrays; lists can only be used with `in` or for comparing rows"
                ),
            ),
            L.if_(L.eq(L.len_(v), L.int_(0)), cerr(L, ctx, path, "MariaDB doesn't allow empty lists")),
            *row_body(L, ctx, path, scope, v),
        )

    def local_binding(name):
        return L.mk("binding", p("id", name), p("table_id", L.s("")))

    def marker(*parts):
        return L.cat(MARKER, *parts, MARKER)

    def param_case():
        v = e.v("v")
        name = e.fld(v, "name")
        return e.seq(
            e.let("out", tok(L)),
            e.let("ppath", pp(L, path, "Param (", name, ")")),
            e.let("t", e.fld(v, "type")),
            L.if_(
                e.call_m(L.g(ctx, "list_index"), "has", name),
                cerr(L, ctx, e.v("ppath"), "Parameter ", name, " is used both as a list and as a single value"),
            ),
            L.ifel(
                e.call_m(L.g(ctx, "arg_index"), "has", name),
                [
                    e.let(
                        "prev_t",
                        L.get(
                            e.fld(
                                L.get(
                                    L.g(ctx, "args"),
                                    mb.as_(e.call_m(L.g(ctx, "arg_index"), "get", name), mb.types_int()),
                                ),
                                "types",
                            ),
                            L.int_(0),
                        ),
                    ),
                    L.if_(
                        L.not_(L.call("type_eq", e.tup(e.v("t"), e.v("prev_t")))),
                        cerr(
                            L,
                            ctx,
                            e.v("ppath"),
                            "Parameter ",
                            name,
                            " specified with multiple types: ",
                            L.call("type_debug", e.v("t")),
                            ", ",
                            L.call("type_debug", e.v("prev_t")),
                        ),
                    ),
                ],
                [
                    e.call_m(
                        L.g(ctx, "arg_index"),
                        "put",
                        e.tup(name, mb.as_(L.len_(L.g(ctx, "args")), L.TL("int_box"))),
                    ),
                    L.push(
                        L.g(ctx, "args"),
                        L.mk(
                            "arg_decl", p("name", name), p("list", L.false()), p("types", L.new_list("type", e.v("t")))
                        ),
                    ),
                ],
            ),
            e.let("qi", L.m(ctx, "push_query_arg", L.var("query_arg", "single", name))),
            e.let("mk", marker(L.to_s(e.v("qi")))),
            L.ifel(
                L.is_tag(prim(L, e.v("t")), ["decimal"]),
                [ts(L, e.v("out"), "cast("), ts(L, e.v("out"), e.v("mk")), ts(L, e.v("out"), "as decimal(65, 30))")],
                [ts(L, e.v("out"), e.v("mk"))],
            ),
            ret_tokens(
                L.new_list("bt", L.mk("bt", p("binding", local_binding(name)), p("type", e.v("t")))), e.v("out")
            ),
        )

    def param_list_case():
        v = e.v("v")
        name = e.fld(v, "name")
        types = e.fld(v, "types")
        return e.seq(
            e.let("out", tok(L)),
            e.let("ppath", pp(L, path, "Param list (", name, ")")),
            L.if_(
                L.not_(L.is_tag(e.v("parent"), ["in_list"])),
                cerr(
                    L,
                    ctx,
                    e.v("ppath"),
                    "List parameters can only be used as the list in `in (...)` or `not in (...)`",
                ),
            ),
            L.if_(
                L.not_(L.call("list_param_values", e.tup(ctx, e.v("ppath"), name, types))),
                L.ret(empty_built(L)),
            ),
            e.let("width", L.len_(types)),
            e.let("tpl", L.call("list_param_templates", types)),
            e.let(
                "template",
                L.cond(
                    L.eq(e.v("width"), L.int_(1)),
                    L.join(e.v("tpl"), ""),
                    L.cat("(", L.join(e.v("tpl"), ", "), ")"),
                ),
            ),
            e.let(
                "qi",
                L.m(
                    ctx,
                    "push_query_arg",
                    L.var(
                        "query_arg",
                        "list",
                        L.mk(
                            "query_arg_list", p("name", name), p("template", e.v("template")), p("width", e.v("width"))
                        ),
                    ),
                ),
            ),
            ts(L, e.v("out"), marker("L", L.to_s(e.v("qi")))),
            e.let("rt", L.new_list("bt")),
            L.each(types, "pt", L.push(e.v("rt"), L.mk("bt", p("binding", local_binding(name)), p("type", e.v("pt"))))),
            ret_tokens(e.v("rt"), e.v("out")),
        )

    def field_ref_debug(f):
        return L.cat(
            "FieldRef { field_id: ",
            quoted(L, e.fld(f, "field_id")),
            ", table_id: ",
            quoted(L, e.fld(f, "table_id")),
            " }",
        )

    def outer_rev(name, *stmts):
        return L.range_(
            L.g(ctx, "outer_len"),
            name + "j",
            e.let(name, L.get(L.g(ctx, "outer"), L.sub(L.sub(L.g(ctx, "outer_len"), L.int_(1)), e.v(name + "j")))),
            *stmts,
        )

    def field_case():
        v = e.v("v")
        fid = e.fld(v, "field_id")
        tbl = e.fld(v, "table_id")

        def collect(sc):
            return L.each(
                L.g(sc, "entries"),
                "se",
                L.if_(
                    L.eq(e.fld(e.v("se"), "binding", "id"), fid),
                    L.push(e.v("found_list"), e.fld(e.v("se"), "type")),
                ),
            )

        return e.seq(
            e.let("name", L.mk("binding", p("id", fid), p("table_id", tbl))),
            L.cell("found", L.call("scope_get", e.tup(scope, e.v("name")))),
            L.if_(
                L.not_(L.is_some(L.cv("found"))),
                e.mb.labeled(
                    "os",
                    outer_rev(
                        "osc",
                        e.match_of(
                            L.call("scope_get", e.tup(e.v("osc"), e.v("name"))),
                            "ot",
                            None,
                            ("some", e.seq(L.cset("found", L.some("type", e.v("ot"))), e.mb.return_label("os"))),
                            ("none", e.seq()),
                        ),
                    ),
                ),
            ),
            e.let(
                "t",
                L.match(
                    L.cv("found"),
                    "ft",
                    [
                        ("some", e.v("ft")),
                        (
                            "none",
                            L.val(
                                L.if_(
                                    L.not_(L.eq(tbl, L.s(""))),
                                    e.let("avail", L.new_list("str")),
                                    L.each(
                                        L.g(scope, "entries"),
                                        "se",
                                        L.push(e.v("avail"), L.call("binding_text", e.fld(e.v("se"), "binding"))),
                                    ),
                                    e.let("sorted", L.call("strs_sorted", e.v("avail"))),
                                    e.let("quoted", L.new_list("str")),
                                    L.each(e.v("sorted"), "sx", L.push(e.v("quoted"), quoted(L, e.v("sx")))),
                                    cerr(
                                        L,
                                        ctx,
                                        path,
                                        "Expression references ",
                                        field_ref_debug(v),
                                        " but this field isn't available here (available fields: [",
                                        L.join(e.v("quoted"), ", "),
                                        "])",
                                    ),
                                    L.ret(empty_built(L)),
                                ),
                                e.let("found_list", L.new_list("type")),
                                collect(scope),
                                L.if_(
                                    L.eq(L.len_(e.v("found_list")), L.int_(0)),
                                    e.mb.labeled(
                                        "os2",
                                        outer_rev(
                                            "osc2",
                                            collect(e.v("osc2")),
                                            L.if_(L.lt(L.int_(0), L.len_(e.v("found_list"))), e.mb.return_label("os2")),
                                        ),
                                    ),
                                ),
                                L.if_(
                                    L.lt(L.int_(1), L.len_(e.v("found_list"))),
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
                                    L.eq(L.len_(e.v("found_list")), L.int_(0)),
                                    cerr(L, ctx, path, "Field ", quoted(L, fid), " not found in any table"),
                                    L.ret(empty_built(L)),
                                ),
                                L.get(e.v("found_list"), L.int_(0)),
                            ),
                        ),
                    ],
                ),
            ),
            e.let("out", tok(L)),
            L.ifel(
                L.eq(tbl, L.s("")),
                [tid(L, e.v("out"), fid)],
                [
                    e.let("aliases", L.g(ctx, "table_aliases")),
                    e.let("aliased", e.call_m(e.v("aliases"), "has", tbl)),
                    e.let("real_table", L.cond(e.v("aliased"), e.call_m(e.v("aliases"), "get", tbl), tbl)),
                    L.ifel(
                        e.call_m(L.g(ctx, "tables"), "has", e.v("real_table")),
                        [
                            e.let("info", e.call_m(L.g(ctx, "tables"), "get", e.v("real_table"))),
                            tid(L, e.v("out"), L.cond(e.v("aliased"), tbl, L.g(e.v("info"), "sql_name"))),
                            ts(L, e.v("out"), "."),
                            tid(
                                L,
                                e.v("out"),
                                L.match(
                                    L.call("table_info_field", e.tup(e.v("info"), fid)),
                                    "fi",
                                    [("some", e.fld(e.v("fi"), "sql_name")), ("none", fid)],
                                ),
                            ),
                        ],
                        [tid(L, e.v("out"), tbl), ts(L, e.v("out"), "."), tid(L, e.v("out"), fid)],
                    ),
                ],
            ),
            ret_tokens(L.new_list("bt", L.mk("bt", p("binding", e.v("name")), p("type", e.v("t")))), e.v("out")),
        )

    def wrapped_sql(x, b):
        """`b`'s SQL, parenthesized when the source `x` is a binary operation."""
        return L.cond(
            L.is_tag(L.g(x, "view"), ["bin_op", "bin_op_chain"]),
            L.cat("( ", e.fld(b, "sql"), " )"),
            e.fld(b, "sql"),
        )

    def chain_case():
        v = e.v("v")
        op = e.fld(v, "op")
        return e.seq(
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
            e.let("token", L.match(op, "_", [(t, L.s(t)) for t in ["and", "or", "xor"]], L.s(""))),
            *chain_body(L, ctx, path, scope, v, simple, wrapped_sql),
        )

    def prefix_case():
        v = e.v("v")
        op = e.fld(v, "op")
        negated = {"any_int": "i32", "f32": "f64"}
        for t in ["bool", "i8", "i16", "i32", "u8", "u16", "u32", "u64"]:
            negated[t] = "i64"

        def numeric_check(what):
            return L.if_(
                L.and_(
                    L.not_(L.is_some(L.call("numeric_class", prim(L, e.v("x"))))),
                    L.not_(L.is_tag(prim(L, e.v("x")), ["any_null"])),
                ),
                cerr(L, ctx, path, what, pdebug(L, e.v("x"))),
            )

        return e.seq(
            e.let("out", tok(L)),
            sub("rb", e.fld(v, "right"), "Prefix op"),
            e.let("rt", e.fld(e.v("rb"), "type")),
            L.cell("res_t", e.v("rt")),
            e.match_of(
                op,
                "_",
                None,
                (
                    "not",
                    e.seq(
                        L.call("check_bool", e.tup(ctx, path, e.v("rt"))),
                        L.cset(
                            "res_t",
                            map_bt(L, e.v("rt"), lambda x: bt_retype(L, x, with_prim(L, e.fld(x, "type"), "bool"))),
                        ),
                    ),
                ),
                (
                    "bitwise_not",
                    e.seq(
                        e.let("nt", L.new_list("bt")),
                        L.each(
                            e.v("rt"),
                            "xb",
                            e.let("x", e.fld(e.v("xb"), "type")),
                            numeric_check("`~` needs a number, but got "),
                            L.push(e.v("nt"), bt_retype(L, e.v("xb"), with_prim(L, e.v("x"), "u64"))),
                        ),
                        L.cset("res_t", e.v("nt")),
                    ),
                ),
                (
                    "minus",
                    e.seq(
                        e.let("nt", L.new_list("bt")),
                        L.each(
                            e.v("rt"),
                            "xb",
                            e.let("x", e.fld(e.v("xb"), "type")),
                            numeric_check("Negation needs a number, but got "),
                            L.push(
                                e.v("nt"),
                                bt_retype(
                                    L,
                                    e.v("xb"),
                                    L.match(
                                        prim(L, e.v("x")),
                                        "_",
                                        [(t, with_prim(L, e.v("x"), n)) for t, n in negated.items()],
                                        e.v("x"),
                                    ),
                                ),
                            ),
                        ),
                        L.cset("res_t", e.v("nt")),
                    ),
                ),
            ),
            ts(L, e.v("out"), L.match(op, "_", [(t, L.s(tk)) for t, tk in PREFIX_OPS])),
            ts(L, e.v("out"), wrapped_sql(e.fld(v, "right"), e.v("rb"))),
            ret_tokens(L.cv("res_t"), e.v("out")),
        )

    def call_case():
        v = e.v("v")
        return e.seq(
            e.let("out", tok(L)),
            ts(L, e.v("out"), L.cat(e.fld(v, "func"), "(")),
            L.if_(e.fld(v, "distinct"), ts(L, e.v("out"), "distinct")),
            e.let(
                "date_fn",
                L.or_(*[L.eq(e.fld(v, "func"), L.s(f)) for f in ["date_add", "date_sub", "adddate", "subdate"]]),
            ),
            e.let("arg_types", L.new_list(("list", "bt"))),
            L.cell("i", L.int_(0)),
            L.each(
                e.fld(v, "args"),
                "ca",
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, e.v("out"), ",")),
                L.if_(
                    L.and_(L.eq(L.cv("i"), L.int_(1)), e.v("date_fn")),
                    L.m(ctx, "set_parent", L.var("parent", "interval")),
                ),
                e.let("cb", build(ctx, pp(L, path, "Call arg ", L.to_s(L.cv("i"))), scope, e.v("ca"))),
                ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
                L.push(e.v("arg_types"), e.fld(e.v("cb"), "type")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            ts(L, e.v("out"), ")"),
            ret_tokens(
                e.call(
                    e.fld(L.TL("compute_type"), "compute"),
                    e.tup(e.fld(v, "compute_type"), ctx, path, e.v("arg_types")),
                ),
                e.v("out"),
            ),
        )

    def window_case():
        v = e.v("v")
        return e.seq(
            e.let("out", tok(L)),
            sub("wb", e.fld(v, "expr"), "Window expr"),
            ts(L, e.v("out"), e.fld(e.v("wb"), "sql")),
            ts(L, e.v("out"), "over"),
            e.match_of(
                e.fld(v, "over"),
                "ov",
                None,
                ("named", tid(L, e.v("out"), e.v("ov"))),
                (
                    "spec",
                    e.seq(
                        ts(L, e.v("out"), "("),
                        ts(
                            L,
                            e.v("out"),
                            L.call("window_spec_build", e.tup(ctx, pp(L, path, "Over"), scope, e.v("ov"))),
                        ),
                        ts(L, e.v("out"), ")"),
                    ),
                ),
            ),
            ret_tokens(e.fld(e.v("wb"), "type"), e.v("out")),
        )

    def subselect(seg):
        return [
            L.m(ctx, "push_outer", L.call("scope_clone", scope)),
            e.let("sb", L.call("select_build", e.tup(e.v("v"), ctx, pp(L, path, seg), L.var("res_count", "many")))),
            L.m(ctx, "pop_outer"),
        ]

    def select_case():
        return e.seq(
            e.let("out", tok(L)),
            ts(L, e.v("out"), "("),
            e.let("in_set_op", L.is_tag(e.v("parent"), ["in_list"])),
            *subselect("Subselect"),
            ts(L, e.v("out"), e.fld(e.v("sb"), "sql")),
            ts(L, e.v("out"), ")"),
            ret_tokens(
                L.cond(
                    e.v("in_set_op"),
                    e.fld(e.v("sb"), "type"),
                    map_bt(
                        L, e.fld(e.v("sb"), "type"), lambda x: bt_retype(L, x, with_opt(L, e.fld(x, "type"), L.true()))
                    ),
                ),
                e.v("out"),
            ),
        )

    def exists_case():
        return e.seq(
            e.let("out", tok(L)),
            ts(L, e.v("out"), "exists ("),
            *subselect("Exists"),
            ts(L, e.v("out"), e.fld(e.v("sb"), "sql")),
            ts(L, e.v("out"), ")"),
            ret_tokens(one_bt(L, simple(L, "bool")), e.v("out")),
        )

    temporal_dt = [t for t in PRIMS if TEMPORAL.get(t) in ("datetime", "time")]
    temporal_any = [t for t in PRIMS if t in TEMPORAL]

    def cast_case():
        v = e.v("v")
        ct = e.fld(v, "type")
        return e.seq(
            e.let("out", tok(L)),
            sub("cb", e.fld(v, "e"), "Cast"),
            e.let(
                "max_args",
                L.cond(
                    L.is_tag(prim(L, ct), ["any_decimal", "decimal"]),
                    L.int_(2),
                    L.cond(L.is_tag(prim(L, ct), ["string", "bytes"] + temporal_dt), L.int_(1), L.int_(0)),
                ),
            ),
            L.if_(
                L.lt(e.v("max_args"), L.len_(e.fld(v, "type_args"))),
                cerr(
                    L,
                    ctx,
                    path,
                    "Cast to ",
                    pdebug(L, ct),
                    " takes at most ",
                    L.to_s(e.v("max_args")),
                    " arguments but got ",
                    L.to_s(L.len_(e.fld(v, "type_args"))),
                ),
            ),
            L.if_(
                L.and_(
                    L.is_tag(prim(L, ct), ["any_decimal", "decimal"]), L.eq(L.len_(e.fld(v, "type_args")), L.int_(0))
                ),
                cerr(
                    L,
                    ctx,
                    path,
                    "Cast to decimal needs a precision (and usually a scale), since MariaDB's default `decimal(10,0)` "
                    "rounds to an integer",
                ),
            ),
            e.let(
                "got",
                L.call("assert_scalar", e.tup(L.m(ctx, "errs"), pp(L, path, "Cast"), e.fld(e.v("cb"), "type"))),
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
            ts(L, e.v("out"), "cast("),
            ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
            ts(L, e.v("out"), "as"),
            ts(L, e.v("out"), L.call("to_sql_cast_type", prim(L, ct))),
            L.if_(
                L.lt(L.int_(0), L.len_(e.fld(v, "type_args"))),
                ts(L, e.v("out"), "("),
                L.cell("ai", L.int_(0)),
                L.each(
                    e.fld(v, "type_args"),
                    "ta",
                    L.if_(L.lt(L.int_(0), L.cv("ai")), ts(L, e.v("out"), ",")),
                    ts(L, e.v("out"), L.to_s(e.v("ta"))),
                    L.cset("ai", L.add(L.cv("ai"), L.int_(1))),
                ),
                ts(L, e.v("out"), ")"),
            ),
            ts(L, e.v("out"), ")"),
            ret_tokens(
                one_bt(
                    L,
                    with_opt(
                        L,
                        ct,
                        L.or_(
                            e.fld(ct, "opt"),
                            L.match(e.v("got"), "g", [("some", e.fld(e.v("g"), "opt")), ("none", L.false())]),
                            L.is_tag(prim(L, ct), temporal_any),
                        ),
                    ),
                ),
                e.v("out"),
            ),
        )

    L.order_list_into = partial(order_list, L, ctx, path, scope)

    def group_concat_case():
        v = e.v("v")
        return e.seq(
            e.let("out", tok(L)),
            ts(L, e.v("out"), "group_concat("),
            L.cell("binary", L.false()),
            L.if_(e.fld(v, "distinct"), ts(L, e.v("out"), "distinct")),
            L.cell("i", L.int_(0)),
            L.each(
                e.fld(v, "args"),
                "ga",
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, e.v("out"), ",")),
                e.let("gpath", pp(L, path, "Arg ", L.to_s(L.cv("i")))),
                e.let("gb", build(ctx, e.v("gpath"), scope, e.v("ga"))),
                e.match_of(
                    L.call("assert_scalar", e.tup(L.m(ctx, "errs"), e.v("gpath"), e.fld(e.v("gb"), "type"))),
                    "gt",
                    None,
                    ("some", L.cset("binary", L.or_(L.cv("binary"), L.is_tag(prim(L, e.v("gt")), ["bytes"])))),
                    ("none", e.seq()),
                ),
                ts(L, e.v("out"), e.fld(e.v("gb"), "sql")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(e.fld(v, "order_by"))),
                ts(L, e.v("out"), "order by"),
                order_list(L, ctx, path, scope, e.v("out"), e.fld(v, "order_by"), "Order by "),
            ),
            e.match_of(
                e.fld(v, "separator"),
                "sep",
                e.seq(),
                (
                    "some",
                    L.ifel(
                        L.call("str_has_byte", e.tup(e.v("sep"), L.int_(ord("\\")))),
                        [
                            ts(L, e.v("out"), "separator"),
                            ts(L, e.v("out"), L.cat("x'", L.call("str_hex", e.v("sep")), "'")),
                        ],
                        [
                            e.let(
                                "sb",
                                build(ctx, pp(L, path, "Separator"), scope, mkexpr(L, "lit_string", e.v("sep"))),
                            ),
                            ts(L, e.v("out"), "separator"),
                            ts(L, e.v("out"), e.fld(e.v("sb"), "sql")),
                        ],
                    ),
                ),
            ),
            e.match_of(
                e.fld(v, "limit"),
                "lim",
                e.seq(),
                (
                    "some",
                    e.seq(
                        e.let("lpath", pp(L, path, "Limit")),
                        L.call("check_limit_arg", e.tup(ctx, e.v("lpath"), e.v("lim"))),
                        e.let("lb", build(ctx, e.v("lpath"), scope, e.v("lim"))),
                        L.call("check_limit_type", e.tup(ctx, e.v("lpath"), e.fld(e.v("lb"), "type"))),
                        ts(L, e.v("out"), "limit"),
                        ts(L, e.v("out"), e.fld(e.v("lb"), "sql")),
                    ),
                ),
            ),
            ts(L, e.v("out"), ")"),
            ret_tokens(
                one_bt(
                    L,
                    simple_of(
                        L, L.cond(L.cv("binary"), L.var("type_prim", "bytes"), L.var("type_prim", "string")), L.true()
                    ),
                ),
                e.v("out"),
            ),
        )

    def extract_case():
        v = e.v("v")
        return e.seq(
            e.let("out", tok(L)),
            sub("xb", e.fld(v, "e"), "Extract"),
            ts(L, e.v("out"), "extract("),
            ts(L, e.v("out"), e.fld(v, "unit")),
            ts(L, e.v("out"), "from"),
            ts(L, e.v("out"), e.fld(e.v("xb"), "sql")),
            ts(L, e.v("out"), ")"),
            ret_tokens(one_bt(L, simple(L, "i64", any_opt(L, e.fld(e.v("xb"), "type")))), e.v("out")),
        )

    def interval_case():
        v = e.v("v")
        return e.seq(
            L.if_(
                L.not_(L.is_tag(e.v("parent"), ["interval"])),
                cerr(
                    L,
                    ctx,
                    path,
                    "MariaDB only allows `interval` as the second argument of `date_add`-style functions, or added to "
                    "or subtracted from a date (`x + interval ...`, `interval ... + x`, `x - interval ...`)",
                ),
            ),
            e.let("out", tok(L)),
            sub("ib", e.fld(v, "value"), "Interval"),
            ts(L, e.v("out"), "interval"),
            ts(L, e.v("out"), e.fld(e.v("ib"), "sql")),
            ts(L, e.v("out"), e.fld(v, "unit")),
            ret_tokens(one_bt(L, simple(L, "any_null", any_opt(L, e.fld(e.v("ib"), "type")))), e.v("out")),
        )

    def trim_case():
        v = e.v("v")
        return e.seq(
            e.let("out", tok(L)),
            ts(L, e.v("out"), "trim("),
            L.cell("topt", L.false()),
            e.match_of(
                e.fld(v, "where"),
                "tw",
                e.seq(),
                ("some", ts(L, e.v("out"), L.match(e.v("tw"), "_", [(t, L.s(t)) for t in TRIM_WHERES]))),
            ),
            e.match_of(
                e.fld(v, "what"),
                "what",
                e.seq(),
                (
                    "some",
                    e.seq(
                        sub("wb", e.v("what"), "Trim characters"),
                        L.cset("topt", L.or_(L.cv("topt"), any_opt(L, e.fld(e.v("wb"), "type")))),
                        ts(L, e.v("out"), e.fld(e.v("wb"), "sql")),
                    ),
                ),
            ),
            L.if_(L.or_(L.is_some(e.fld(v, "where")), L.is_some(e.fld(v, "what"))), ts(L, e.v("out"), "from")),
            sub("tb", e.fld(v, "e"), "Trim"),
            L.cset("topt", L.or_(L.cv("topt"), any_opt(L, e.fld(e.v("tb"), "type")))),
            L.cell("tbin", L.false()),
            L.each(
                e.fld(e.v("tb"), "type"),
                "x",
                L.if_(L.is_tag(prim(L, e.fld(e.v("x"), "type")), ["bytes"]), L.cset("tbin", L.true())),
            ),
            ts(L, e.v("out"), e.fld(e.v("tb"), "sql")),
            ts(L, e.v("out"), ")"),
            ret_tokens(
                one_bt(
                    L,
                    simple_of(
                        L,
                        L.cond(L.cv("tbin"), L.var("type_prim", "bytes"), L.var("type_prim", "string")),
                        L.cv("topt"),
                    ),
                ),
                e.v("out"),
            ),
        )

    def collate_case():
        v = e.v("v")
        return e.seq(
            e.let("out", tok(L)),
            sub("cb", e.fld(v, "e"), "Collate"),
            ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
            ts(L, e.v("out"), "collate"),
            tid(L, e.v("out"), e.fld(v, "collation")),
            ret_tokens(e.fld(e.v("cb"), "type"), e.v("out")),
        )

    def like_case():
        v = e.v("v")

        def check_str(bt_list, seg):
            return e.match_of(
                L.call("assert_scalar", e.tup(L.m(ctx, "errs"), pp(L, path, seg), bt_list)),
                "gt",
                None,
                (
                    "some",
                    L.if_(
                        L.not_(L.is_tag(prim(L, e.v("gt")), ["string", "bytes", "any_null"])),
                        cerr(L, ctx, pp(L, path, seg), "Expected a string or bytes but got ", pdebug(L, e.v("gt"))),
                    ),
                ),
                ("none", e.seq()),
            )

        return e.seq(
            e.let("out", tok(L)),
            sub("lx", e.fld(v, "expr"), "Like expr"),
            sub("lp", e.fld(v, "pattern"), "Like pattern"),
            check_str(e.fld(e.v("lx"), "type"), "Like expr"),
            check_str(e.fld(e.v("lp"), "type"), "Like pattern"),
            L.cell("aopt", any_opt(L, e.fld(e.v("lx"), "type"), e.fld(e.v("lp"), "type"))),
            ts(L, e.v("out"), e.fld(e.v("lx"), "sql")),
            ts(L, e.v("out"), L.cond(e.fld(v, "negated"), L.s("not like"), L.s("like"))),
            ts(L, e.v("out"), e.fld(e.v("lp"), "sql")),
            e.match_of(
                e.fld(v, "escape"),
                "esc",
                e.seq(),
                (
                    "some",
                    e.seq(
                        e.let("epath", pp(L, path, "Like escape")),
                        e.let("le", build(ctx, e.v("epath"), scope, e.v("esc"))),
                        e.match_of(
                            L.call("assert_scalar", e.tup(L.m(ctx, "errs"), e.v("epath"), e.fld(e.v("le"), "type"))),
                            "et",
                            None,
                            (
                                "some",
                                L.drop(
                                    L.call(
                                        "check_general_same_type",
                                        e.tup(ctx, e.v("epath"), e.v("et"), simple(L, "string")),
                                    )
                                ),
                            ),
                            ("none", e.seq()),
                        ),
                        L.cset("aopt", L.or_(L.cv("aopt"), any_opt(L, e.fld(e.v("le"), "type")))),
                        ts(L, e.v("out"), "escape"),
                        ts(L, e.v("out"), e.fld(e.v("le"), "sql")),
                    ),
                ),
            ),
            ret_tokens(one_bt(L, simple(L, "bool", L.cv("aopt"))), e.v("out")),
        )

    def case_case():
        v = e.v("v")

        def merge(seg_path, b):
            return L.cset(
                "res_type",
                L.some(
                    ("list", "bt"),
                    L.match(
                        L.cv("res_type"),
                        "prt",
                        [
                            ("some", L.call("check_general_same", e.tup(ctx, seg_path, e.v("prt"), e.fld(b, "type")))),
                            ("none", e.fld(b, "type")),
                        ],
                    ),
                ),
            )

        return e.seq(
            e.let("out", tok(L)),
            ts(L, e.v("out"), "case"),
            e.let(
                "op_type",
                L.match(
                    e.fld(v, "operand"),
                    "opnd",
                    [
                        (
                            "some",
                            L.val(
                                e.let("ob", build(ctx, pp(L, path, "Case operand"), scope, e.v("opnd"))),
                                ts(L, e.v("out"), e.fld(e.v("ob"), "sql")),
                                L.some(("list", "bt"), e.fld(e.v("ob"), "type")),
                            ),
                        ),
                        ("none", L.none(("list", "bt"))),
                    ],
                ),
            ),
            L.cell("res_type", L.none(("list", "bt"))),
            L.cell("i", L.int_(0)),
            L.each(
                e.fld(v, "conditions"),
                "br",
                ts(L, e.v("out"), "when"),
                e.let("cpath", pp(L, path, "Case condition ", L.to_s(L.cv("i")))),
                e.let("cb", build(ctx, e.v("cpath"), scope, e.fld(e.v("br"), "cond"))),
                e.match_of(
                    e.v("op_type"),
                    "opt_t",
                    None,
                    (
                        "some",
                        L.drop(
                            L.call(
                                "check_general_same", e.tup(ctx, e.v("cpath"), e.v("opt_t"), e.fld(e.v("cb"), "type"))
                            )
                        ),
                    ),
                    ("none", L.call("check_bool", e.tup(ctx, e.v("cpath"), e.fld(e.v("cb"), "type")))),
                ),
                ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
                ts(L, e.v("out"), "then"),
                e.let("rpath", pp(L, path, "Case result ", L.to_s(L.cv("i")))),
                e.let("rb", build(ctx, e.v("rpath"), scope, e.fld(e.v("br"), "res"))),
                merge(e.v("rpath"), e.v("rb")),
                ts(L, e.v("out"), e.fld(e.v("rb"), "sql")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            e.match_of(
                e.fld(v, "else_"),
                "els",
                e.match_of(
                    L.cv("res_type"),
                    "prt",
                    e.seq(),
                    (
                        "some",
                        L.cset(
                            "res_type",
                            L.some(
                                ("list", "bt"),
                                map_bt(
                                    L, e.v("prt"), lambda x: bt_retype(L, x, with_opt(L, e.fld(x, "type"), L.true()))
                                ),
                            ),
                        ),
                    ),
                ),
                (
                    "some",
                    e.seq(
                        ts(L, e.v("out"), "else"),
                        e.let("epath", pp(L, path, "Case else")),
                        e.let("eb", build(ctx, e.v("epath"), scope, e.v("els"))),
                        merge(e.v("epath"), e.v("eb")),
                        ts(L, e.v("out"), e.fld(e.v("eb"), "sql")),
                    ),
                ),
            ),
            ts(L, e.v("out"), "end"),
            e.match_of(
                L.cv("res_type"),
                "rt",
                None,
                ("some", ret_tokens(e.v("rt"), e.v("out"))),
                (
                    "none",
                    e.seq(
                        cerr(L, ctx, path, "Case must have at least one branch"),
                        ret_tokens(L.new_list("bt"), e.v("out")),
                    ),
                ),
            ),
        )

    def paren_case():
        return e.seq(
            e.let("out", tok(L)),
            sub("pb", e.v("v"), "Paren"),
            ts(L, e.v("out"), "("),
            ts(L, e.v("out"), e.fld(e.v("pb"), "sql")),
            ts(L, e.v("out"), ")"),
            ret_tokens(e.fld(e.v("pb"), "type"), e.v("out")),
        )

    def expr_build():
        v = e.v("v")
        return [
            e.let("parent", L.g(ctx, "expr_parent")),
            L.m(ctx, "set_parent", L.var("parent", "other")),
            L.match(
                L.g(L.a(3), "view"),
                "v",
                [
                    ("lit_array", lit_array_case()),
                    (
                        "lit_null",
                        L.ret(built(L, one_bt(L, L.mk("type", p("opt", L.true()), p("type", v))), L.s("null"))),
                    ),
                    *[(tag, lit_case(tag)) for tag, _ in LITS],
                    ("param", param_case()),
                    ("param_list", param_list_case()),
                    ("field", field_case()),
                    (
                        "bin_op",
                        L.ret(L.call("bin_op_build", e.tup(ctx, path, scope, v))),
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
                        e.seq(e.let("out", tok(L)), ts(L, e.v("out"), "*"), ret_tokens(L.new_list("bt"), e.v("out"))),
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
            e.let("out", L.new_list("str")),
            L.each(
                e.v("arg"),
                "x",
                L.push(e.v("out"), e.v("x")),
                L.cell("j", L.sub(L.len_(e.v("out")), L.int_(1))),
                e.mb.labeled(
                    "ins",
                    e.mb.loop(
                        e.seq(
                            L.if_(L.not_(L.lt(L.int_(0), L.cv("j"))), e.mb.return_label("ins")),
                            e.let("prev", L.get(e.v("out"), L.sub(L.cv("j"), L.int_(1)))),
                            L.if_(L.not_(L.call("str_lt", e.tup(e.v("x"), e.v("prev")))), e.mb.return_label("ins")),
                            L.lset(e.v("out"), L.cv("j"), e.v("prev")),
                            L.lset(e.v("out"), L.sub(L.cv("j"), L.int_(1)), e.v("x")),
                            L.cset("j", L.sub(L.cv("j"), L.int_(1))),
                        )
                    ),
                ),
            ),
            L.ret(e.v("out")),
        ],
    )

    # `list_param_templates(types)`
    L.func(
        "list_param_templates",
        ("list", "type"),
        ("list", "str"),
        lambda: [
            e.let("out", L.new_list("str")),
            L.each(
                e.v("arg"),
                "t",
                L.push(
                    e.v("out"),
                    L.cond(L.is_tag(prim(L, e.v("t")), ["decimal"]), L.s("cast(? as decimal(65, 30))"), L.s("?")),
                ),
            ),
            L.ret(e.v("out")),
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
                e.call_m(L.g(L.a(0), "arg_index"), "has", L.a(2)),
                cerr(L, L.a(0), L.a(1), "Parameter ", L.a(2), " is used both as a list and as a single value"),
            ),
            L.if_(
                e.call_m(L.g(L.a(0), "list_index"), "has", L.a(2)),
                e.let(
                    "prev",
                    e.fld(
                        L.get(
                            L.g(L.a(0), "args"),
                            mb.as_(e.call_m(L.g(L.a(0), "list_index"), "get", L.a(2)), mb.types_int()),
                        ),
                        "types",
                    ),
                ),
                L.if_(
                    L.not_(L.call("types_eq", e.tup(L.a(3), e.v("prev")))),
                    cerr(
                        L,
                        L.a(0),
                        L.a(1),
                        "Parameter ",
                        L.a(2),
                        " specified with multiple types: ",
                        L.call("types_debug", L.a(3)),
                        ", ",
                        L.call("types_debug", e.v("prev")),
                    ),
                ),
                L.ret(L.true()),
            ),
            e.call_m(
                L.g(L.a(0), "list_index"),
                "put",
                e.tup(L.a(2), mb.as_(L.len_(L.g(L.a(0), "args")), L.TL("int_box"))),
            ),
            L.push(
                L.g(L.a(0), "args"),
                L.mk("arg_decl", p("name", L.a(2)), p("list", L.true()), p("types", L.a(3))),
            ),
            L.ret(L.true()),
        ],
    )


# ---- binary operators (`Expr::BinOp`)


def declare_bin_op(L):
    e, mb = L.e, L.mb
    ctx, path, scope = L.a(0), L.a(1), L.a(2)
    x = L.a(3)
    op = e.fld(x, "op")

    def build(pth, ex):
        return L.call("expr_build", e.tup(ctx, pth, scope, ex))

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
        lt_, rt_ = e.fld(e.v("lb"), "type"), e.fld(e.v("rb"), "type")
        return e.seq(
            e.let("token", L.cond(L.is_tag(op, ["in"]), L.s("in"), L.s("not in"))),
            L.m(ctx, "set_parent", L.var("parent", "comparison")),
            e.let("lb", build(pp(L, path, "Operand 0"), e.fld(x, "left"))),
            L.m(ctx, "set_parent", L.var("parent", "in_list")),
            e.let("rb", build(pp(L, path, "Operand 1"), e.fld(x, "right"))),
            L.ifel(
                L.and_(
                    L.is_tag(L.g(e.fld(x, "right"), "view"), ["param_list"]),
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
                            [L.drop(L.call("check_general_same", e.tup(ctx, path, lt_, rt_)))],
                            [
                                L.ifel(
                                    L.eq(mb.operator_mod(L.len_(rt_), L.len_(lt_)), L.int_(0)),
                                    [
                                        L.range_(
                                            mb.operator_div(L.len_(rt_), L.len_(lt_)),
                                            "si",
                                            e.let("subr", L.new_list("bt")),
                                            L.range_(
                                                L.len_(lt_),
                                                "sj",
                                                L.push(
                                                    e.v("subr"),
                                                    L.get(
                                                        rt_, L.add(mb.operator_mul(e.v("si"), L.len_(lt_)), e.v("sj"))
                                                    ),
                                                ),
                                            ),
                                            L.drop(
                                                L.call(
                                                    "check_general_same",
                                                    e.tup(
                                                        ctx,
                                                        pp(L, path, "Right set element ", L.to_s(e.v("si"))),
                                                        lt_,
                                                        e.v("subr"),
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
            e.let("out", tok(L)),
            ts(L, e.v("out"), e.fld(e.v("lb"), "sql")),
            ts(L, e.v("out"), e.v("token")),
            ts(L, e.v("out"), e.fld(e.v("rb"), "sql")),
            L.ret(bool_built(any_opt(L, lt_, rt_), e.v("out"))),
        )

    def wrapped(ex, b):
        return L.cond(
            L.is_tag(L.g(ex, "view"), ["bin_op", "bin_op_chain"]),
            L.cat("( ", e.fld(b, "sql"), " )"),
            e.fld(b, "sql"),
        )

    def bool_to_int(list_):
        return L.cond(
            L.is_tag(op, ARITH),
            map_bt(
                L,
                list_,
                lambda b: L.cond(
                    L.is_tag(prim(L, e.fld(b, "type")), ["bool"]),
                    bt_retype(L, b, with_prim(L, e.fld(b, "type"), "any_int")),
                    b,
                ),
            ),
            list_,
        )

    def set_t(value):
        return L.cset("t", value)

    def interval_rule():
        tt = e.v("tt")
        return e.match_of(
            L.call("assert_scalar", e.tup(L.m(ctx, "errs"), path, e.fld(e.v("side"), "types"))),
            "st",
            None,
            ("none", set_t(L.none("type"))),
            (
                "some",
                e.seq(
                    e.let("tt", with_opt(L, e.v("st"), L.true())),
                    e.match_of(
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
                                            L.is_tag(e.v("tk"), ["date"]),
                                            L.not_(L.call("date_unit", e.fld(e.v("side"), "unit"))),
                                        ),
                                        with_prim(L, tt, "any_datetime"),
                                        tt,
                                    ),
                                )
                            ),
                        ),
                        (
                            "none",
                            e.seq(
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
        lt1 = e.v("l1")
        rt1 = e.v("r1")
        cls = e.v("cls")
        int_type = L.cond(
            L.or_(L.is_tag(e.v("lc"), ["unsigned"]), L.is_tag(e.v("rc"), ["unsigned"])),
            L.var("type_prim", "u64"),
            L.var("type_prim", "i64"),
        )

        def by_class(signed, unsigned, decimal, float_):
            return L.match(
                cls, "_", [("signed", signed), ("unsigned", unsigned), ("decimal", decimal), ("float", float_)]
            )

        def res(prim_value, opt):
            return e.seq(set_t(L.some("type", simple_of(L, prim_value, opt))), e.mb.return_label("tc"))

        not_nonzero = L.or_(e.v("aopt1"), L.not_(L.call("nonzero_literal", e.fld(x, "right"))))
        dec, f64 = L.var("type_prim", "decimal"), L.var("type_prim", "f64")
        return e.seq(
            e.let("l1", e.fld(L.get(e.v("lt_"), L.int_(0)), "type")),
            e.let("r1", e.fld(L.get(e.v("rt_"), L.int_(0)), "type")),
            e.match_of(
                L.call("numeric_class", prim(L, lt1)),
                "lc",
                None,
                ("none", e.seq()),
                (
                    "some",
                    e.match_of(
                        L.call("numeric_class", prim(L, rt1)),
                        "rc",
                        None,
                        ("none", e.seq()),
                        (
                            "some",
                            e.seq(
                                e.match_of(
                                    e.fld(lt1, "type", "custom"),
                                    "lcu",
                                    e.seq(),
                                    (
                                        "some",
                                        e.match_of(
                                            e.fld(rt1, "type", "custom"),
                                            "rcu",
                                            e.seq(),
                                            (
                                                "some",
                                                L.if_(
                                                    L.not_(L.eq(e.v("lcu"), e.v("rcu"))),
                                                    cerr(
                                                        L,
                                                        ctx,
                                                        path,
                                                        "Operator arms custom types don't match: left has type ",
                                                        e.v("lcu"),
                                                        " and right has ",
                                                        e.v("rcu"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                e.let(
                                    "cls",
                                    L.cond(
                                        L.lt(L.call("numeric_rank", e.v("lc")), L.call("numeric_rank", e.v("rc"))),
                                        e.v("rc"),
                                        e.v("lc"),
                                    ),
                                ),
                                e.let("int_type", int_type),
                                e.let("aopt1", L.or_(e.fld(lt1, "opt"), e.fld(rt1, "opt"))),
                                e.match_of(
                                    op,
                                    "_",
                                    e.seq(),
                                    *[
                                        (t, res(by_class(e.v("int_type"), e.v("int_type"), dec, f64), e.v("aopt1")))
                                        for t in ["plus", "minus", "multiply"]
                                    ],
                                    ("divide", res(by_class(dec, dec, dec, f64), not_nonzero)),
                                    ("mod", res(by_class(e.v("int_type"), e.v("int_type"), dec, f64), not_nonzero)),
                                    (
                                        "int_divide",
                                        res(
                                            by_class(
                                                e.v("int_type"),
                                                L.var("type_prim", "u64"),
                                                e.v("int_type"),
                                                e.v("int_type"),
                                            ),
                                            not_nonzero,
                                        ),
                                    ),
                                    *[
                                        (t, res(L.var("type_prim", "u64"), e.v("aopt1")))
                                        for t in [
                                            "bitwise_and",
                                            "bitwise_or",
                                            "bitwise_xor",
                                            "bitwise_shift_left",
                                            "bitwise_shift_right",
                                        ]
                                    ],
                                    *[
                                        (t, res(L.var("type_prim", "bool"), e.v("aopt1")))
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
        return e.mb.labeled(
            lbl,
            e.seq(
                L.each(
                    list_,
                    "nx",
                    L.if_(
                        L.and_(
                            L.not_(L.is_some(L.call("numeric_class", prim(L, e.fld(e.v("nx"), "type"))))),
                            L.not_(L.is_tag(prim(L, e.fld(e.v("nx"), "type")), ["any_null"])),
                        ),
                        e.mb.return_to(lbl, L.true()),
                    ),
                ),
                e.mb.return_to(lbl, L.false()),
            ),
        )

    def other_branch():
        lt_, rt_ = e.v("lt_"), e.v("rt_")
        left, right = e.fld(x, "left"), e.fld(x, "right")
        return e.seq(
            e.let("token", L.match(op, "_", [(t, L.s(tk)) for t, tk in BINOP_TOKENS.items()], L.s(""))),
            e.let("tuple_cmp", L.is_tag(op, TUPLE_CMP)),
            e.let(
                "operand_parent",
                L.cond(
                    e.v("tuple_cmp"),
                    L.var("parent", "comparison"),
                    L.cond(L.is_tag(op, ["plus", "minus"]), L.var("parent", "interval"), L.var("parent", "other")),
                ),
            ),
            L.if_(L.not_(L.is_tag(op, ["minus"])), L.m(ctx, "set_parent", e.v("operand_parent"))),
            e.let("lb", build(pp(L, path, "Bin op left"), left)),
            L.m(ctx, "set_parent", e.v("operand_parent")),
            e.let("rb", build(pp(L, path, "Bin op right"), right)),
            e.let("lsql", wrapped(left, e.v("lb"))),
            e.let("rsql", wrapped(right, e.v("rb"))),
            e.let("lt_", bool_to_int(e.fld(e.v("lb"), "type"))),
            e.let("rt_", bool_to_int(e.fld(e.v("rb"), "type"))),
            e.let(
                "interval_side",
                L.match(
                    L.g(left, "view"),
                    "liv",
                    [
                        (
                            "interval",
                            L.some(
                                "interval_side",
                                L.mk("interval_side", p("types", rt_), p("unit", e.fld(e.v("liv"), "unit"))),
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
                                    L.mk("interval_side", p("types", lt_), p("unit", e.fld(e.v("riv"), "unit"))),
                                ),
                            )
                        ],
                        L.none("interval_side"),
                    ),
                ),
            ),
            L.cell("t", L.none("type")),
            e.mb.labeled(
                "tc",
                e.seq(
                    L.if_(
                        L.is_tag(op, ["plus", "minus"]),
                        e.match_of(
                            e.v("interval_side"),
                            "side",
                            e.seq(),
                            ("some", e.seq(interval_rule(), e.mb.return_label("tc"))),
                        ),
                    ),
                    L.if_(
                        L.is_tag(op, ["and", "or", "xor"]),
                        L.call("check_bool", e.tup(ctx, pp(L, path, "Bin op left"), lt_)),
                        L.call("check_bool", e.tup(ctx, pp(L, path, "Bin op right"), rt_)),
                        set_t(L.some("type", simple(L, "bool", any_opt(L, lt_, rt_)))),
                        e.mb.return_label("tc"),
                    ),
                    L.if_(
                        L.and_(
                            e.v("tuple_cmp"),
                            L.or_(L.lt(L.int_(1), L.len_(lt_)), L.lt(L.int_(1), L.len_(rt_))),
                        ),
                        L.if_(
                            L.and_(L.lt(L.int_(0), L.len_(lt_)), L.lt(L.int_(0), L.len_(rt_))),
                            L.ifel(
                                L.eq(L.len_(lt_), L.len_(rt_)),
                                [L.drop(L.call("check_general_same", e.tup(ctx, path, lt_, rt_)))],
                                [len_mismatch(lt_, rt_)],
                            ),
                        ),
                        e.mb.return_label("tc"),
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
                        e.mb.return_label("tc"),
                    ),
                    L.if_(
                        L.and_(L.eq(L.len_(lt_), L.int_(1)), L.eq(L.len_(rt_), L.int_(1))),
                        numeric_rule(),
                    ),
                    set_t(L.call("check_same", e.tup(L.m(ctx, "errs"), path, lt_, rt_))),
                ),
            ),
            e.let("out", tok(L)),
            ts(L, e.v("out"), e.v("lsql")),
            ts(L, e.v("out"), e.v("token")),
            ts(L, e.v("out"), e.v("rsql")),
            e.let("aopt", any_opt(L, lt_, rt_)),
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
            e.let(
                "res_t",
                L.match(
                    op,
                    "_",
                    [
                        *[(t, simple(L, "bool")) for t in ["is", "is_not", "null_safe_equals"]],
                        *[
                            (t, simple(L, "bool", e.v("aopt")))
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
                    L.match(L.cv("t"), "tt", [("some", e.v("tt")), ("none", simple(L, "i32"))]),
                ),
            ),
            L.ret(built(L, one_bt(L, e.v("res_t")), text(L, e.v("out")))),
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
    e = L.e
    ctx, path, scope = L.a(0), L.a(1), L.a(2)

    def build(pth, ex):
        return L.call("expr_build", e.tup(ctx, pth, scope, ex))

    def window_spec_build():
        sp = L.a(3)
        return [
            e.let("out", tok(L)),
            e.match_of(e.fld(sp, "base"), "base", e.seq(), ("some", tid(L, e.v("out"), e.v("base")))),
            L.cell("first", L.not_(L.is_some(e.fld(sp, "base")))),
            *window_spec_body(L, ctx, path, scope, sp, L.order_list_into),
            L.ret(text(L, e.v("out"))),
        ]

    L.func("window_spec_build", ("tup", "qctx", ("list", "str"), "scope", "window_spec"), "str", window_spec_build)

    def frame_bound_build():
        def bounded(word):
            return L.val(
                e.let("fo", tok(L)),
                ts(L, e.v("fo"), e.fld(build(path, e.v("fb")), "sql")),
                ts(L, e.v("fo"), word),
                text(L, e.v("fo")),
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
            e.let("out", tok(L)),
            ts(L, e.v("out"), L.match(e.fld(fr, "type"), "_", [(t, L.s(t)) for t in FRAME_TYPES])),
            e.match_of(
                e.fld(fr, "end"),
                "fe",
                None,
                (
                    "some",
                    e.seq(
                        ts(L, e.v("out"), "between"),
                        ts(
                            L,
                            e.v("out"),
                            L.call("frame_bound_build", e.tup(ctx, pp(L, path, "Start"), scope, e.fld(fr, "start"))),
                        ),
                        ts(L, e.v("out"), "and"),
                        ts(
                            L, e.v("out"), L.call("frame_bound_build", e.tup(ctx, pp(L, path, "End"), scope, e.v("fe")))
                        ),
                    ),
                ),
                (
                    "none",
                    ts(
                        L,
                        e.v("out"),
                        L.call("frame_bound_build", e.tup(ctx, pp(L, path, "Start"), scope, e.fld(fr, "start"))),
                    ),
                ),
            ),
            L.ret(text(L, e.v("out"))),
        ]

    L.func("window_frame_build", ("tup", "qctx", ("list", "str"), "scope", "window_frame"), "str", window_frame_build)


# ---- constructors


def declare_constructors(L):
    e = L.e

    def ret(tag, payload=None):
        return lambda: [L.ret(mkexpr(L, tag, payload))]

    for tag, spec in LITS:
        L.func(tag, spec, "expr", ret(tag, e.v("arg")))
    L.func("lit_null", "type_simple", "expr", ret("lit_null", e.v("arg")))
    L.func("lit_array", ("list", "expr"), "expr", ret("lit_array", e.v("arg")))
    L.func("e_paren", "expr", "expr", ret("paren", e.v("arg")))
    L.func("e_star", "()", "expr", ret("star"))
    L.func("e_param", ("tup", "str", "type"), "expr", ret("param", L.mk("param", p("name", L.a(0)), p("type", L.a(1)))))
    L.func(
        "e_param_list",
        ("tup", "str", ("list", "type")),
        "expr",
        ret("param_list", L.mk("param_list", p("name", L.a(0)), p("types", L.a(1)))),
    )
    L.func(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            L.ret(
                L.mk(
                    "field_ref",
                    p("field_id", L.g(e.v("arg"), "id")),
                    p("table_id", L.g(L.g(e.v("arg"), "table"), "id")),
                )
            )
        ],
    )
    L.func("e_field", "field", "expr", ret("field", L.call("field_to_ref", e.v("arg"))))
    # `(table_id, field_id)`
    L.func(
        "e_field_ref",
        ("tup", "str", "str"),
        "expr",
        ret("field", L.mk("field_ref", p("field_id", L.a(1)), p("table_id", L.a(0)))),
    )
    L.func(
        "e_bin_op",
        ("tup", "expr", "binop", "expr"),
        "expr",
        ret("bin_op", L.mk("e_bin_op", p("left", L.a(0)), p("op", L.a(1)), p("right", L.a(2)))),
    )
    L.func(
        "e_bin_op_chain",
        ("tup", "binop", ("list", "expr")),
        "expr",
        ret("bin_op_chain", L.mk("e_bin_op_chain", p("op", L.a(0)), p("exprs", L.a(1)))),
    )
    L.func(
        "e_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        ret("prefix_op", L.mk("e_prefix_op", p("op", L.a(0)), p("right", L.a(1)))),
    )
    L.func(
        "e_between",
        ("tup", "expr", "bool", "expr", "expr"),
        "expr",
        ret("between", L.mk("e_between", p("e", L.a(0)), p("negated", L.a(1)), p("low", L.a(2)), p("high", L.a(3)))),
    )
    # `(func, args, compute_type, distinct)`
    L.func(
        "e_call",
        ("tup", "str", ("list", "expr"), "compute_type", "bool"),
        "expr",
        ret(
            "call",
            L.mk("e_call", p("func", L.a(0)), p("args", L.a(1)), p("compute_type", L.a(2)), p("distinct", L.a(3))),
        ),
    )
    L.func(
        "e_case",
        ("tup", ("opt", "expr"), ("list", ("tup", "expr", "expr")), ("opt", "expr")),
        "expr",
        lambda: [
            e.let("conds", L.new_list("case_branch")),
            L.each(
                L.a(1),
                "c",
                L.push(e.v("conds"), L.mk("case_branch", p("cond", L.at(e.v("c"), 0)), p("res", L.at(e.v("c"), 1)))),
            ),
            L.ret(
                mkexpr(
                    L, "case", L.mk("e_case", p("operand", L.a(0)), p("conditions", e.v("conds")), p("else_", L.a(2)))
                )
            ),
        ],
    )
    L.func(
        "e_cast",
        ("tup", "expr", "type", ("list", "uint")),
        "expr",
        ret("cast", L.mk("e_cast", p("e", L.a(0)), p("type", L.a(1)), p("type_args", L.a(2)))),
    )
    L.func(
        "e_collate",
        ("tup", "expr", "str"),
        "expr",
        ret("collate", L.mk("e_collate", p("e", L.a(0)), p("collation", L.a(1)))),
    )
    L.func("e_exists", "select", "expr", ret("exists", e.v("arg")))
    L.func("e_select", "select", "expr", ret("select", e.v("arg")))
    # `(unit, expr)`
    L.func(
        "e_extract",
        ("tup", "str", "expr"),
        "expr",
        ret("extract", L.mk("e_extract", p("unit", L.a(0)), p("e", L.a(1)))),
    )
    # `(value, unit)`
    L.func(
        "e_interval",
        ("tup", "expr", "str"),
        "expr",
        ret("interval", L.mk("e_interval", p("value", L.a(0)), p("unit", L.a(1)))),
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
                        p("distinct", L.a(0)),
                        p("args", L.a(1)),
                        p("order_by", L.call("order_bys", L.a(2))),
                        p("separator", L.a(3)),
                        p("limit", L.a(4)),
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
            L.mk("e_like", p("expr", L.a(0)), p("negated", L.a(1)), p("pattern", L.a(2)), p("escape", L.a(3))),
        ),
    )
    # `(where_, what, expr)`
    L.func(
        "e_trim",
        ("tup", ("opt", "trim_where"), ("opt", "expr"), "expr"),
        "expr",
        ret("trim", L.mk("e_trim", p("where", L.a(0)), p("what", L.a(1)), p("e", L.a(2)))),
    )
    L.func(
        "e_window",
        ("tup", "expr", "window_over"),
        "expr",
        ret("window", L.mk("e_window", p("expr", L.a(0)), p("over", L.a(1)))),
    )
    L.func("window_over_named", "str", "window_over", lambda: [L.ret(L.var("window_over", "named", e.v("arg")))])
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
                        p("base", L.a(0)),
                        p("partition_by", L.a(1)),
                        p("order_by", L.call("order_bys", L.a(2))),
                        p("frame", L.a(3)),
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
                    p("base", L.a(0)),
                    p("partition_by", L.a(1)),
                    p("order_by", L.call("order_bys", L.a(2))),
                    p("frame", L.a(3)),
                )
            )
        ],
    )
    # `(type, start, end)`
    L.func(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound")),
        "window_frame",
        lambda: [L.ret(L.mk("window_frame", p("end", L.a(2)), p("start", L.a(1)), p("type", L.a(0))))],
    )
    L.func(
        "order_bys",
        ("list", ("tup", "expr", "order")),
        ("list", "order_by"),
        lambda: [
            e.let("out", L.new_list("order_by")),
            L.each(
                e.v("arg"),
                "o",
                L.push(e.v("out"), L.mk("order_by", p("expr", L.at(e.v("o"), 0)), p("order", L.at(e.v("o"), 1)))),
            ),
            L.ret(e.v("out")),
        ],
    )


# ---- helpers.rs


def declare_helpers(L):
    e = L.e

    def call_of(name, args, compute):
        return mkexpr(
            L,
            "call",
            L.mk(
                "e_call",
                p("func", name),
                p("args", args),
                p("compute_type", L.up(compute, "compute_type")),
                p("distinct", L.false()),
            ),
        )

    L.func(
        "expr_and",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(L.call("e_bin_op_chain", e.tup(L.var("binop", "and"), e.v("arg"))))],
    )
    L.func(
        "expr_or",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(L.call("e_bin_op_chain", e.tup(L.var("binop", "or"), e.v("arg"))))],
    )
    # `(param_name, field)`
    L.func(
        "field_param",
        ("tup", "str", "field"),
        "expr",
        lambda: [L.ret(L.call("e_param", e.tup(L.a(0), e.fld(L.g(L.a(1), "type"), "type"))))],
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
                        e.tup(
                            L.call("e_field", L.a(1)), L.var("binop", op), L.call("field_param", e.tup(L.a(0), L.a(1)))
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
                    e.tup(
                        L.call("e_field", L.a(1)),
                        L.var("binop", "in"),
                        L.call(
                            "e_param_list",
                            e.tup(
                                L.a(0),
                                L.new_list("type", with_opt(L, e.fld(L.g(L.a(1), "type"), "type"), L.false())),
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
        lambda: [L.ret(e.tup(L.a(1), L.call("field_param", e.tup(L.a(0), L.a(1)))))],
    )

    # compute types
    L.enum("fn_opt", FN_OPTS)
    for tag in FN_OPTS:
        L.func("fn_opt_" + tag, "()", "fn_opt", lambda tag=tag: [L.ret(L.var("fn_opt", tag))])
    cctx, cpath, cargs = L.a(0), L.a(1), L.a(2)

    def cerr_(*msg):
        return cerr(L, cctx, cpath, *msg)

    def scalar(i, pth):
        return L.call("assert_scalar", e.tup(L.m(cctx, "errs"), pth, L.get(cargs, i)))

    def none_bt():
        return L.ret(L.new_list("bt"))

    def first_type():
        """`args.first().and_then(|a| a.0.first())`'s type as `t`, or return the empty type."""
        return [
            L.if_(L.eq(L.len_(cargs), L.int_(0)), none_bt()),
            L.if_(L.eq(L.len_(L.get(cargs, L.int_(0))), L.int_(0)), none_bt()),
            e.let("t", e.fld(L.get(L.get(cargs, L.int_(0)), L.int_(0)), "type")),
        ]

    def first_scalar(then, on_none=None):
        """`args.first().and_then(|a| a.assert_scalar(errs, path))` as `t`."""
        missing = [*(on_none or []), none_bt()]
        return [
            L.if_(L.eq(L.len_(cargs), L.int_(0)), *missing),
            e.match_of(scalar(L.int_(0), cpath), "t", None, ("none", e.seq(*missing)), ("some", e.seq(*then()))),
        ]

    def each_scalar(*stmts):
        """For each argument that is a scalar: `i`, its path `apath`, its type `at`."""
        return L.range_(
            L.len_(cargs),
            "i",
            e.let("apath", pp(L, cpath, "Arg ", L.to_s(e.v("i")))),
            e.match_of(scalar(e.v("i"), e.v("apath")), "at", None, ("none", e.seq()), ("some", e.seq(*stmts))),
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
                            L.call("check_general_same_type", e.tup(cctx, e.v("apath"), e.v("pt"), e.v("at"))),
                        ),
                        ("none", e.v("at")),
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
            L.if_(non_numeric(e.v("t")), cerr_(L.inner("name"), " needs a number, but got ", pdebug(L, e.v("t")))),
            L.ret(
                one_bt(
                    L,
                    simple_of(
                        L,
                        L.cond(
                            L.is_tag(prim(L, e.v("t")), ["any_float", "f32", "f64"]),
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
    ct("first_opt", [("x", "()")], lambda: [*first_type(), L.ret(one_bt(L, with_opt(L, e.v("t"), L.true())))])
    ct(
        "coalesce",
        [("x", "()")],
        lambda: [
            L.cell("out_t", L.none("type")),
            L.cell("all_opt", L.true()),
            each_scalar(L.cset("all_opt", L.and_(L.cv("all_opt"), e.fld(e.v("at"), "opt"))), merge_general("out_t")),
            e.match_of(
                L.cv("out_t"),
                "ot",
                None,
                ("none", e.seq(cerr_("coalesce requires at least one argument"), none_bt())),
                ("some", L.ret(one_bt(L, with_opt(L, e.v("ot"), L.cv("all_opt"))))),
            ),
        ],
    )
    ct(
        "nullif",
        [("x", "()")],
        lambda: [
            L.if_(L.not_(L.eq(L.len_(cargs), L.int_(2))), cerr_("nullif requires exactly 2 arguments"), none_bt()),
            e.match_of(
                scalar(L.int_(0), pp(L, cpath, "Arg 0")),
                "na",
                None,
                ("none", none_bt()),
                (
                    "some",
                    e.match_of(
                        scalar(L.int_(1), pp(L, cpath, "Arg 1")),
                        "nb",
                        None,
                        ("none", none_bt()),
                        (
                            "some",
                            e.seq(
                                L.drop(L.call("check_general_same_type", e.tup(cctx, cpath, e.v("na"), e.v("nb")))),
                                L.ret(one_bt(L, with_opt(L, e.v("na"), L.true()))),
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
                    L.not_(L.is_tag(prim(L, e.v("t")), ["string", "any_null"])),
                    cerr_("This function requires a string argument, but got ", pdebug(L, e.v("t"))),
                ),
                L.ret(one_bt(L, simple(L, "string", e.fld(e.v("t"), "opt")))),
            ]
        ),
    )
    ct(
        "length",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [
                L.if_(
                    L.not_(L.is_tag(prim(L, e.v("t")), ["string", "bytes", "any_null"])),
                    cerr_("length requires a string or bytes argument, but got ", pdebug(L, e.v("t"))),
                ),
                L.ret(one_bt(L, simple(L, "i32", e.fld(e.v("t"), "opt")))),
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
                            prim(L, e.v("t")),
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
                    cerr_("abs requires a numeric argument, but got ", pdebug(L, e.v("t"))),
                ),
                L.ret(one_bt(L, f32_to_f64(e.v("t")))),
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
                L.cset("aopt", L.or_(L.cv("aopt"), e.fld(e.v("at"), "opt"))),
                L.cset("parsed", L.or_(L.cv("parsed"), L.not_(L.is_some(L.call("temporal", prim(L, e.v("at"))))))),
                L.if_(L.eq(e.v("i"), L.int_(0)), L.cset("first_opt", e.fld(e.v("at"), "opt"))),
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
                L.cset("aopt", L.or_(L.cv("aopt"), e.fld(e.v("at"), "opt"))),
                L.if_(L.not_(L.is_some(L.cv("first"))), L.cset("first", L.some("type", e.v("at")))),
            ),
            e.match_of(
                L.cv("first"),
                "ft",
                None,
                ("none", e.seq(cerr_("This function requires at least one argument"), none_bt())),
                ("some", L.ret(one_bt(L, f32_to_f64(with_opt(L, e.v("ft"), L.cv("aopt")))))),
            ),
        ],
    )
    ct(
        "greatest_least",
        [("x", "()")],
        lambda: [
            L.cell("out_t", L.none("type")),
            each_scalar(merge_general("out_t")),
            e.match_of(
                L.cv("out_t"),
                "ot",
                None,
                ("none", e.seq(cerr_("This function requires at least one argument"), none_bt())),
                ("some", L.ret(one_bt(L, e.v("ot")))),
            ),
        ],
    )
    ct(
        "if",
        [("x", "()")],
        lambda: [
            L.if_(L.not_(L.eq(L.len_(cargs), L.int_(3))), cerr_("if requires exactly 3 arguments"), none_bt()),
            L.call("check_bool", e.tup(cctx, pp(L, cpath, "Arg 0"), L.get(cargs, L.int_(0)))),
            e.match_of(
                scalar(L.int_(1), pp(L, cpath, "Arg 1")),
                "ia",
                None,
                ("none", none_bt()),
                (
                    "some",
                    e.match_of(
                        scalar(L.int_(2), pp(L, cpath, "Arg 2")),
                        "ib",
                        None,
                        ("none", none_bt()),
                        (
                            "some",
                            L.ret(
                                one_bt(L, L.call("check_general_same_type", e.tup(cctx, cpath, e.v("ia"), e.v("ib"))))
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
            L.ret(e.call(e.fld(L.TL("compute_type"), "compute"), e.tup(L.inner("inner"), cctx, cpath, cargs))),
        ],
    )
    ct(
        "window_value",
        [("x", "()")],
        lambda: first_scalar(
            lambda: [L.ret(one_bt(L, with_opt(L, e.v("t"), L.true())))],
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
                e.match_of(
                    L.call("numeric_class", prim(L, e.v("at"))),
                    "c",
                    None,
                    ("none", cerr_("mod requires numeric arguments, but got ", pdebug(L, e.v("at")))),
                    (
                        "some",
                        e.seq(
                            L.cset("unsigned", L.or_(L.cv("unsigned"), L.is_tag(e.v("c"), ["unsigned"]))),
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
                                                    L.call("numeric_rank", e.v("pc")), L.call("numeric_rank", e.v("c"))
                                                ),
                                                L.some("numeric_class", e.v("c")),
                                                L.some("numeric_class", e.v("pc")),
                                            ),
                                        ),
                                        ("none", L.some("numeric_class", e.v("c"))),
                                    ],
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("int_t", L.cond(L.cv("unsigned"), L.var("type_prim", "u64"), L.var("type_prim", "i64"))),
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
                                        e.v("mc"),
                                        "_",
                                        [
                                            ("float", L.var("type_prim", "f64")),
                                            ("decimal", L.var("type_prim", "decimal")),
                                        ],
                                        e.v("int_t"),
                                    ),
                                ),
                                ("none", e.v("int_t")),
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
            e.match_of(
                scalar(L.int_(0), pp(L, cpath, "Arg 0")),
                "t",
                None,
                ("none", none_bt()),
                (
                    "some",
                    e.match_of(
                        L.call("temporal", prim(L, e.v("t"))),
                        "tk",
                        None,
                        (
                            "some",
                            L.ret(
                                one_bt(
                                    L,
                                    L.cond(
                                        L.and_(L.is_tag(e.v("tk"), ["date"]), L.not_(L.inner("date_only"))),
                                        simple(L, "any_datetime", L.true()),
                                        with_opt(L, e.v("t"), L.true()),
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
                L.cset("aopt", L.or_(L.cv("aopt"), e.fld(e.v("at"), "opt"))),
                L.if_(L.eq(e.v("i"), L.int_(0)), L.cset("first_opt", e.fld(e.v("at"), "opt"))),
                L.cset("binary", L.or_(L.cv("binary"), L.is_tag(prim(L, e.v("at")), ["bytes"]))),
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
        return L.new("ct_" + name, *(pairs or [p("x", e.tup())]))

    for fname in ["avg", "sum"]:
        L.func(
            "fn_" + fname,
            "expr",
            "expr",
            lambda fname=fname: [
                L.ret(call_of(L.s(fname), L.new_list("expr", e.v("arg")), ct_new("numeric_agg", p("name", L.s(fname)))))
            ],
        )
    for fname in ["max", "min"]:
        L.func(
            "fn_" + fname,
            "expr",
            "expr",
            lambda fname=fname: [L.ret(call_of(L.s(fname), L.new_list("expr", e.v("arg")), ct_new("first_opt")))],
        )
    L.func(
        "fn_count",
        "expr",
        "expr",
        lambda: [
            L.ret(call_of(L.s("count"), L.new_list("expr", e.v("arg")), ct_new("const", p("type", simple(L, "i64")))))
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
                        p("func", L.s("count")),
                        p("args", L.new_list("expr", e.v("arg"))),
                        p("compute_type", L.up(ct_new("const", p("type", simple(L, "i64"))), "compute_type")),
                        p("distinct", L.true()),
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
                L.ret(call_of(L.s(fname), L.new_list("expr"), ct_new("const", p("type", simple(L, "i64")))))
            ],
        )
    L.func(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(call_of(L.s("coalesce"), e.v("arg"), ct_new("coalesce")))],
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
        lambda: [L.ret(call_of(L.s("length"), L.new_list("expr", e.v("arg")), ct_new("length")))],
    )
    L.func(
        "fn_abs", "expr", "expr", lambda: [L.ret(call_of(L.s("abs"), L.new_list("expr", e.v("arg")), ct_new("abs")))]
    )
    L.func(
        "fn_fixed",
        ("tup", "str", ("list", "expr"), "type_prim", "fn_opt"),
        "expr",
        lambda: [L.ret(call_of(L.a(0), L.a(1), ct_new("fixed", p("ret", L.a(2)), p("opt", L.a(3)))))],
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
                    L.new_list("expr", e.v("arg")),
                    ct_new("values", p("inner", L.up(ct_new("same_as_first"), "compute_type"))),
                )
            )
        ],
    )
    L.func("fn_mod", ("list", "expr"), "expr", lambda: [L.ret(call_of(L.s("mod"), e.v("arg"), ct_new("mod")))])
    L.func(
        "fn_date_add",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [
            e.let(
                "date_only",
                L.cond(
                    L.lt(L.int_(1), L.len_(L.a(1))),
                    L.match(
                        L.g(L.get(L.a(1), L.int_(1)), "view"),
                        "iv",
                        [("interval", L.call("date_unit", e.fld(e.v("iv"), "unit")))],
                        L.true(),
                    ),
                    L.true(),
                ),
            ),
            L.ret(call_of(L.a(0), L.a(1), ct_new("date_add", p("date_only", e.v("date_only"))))),
        ],
    )
    L.func(
        "fn_string",
        ("tup", "str", ("list", "expr"), "fn_opt"),
        "expr",
        lambda: [L.ret(call_of(L.a(0), L.a(1), ct_new("string", p("opt", L.a(2)))))],
    )
    L.func(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [L.ret(L.up(ct_new("const", p("type", e.v("arg"))), "compute_type"))],
    )


# ---- `SerialExpr` equality (field defaults)


def declare_eq(L):
    e = L.e

    def eq(a, b):
        return L.call("expr_eq", e.tup(a, b))

    def opt_eq(a, b):
        return L.call("opt_expr_eq", e.tup(a, b))

    L.func(
        "ubytes_eq",
        ("tup", ("list", "ubyte"), ("list", "ubyte")),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                L.if_(L.not_(L.eq(L.get(L.a(0), e.v("i")), L.get(L.a(1), e.v("i")))), L.ret(L.false())),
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
                L.if_(L.not_(L.eq(L.get(L.a(0), e.v("i")), L.get(L.a(1), e.v("i")))), L.ret(L.false())),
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
                L.if_(L.not_(eq(L.get(L.a(0), e.v("i")), L.get(L.a(1), e.v("i")))), L.ret(L.false())),
            ),
            L.ret(L.true()),
        ],
    )
    x, y = e.v("x"), e.v("y")
    payload_eq = {
        "between": lambda: L.and_(
            eq(e.fld(x, "e"), e.fld(y, "e")),
            L.eq(e.fld(x, "negated"), e.fld(y, "negated")),
            eq(e.fld(x, "low"), e.fld(y, "low")),
            eq(e.fld(x, "high"), e.fld(y, "high")),
        ),
        "bin_op": lambda: L.and_(
            eq(e.fld(x, "left"), e.fld(y, "left")),
            enum_eq(L, BINOPS, e.fld(x, "op"), e.fld(y, "op")),
            eq(e.fld(x, "right"), e.fld(y, "right")),
        ),
        "bin_op_chain": lambda: L.and_(
            enum_eq(L, BINOPS, e.fld(x, "op"), e.fld(y, "op")),
            L.call("exprs_eq", e.tup(e.fld(x, "exprs"), e.fld(y, "exprs"))),
        ),
        "cast": lambda: L.and_(
            eq(e.fld(x, "e"), e.fld(y, "e")),
            L.call("type_eq", e.tup(e.fld(x, "type"), e.fld(y, "type"))),
            L.call("uints_eq", e.tup(e.fld(x, "type_args"), e.fld(y, "type_args"))),
        ),
        "collate": lambda: L.and_(eq(e.fld(x, "e"), e.fld(y, "e")), L.eq(e.fld(x, "collation"), e.fld(y, "collation"))),
        "like": lambda: L.and_(
            eq(e.fld(x, "expr"), e.fld(y, "expr")),
            L.eq(e.fld(x, "negated"), e.fld(y, "negated")),
            eq(e.fld(x, "pattern"), e.fld(y, "pattern")),
            opt_eq(e.fld(x, "escape"), e.fld(y, "escape")),
        ),
        "lit_array": lambda: L.call("exprs_eq", e.tup(x, y)),
        "prefix_op": lambda: L.and_(
            enum_eq(L, [t for t, _ in PREFIX_OPS], e.fld(x, "op"), e.fld(y, "op")),
            eq(e.fld(x, "right"), e.fld(y, "right")),
        ),
        "lit_null": lambda: L.call("type_simple_eq", e.tup(x, y)),
        "lit_bytes": lambda: L.call("ubytes_eq", e.tup(x, y)),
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
                        ("some", L.match(L.a(1), "oy", [("some", eq(e.v("ox"), e.v("oy"))), ("none", L.false())])),
                        ("none", L.is_tag(L.a(1), ["none"])),
                    ],
                )
            )
        ],
    )


# ---- a field default's SQL (`column_definition`)


def declare_migration(L):
    e = L.e
    # `(migrate_ctx, path, table_id, field, default expr)` -> the default's SQL (`column_definition` wraps it in
    # `default ( ... )`)
    L.func(
        "migration_default_sql",
        ("tup", "migrate_ctx", ("list", "str"), "str", "field", "expr"),
        "str",
        lambda: [
            e.let("ft", L.g(L.a(3), "type")),
            e.let("tables", L.new_map("str", "table_info")),
            e.call_m(
                e.v("tables"),
                "put",
                e.tup(
                    L.a(2),
                    L.new(
                        "table_info",
                        p("sql_name", L.a(2)),
                        p(
                            "fields",
                            L.new_list(
                                "field_info",
                                L.mk(
                                    "field_info",
                                    p("field_id", L.g(L.a(3), "id")),
                                    p("has_default", L.true()),
                                    p("sql_name", L.g(L.a(3), "id")),
                                    p("type", e.fld(e.v("ft"), "type")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("qctx", L.call("qctx_new", e.tup(L.g(L.a(0), "errs"), e.v("tables")))),
            e.let("res", L.call("expr_build", e.tup(e.v("qctx"), L.a(1), L.call("scope_new"), L.a(4)))),
            L.call(
                "check_assignable_expr",
                e.tup(
                    L.m(e.v("qctx"), "errs"),
                    L.a(1),
                    e.fld(e.v("ft"), "type"),
                    e.fld(e.v("res"), "type"),
                    L.some("expr", L.a(4)),
                ),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(L.g(e.v("qctx"), "args"))),
                cerr(
                    L,
                    e.v("qctx"),
                    L.a(1),
                    "Default expressions must not have any parameters, but this has ",
                    L.to_s(L.len_(L.g(e.v("qctx"), "args"))),
                    " parameters",
                ),
            ),
            L.ret(e.fld(e.v("res"), "sql")),
        ],
    )


def export_pairs(L):
    """The `expr` export record's fields (types, constructors, helpers) for mariadb_query.exports."""
    e = L.e

    def f(name):
        return p(name, e.fld(e.v("F_" + name), "func"))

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
        p("type", L.T("expr")),
        p("view_type", L.T("expr_view")),
        p("compute_type", L.T("compute_type")),
        p("qctx_type", L.T("qctx")),
        p("bt_type", L.T("bt")),
        p("trim_where_type", L.T("trim_where")),
        p("frame_bound_type", L.T("frame_bound")),
        p("window_frame_type", L.T("window_frame")),
        p("window_spec", e.fld(e.v("F_window_spec_new"), "func")),
        *[f(n) for n in names],
    ]
