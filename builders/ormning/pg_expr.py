"""good-ormning-pg.atz, expression part: the crate's `pg/query/expr.rs` (the expression tree, its type checking and
SQL text) and `pg/query/helpers.rs` (expression shortcuts and the function result-type rules).

An expression is an `expr` object over the union `expr_view` (`view(())`), so trees nest through the object type. A
call's result type comes from a `compute_type` object (the crate's `ComputeType` closure): the interface's
`compute((ctx, path, args))` takes the query context, the error path and the argument types and yields the result
type; the helper functions make the crate's rules, and a user implements the interface for their own functions.
"""

from functools import partial

from ..eco_mb import p
from .common import text, tid, tok, ts
from .expr_common import (
    PREFIX_OPS,
    an,
    any_opt,
    between_case,
    bkey,
    build,
    built,
    call_case,
    call_of,
    case_case,
    cast_case,
    cerr,
    chain_body,
    collate_case,
    ct,
    ct_new,
    empty_binding,
    empty_built,
    err,
    exists_case,
    field_case,
    field_ref_debug,
    field_sql,
    first_type,
    frame_bound_build,
    in_array_check,
    in_set_check,
    like_case,
    lit,
    mkexpr,
    one_bt,
    opt_debug,
    order_list,
    param_case,
    paren_case,
    pdebug,
    pp,
    prefix_case,
    prim,
    quote_str,
    row_body,
    scalar_arg,
    select_case,
    simple,
    window_case,
    window_frame_build,
)

BINOPS = [
    ("and", "And"),
    ("bitwise_and", "BitwiseAnd"),
    ("bitwise_or", "BitwiseOr"),
    ("bitwise_shift_left", "BitwiseShiftLeft"),
    ("bitwise_shift_right", "BitwiseShiftRight"),
    ("bitwise_xor", "BitwiseXor"),
    ("divide", "Divide"),
    ("equals", "Equals"),
    ("glob", "Glob"),
    ("greater_than", "GreaterThan"),
    ("greater_than_equal_to", "GreaterThanEqualTo"),
    ("ilike", "ILike"),
    ("in", "In"),
    ("is", "Is"),
    ("is_distinct_from", "IsDistinctFrom"),
    ("is_not", "IsNot"),
    ("is_not_distinct_from", "IsNotDistinctFrom"),
    ("less_than", "LessThan"),
    ("less_than_equal_to", "LessThanEqualTo"),
    ("like", "Like"),
    ("match", "Match"),
    ("minus", "Minus"),
    ("mod", "Mod"),
    ("multiply", "Multiply"),
    ("not_equals", "NotEquals"),
    ("not_in", "NotIn"),
    ("or", "Or"),
    ("plus", "Plus"),
    ("regexp", "Regexp"),
    ("string_concat", "StringConcat"),
]
# the operators whose operands may be rows (`is_tuple_cmp`)
COMPARE_OPS = [
    "equals",
    "not_equals",
    "less_than",
    "less_than_equal_to",
    "greater_than",
    "greater_than_equal_to",
    "is",
    "is_not",
    "is_distinct_from",
    "is_not_distinct_from",
]
NULL_CHECKS = ["is", "is_not", "is_distinct_from", "is_not_distinct_from"]
# the non-`in` operators' SQL
TOKENS = {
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
    "ilike": "ilike",
    "string_concat": "||",
    "mod": "%",
    "bitwise_and": "&",
    "bitwise_or": "|",
    "bitwise_xor": "#",
    "bitwise_shift_left": "<<",
    "bitwise_shift_right": ">>",
    "is_distinct_from": "is distinct from",
    "is_not_distinct_from": "is not distinct from",
    "glob": "glob",
    "regexp": "regexp",
    "match": "match",
}
# the operators whose result is a (possibly optional) bool
BOOL_OPS = [
    "equals",
    "not_equals",
    "less_than",
    "less_than_equal_to",
    "greater_than",
    "greater_than_equal_to",
    "like",
    "ilike",
    "glob",
    "regexp",
    "match",
]
ORDERS = [
    ("asc", "asc"),
    ("desc", "desc"),
    ("asc_nulls_first", "asc nulls first"),
    ("asc_nulls_last", "asc nulls last"),
    ("desc_nulls_first", "desc nulls first"),
    ("desc_nulls_last", "desc nulls last"),
]
JSON_KINDS = ["value", "scalar", "array", "object"]
# (constructor = union tag, payload spec, type_prim tag). `lit_utctime` is the crate's `LitUtcTimeChrono` (a
# `DateTime<Utc>`, here milliseconds since the epoch; typed `UtcTimeS`), `lit_fixed_offset_time` its
# `LitFixedOffsetTimeChrono`.
LITS = [
    ("lit_any_float", "double", "any_float"),
    ("lit_any_int", "long", "any_int"),
    ("lit_auto", "long", "auto"),
    ("lit_bool", "bool", "bool"),
    ("lit_bytes", ("list", "ubyte"), "bytes"),
    ("lit_f32", "float", "f32"),
    ("lit_f64", "double", "f64"),
    ("lit_fixed_offset_time", "fixed_offset", "fixed_offset_time"),
    ("lit_i16", "short", "i16"),
    ("lit_i32", "int", "i32"),
    ("lit_i64", "long", "i64"),
    ("lit_string", "str", "string"),
    ("lit_u32", "uint", "u32"),
    ("lit_utctime", "long", "utctime_s"),
]
# the crate's `is_sql_literal` scalar literals (expr.rs ~L103-122: every literal, incl. both chrono times)
SQL_LITERALS = [t for t, _, _ in LITS] + ["lit_null"]


def declare(L):
    e, mb = L.e, L.mb
    L.enum("binop", [t for t, _ in BINOPS])
    L.enum("prefix_op", [t for t, _, _ in PREFIX_OPS])
    L.enum("order", [t for t, _ in ORDERS])
    L.enum("parent", ["other", "comparison", "in_list"])
    L.enum("frame_exclude", ["current_row", "group", "no_others", "ties"])
    L.enum("frame_type", ["groups", "range", "rows"])
    L.enum("json_kind", JSON_KINDS)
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
    L.record(
        "window_frame",
        [
            ("end", ("opt", "frame_bound")),
            ("exclude", ("opt", "frame_exclude")),
            ("start", "frame_bound"),
            ("type", "frame_type"),
        ],
    )
    L.record("binding", [("id", "str"), ("table_id", "str")])
    L.record("bt", [("binding", "binding"), ("type", "type")])
    L.record("built", [("type", ("list", "bt")), ("sql", "str")])
    L.record("field_ref", [("field_id", "str"), ("table_id", "str")])
    L.record("param", [("name", "str"), ("type", "type")])
    L.record("order_by", [("expr", "expr"), ("order", "order")])
    L.record("fixed_offset", [("ms", "long"), ("offset_minutes", "int")])
    L.record("e_between", [("e", "expr"), ("negated", "bool"), ("low", "expr"), ("high", "expr")])
    L.record("e_bin_op", [("left", "expr"), ("op", "binop"), ("right", "expr")])
    L.record("e_bin_op_chain", [("op", "binop"), ("exprs", ("list", "expr"))])
    L.record(
        "e_call",
        [
            ("func", "str"),
            ("args", ("list", "expr")),
            ("compute_type", "compute_type"),
            ("filter", ("opt", "expr")),
            ("distinct", "bool"),
            ("order_by", ("list", "order_by")),
        ],
    )
    L.record("case_branch", [("cond", "expr"), ("res", "expr")])
    L.record(
        "e_case", [("operand", ("opt", "expr")), ("conditions", ("list", "case_branch")), ("else_", ("opt", "expr"))]
    )
    L.record("e_cast", [("e", "expr"), ("type", "type")])
    L.record("e_collate", [("e", "expr"), ("collation", "str")])
    L.record(
        "e_is_json",
        [("expr", "expr"), ("negated", "bool"), ("kind", ("opt", "json_kind")), ("unique_keys", ("opt", "bool"))],
    )
    L.record("e_like", [("expr", "expr"), ("pattern", "expr"), ("escape", ("opt", "expr")), ("ilike", "bool")])
    L.record("e_prefix_op", [("op", "prefix_op"), ("right", "expr")])
    L.record(
        "e_window",
        [
            ("expr", "expr"),
            ("partition_by", ("list", "expr")),
            ("order_by", ("list", "order_by")),
            ("frame", ("opt", "window_frame")),
        ],
    )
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
            ("field", "field_ref"),
            ("is_json", "e_is_json"),
            ("like", "e_like"),
            ("lit_array", ("list", "expr")),
            ("lit_null", "type_simple"),
            *[(tag, spec) for tag, spec, _ in LITS],
            ("param", "param"),
            ("paren", "expr"),
            ("prefix_op", "e_prefix_op"),
            ("select", "select"),
            ("tuple", ("list", "expr")),
            ("window", "e_window"),
        ],
    )
    L.obj("expr", [("view", "expr_view")])
    L.iface("compute_type", [("compute", ("tup", "qctx", ("list", "str"), ("list", ("list", "bt"))), ("list", "bt"))])

    # ---- enum constructors and names
    for name, tags in [
        ("binop", [t for t, _ in BINOPS]),
        ("prefix_op", [t for t, _, _ in PREFIX_OPS]),
        ("order", [t for t, _ in ORDERS]),
        ("frame_exclude", ["current_row", "group", "no_others", "ties"]),
        ("frame_type", ["groups", "range", "rows"]),
        ("json_kind", JSON_KINDS),
    ]:
        for tag in tags:
            L.func(name + "_" + tag, "()", name, lambda name=name, tag=tag: [L.ret(L.var(name, tag))])
    for tag in ["current_row", "unbounded_following", "unbounded_preceding"]:
        L.func("frame_bound_" + tag, "()", "frame_bound", lambda tag=tag: [L.ret(L.var("frame_bound", tag))])
    for tag in ["following", "preceding"]:
        L.func(
            "frame_bound_" + tag, "expr", "frame_bound", lambda tag=tag: [L.ret(L.var("frame_bound", tag, e.v("arg")))]
        )
    L.func("binop_debug", "binop", "str", lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(d)) for t, d in BINOPS]))])
    L.func(
        "prefix_op_debug",
        "prefix_op",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(d)) for t, d, _ in PREFIX_OPS]))],
    )
    L.func("order_sql", "order", "str", lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(s)) for t, s in ORDERS]))])

    # ---- scopes, the context

    L.obj("scope", [("entries", ("list", "bt")), ("index", ("map", "str", "int_box"))])

    L.func(
        "scope_new",
        "()",
        "scope",
        lambda: [L.ret(L.new("scope", p("entries", L.new_list("bt")), p("index", L.new_map("str", "int_box"))))],
    )
    L.func(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            e.let("k", bkey(L, L.a(1))),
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
            e.let("k", bkey(L, L.a(1))),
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
    L.func(
        "scope_opt_all",
        "scope",
        None,
        lambda: [
            L.range_(
                L.len_(L.g(e.v("arg"), "entries")),
                "i",
                e.let("x", L.get(L.g(e.v("arg"), "entries"), e.v("i"))),
                L.lset(
                    L.g(e.v("arg"), "entries"),
                    e.v("i"),
                    L.mk(
                        "bt",
                        p("binding", e.fld(e.v("x"), "binding")),
                        p("type", L.with_flag(e.fld(e.v("x"), "type"), "opt", L.true())),
                    ),
                ),
            )
        ],
    )
    L.record("field_info", [("field_id", "str"), ("sql_name", "str"), ("type", "type")])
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
    L.obj(
        "qctx",
        [
            ("errs_cell", ("list", "errs")),
            ("expr_parent", "parent"),
            ("outer", ("list", "scope")),
            ("outer_len", "int"),
            ("args", ("list", "param")),
            ("arg_index", ("map", "str", "int_box")),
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
                    p("outer", L.new_list("scope")),
                    p("outer_len", L.int_(0)),
                    p("args", L.new_list("param")),
                    p("arg_index", L.new_map("str", "int_box")),
                    p("table_aliases", L.new_map("str", "str")),
                    p("tables", L.a(1)),
                )
            )
        ],
    )

    # ---- types (`unify_types` is in pg_schema)

    L.empty_binding = partial(empty_binding, L)
    L.one_bt = partial(one_bt, L)
    L.simple_t = partial(simple, L)
    L.pp = partial(pp, L)
    L.cerr = partial(cerr, L)
    L.cerr_ctx = lambda ctx_, path_, *msg: err(L, L.g(ctx_, "errs"), path_, *msg)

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
    # the crate's `unified_type(left, right, unified)`
    L.func(
        "unified_type",
        ("tup", "type", "type", "type_prim"),
        "type",
        lambda: [
            e.let("l", L.a(0)),
            e.let("r", L.a(1)),
            L.if_(L.call("prim_eq", e.tup(L.a(2), prim(L, e.v("l")))), L.ret(e.v("l"))),
            L.if_(L.call("prim_eq", e.tup(L.a(2), prim(L, e.v("r")))), L.ret(e.v("r"))),
            L.ret(
                L.mk(
                    "type",
                    p("arr", e.fld(e.v("l"), "arr")),
                    p("opt", e.fld(e.v("l"), "opt")),
                    p(
                        "type",
                        L.mk(
                            "type_simple",
                            p(
                                "custom",
                                L.match(
                                    e.fld(e.v("l"), "type", "custom"),
                                    "lc",
                                    [("some", L.some("str", e.v("lc"))), ("none", e.fld(e.v("r"), "type", "custom"))],
                                ),
                            ),
                            p("type", L.a(2)),
                        ),
                    ),
                )
            ),
        ],
    )

    def arr_mismatch(errs_, path_, left, r):
        return L.if_(
            L.not_(L.eq(e.fld(left, "arr"), e.fld(r, "arr"))),
            err(
                L,
                errs_,
                path_,
                "Operator arms types don't match: left is ",
                an(L, e.fld(left, "arr")),
                "an array and right is ",
                an(L, e.fld(r, "arr")),
                "an array",
            ),
        )

    def unified_opt(left, r, u):
        return [
            e.let("ut", L.call("unified_type", e.tup(left, r, u))),
            L.ret(L.with_flag(e.v("ut"), "opt", L.or_(e.fld(left, "opt"), e.fld(r, "opt")))),
        ]

    L.func(
        "check_general_same_type",
        ("tup", "qctx", ("list", "str"), "type", "type"),
        "type",
        lambda: [
            e.let("l", L.a(2)),
            e.let("r", L.a(3)),
            e.match_of(
                L.call("unify_types", e.tup(prim(L, e.v("l")), prim(L, e.v("r")))),
                "u",
                None,
                (
                    "none",
                    e.seq(
                        cerr(
                            L,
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
                        arr_mismatch(L.g(L.a(0), "errs"), L.a(1), e.v("l"), e.v("r")),
                        *unified_opt(e.v("l"), e.v("r"), e.v("u")),
                    ),
                ),
            ),
        ],
    )
    # the crate's `check_same` (binary operator operands)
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
                                        opt_debug(L, e.fld(e.v("l"), "type", "custom")),
                                        " and right has ",
                                        opt_debug(L, e.fld(e.v("r"), "type", "custom")),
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
                                            arr_mismatch(L.a(0), L.a(1), e.v("l"), e.v("r")),
                                            e.let("ut", L.call("unified_type", e.tup(e.v("l"), e.v("r"), e.v("u")))),
                                            L.ret(
                                                L.some(
                                                    "type",
                                                    L.with_flag(
                                                        e.v("ut"),
                                                        "opt",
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
                        L.mk(
                            "bt",
                            p("binding", e.fld(L.get(e.v("l"), L.int_(0)), "binding")),
                            p(
                                "type",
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
                    L.mk(
                        "bt",
                        p("binding", e.fld(L.get(e.v("l"), e.v("i")), "binding")),
                        p(
                            "type",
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
            ),
            L.ret(e.v("out")),
        ],
    )
    L.func(
        "check_general_same_type_assignable",
        ("tup", "errs", ("list", "str"), "type", "type", "bool"),
        None,
        lambda: [
            e.let("l", L.a(2)),
            e.let("r", L.a(3)),
            L.if_(
                L.not_(L.is_some(L.call("unify_types", e.tup(prim(L, e.v("l")), prim(L, e.v("r")))))),
                err(
                    L,
                    L.a(0),
                    L.a(1),
                    "Expression has type ",
                    pdebug(L, e.v("r")),
                    " which is not assignable to ",
                    pdebug(L, e.v("l")),
                ),
            ),
            e.let("r_null", L.is_tag(prim(L, e.v("r")), ["any_null"])),
            L.if_(
                L.and_(
                    L.not_(
                        L.call(
                            "opt_str_eq", e.tup(e.fld(e.v("l"), "type", "custom"), e.fld(e.v("r"), "type", "custom"))
                        )
                    ),
                    L.not_(e.v("r_null")),
                    L.not_(L.and_(L.a(4), L.is_tag(e.fld(e.v("r"), "type", "custom"), ["none"]))),
                ),
                err(
                    L,
                    L.a(0),
                    L.a(1),
                    "Expression has custom type ",
                    opt_debug(L, e.fld(e.v("r"), "type", "custom")),
                    " which is not assignable to custom type ",
                    opt_debug(L, e.fld(e.v("l"), "type", "custom")),
                ),
            ),
            L.if_(
                L.and_(L.not_(L.eq(e.fld(e.v("l"), "arr"), e.fld(e.v("r"), "arr"))), L.not_(e.v("r_null"))),
                err(
                    L,
                    L.a(0),
                    L.a(1),
                    "Expression is ",
                    an(L, e.fld(e.v("r"), "arr")),
                    "an array but destination is ",
                    an(L, e.fld(e.v("l"), "arr")),
                    "an array",
                ),
            ),
            L.if_(
                L.and_(L.not_(e.fld(e.v("l"), "opt")), e.fld(e.v("r"), "opt")),
                err(L, L.a(0), L.a(1), "Expression is optional but destination is not"),
            ),
        ],
    )
    L.func(
        "is_sql_literal",
        "expr",
        "bool",
        lambda: [
            L.ret(
                L.match(
                    L.g(e.v("arg"), "view"),
                    "v",
                    [
                        *[(t, L.true()) for t in SQL_LITERALS],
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
    L.func(
        "check_assignable",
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
                        "check_general_same_type_assignable",
                        e.tup(
                            L.a(0),
                            L.a(1),
                            L.a(2),
                            e.v("r"),
                            L.match(
                                L.a(4), "src", [("some", L.call("is_sql_literal", e.v("src"))), ("none", L.false())]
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
                L.call("assert_scalar", e.tup(L.g(L.a(0), "errs"), L.a(1), L.a(2))),
                "t",
                None,
                ("none", e.seq()),
                (
                    "some",
                    L.if_(
                        L.not_(L.is_tag(prim(L, e.v("t")), ["bool"])),
                        cerr(L, L.a(1), "Expected bool but type is non-bool: got ", pdebug(L, e.v("t"))),
                    ),
                ),
            )
        ],
    )

    # ---- building

    L.build = partial(build, L)

    L.built = partial(built, L)

    L.empty_built = partial(empty_built, L)

    L.tok, L.ts, L.tid, L.text = partial(tok, L), partial(ts, L), partial(tid, L), partial(text, L)

    L.any_opt = partial(any_opt, L)
    ctx, path, scope = L.a(0), L.a(1), L.a(2)

    L.field_ref_debug = partial(field_ref_debug, L)

    def field_qualified(v):
        """`table.field`, the table's SQL name unless aliased."""
        return [
            e.let("aliases", L.g(ctx, "table_aliases")),
            e.let("is_alias", e.call_m(e.v("aliases"), "has", e.fld(v, "table_id"))),
            e.let(
                "real_table",
                L.cond(
                    e.v("is_alias"),
                    e.call_m(e.v("aliases"), "get", e.fld(v, "table_id")),
                    e.fld(v, "table_id"),
                ),
            ),
            e.let("has_info", e.call_m(L.g(ctx, "tables"), "has", e.v("real_table"))),
            e.let(
                "sql_table",
                L.cond(
                    L.and_(e.v("has_info"), L.not_(e.v("is_alias"))),
                    L.g(e.call_m(L.g(ctx, "tables"), "get", e.v("real_table")), "sql_name"),
                    e.fld(v, "table_id"),
                ),
            ),
            field_sql(L, ctx, v, e.v("has_info")),
            tid(L, e.v("out"), e.v("sql_table")),
            ts(L, e.v("out"), "."),
            tid(L, e.v("out"), e.v("sql_field")),
        ]

    def lit_array_case():
        v = e.v("v")
        return e.seq(
            e.let("out", tok(L)),
            ts(L, e.v("out"), "array ["),
            e.let("res_types", L.new_list(("list", "bt"))),
            L.cell("i", L.int_(0)),
            L.each(
                v,
                "el",
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, e.v("out"), ",")),
                e.let("b", build(L, ctx, pp(L, path, "Array element ", L.to_s(L.cv("i"))), scope, e.v("el"))),
                ts(L, e.v("out"), e.fld(e.v("b"), "sql")),
                L.push(e.v("res_types"), e.fld(e.v("b"), "type")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            ts(L, e.v("out"), "]"),
            L.cell("out_type", L.none(("list", "bt"))),
            L.range_(
                L.len_(e.v("res_types")),
                "j",
                e.let("rt", L.get(e.v("res_types"), e.v("j"))),
                L.cset(
                    "out_type",
                    L.some(
                        ("list", "bt"),
                        L.match(
                            L.cv("out_type"),
                            "prev",
                            [
                                (
                                    "some",
                                    L.call(
                                        "check_general_same",
                                        e.tup(
                                            ctx, pp(L, path, "Array element ", L.to_s(e.v("j"))), e.v("prev"), e.v("rt")
                                        ),
                                    ),
                                ),
                                ("none", e.v("rt")),
                            ],
                        ),
                    ),
                ),
            ),
            e.let("t", L.new_list("bt")),
            e.match_of(
                L.cv("out_type"),
                "ot",
                None,
                (
                    "some",
                    L.each(
                        e.v("ot"),
                        "x",
                        L.push(
                            e.v("t"),
                            L.mk(
                                "bt",
                                p("binding", e.fld(e.v("x"), "binding")),
                                p("type", L.with_flag(e.fld(e.v("x"), "type"), "arr", L.true())),
                            ),
                        ),
                    ),
                ),
                ("none", e.seq()),
            ),
            L.ret(built(L, e.v("t"), text(L, e.v("out")))),
        )

    def tuple_case():
        v = e.v("v")
        return e.seq(
            L.if_(
                L.not_(L.is_tag(e.v("parent"), ["comparison", "in_list"])),
                cerr(L, path, "Row values can only be used with `in` or for comparing rows"),
            ),
            *row_body(L, ctx, path, scope, v),
        )

    L.order_list_into = partial(order_list, L, ctx, path, scope)

    def wrap_op(x, sql):
        """The SQL of `x`, in parentheses when it's an operator (to preserve the tree structure)."""
        return L.cond(L.is_tag(L.g(x, "view"), ["bin_op", "bin_op_chain"]), L.cat("( ", sql, " )"), sql)

    def is_json_case():
        v = e.v("v")
        return e.seq(
            e.let("jpath", pp(L, path, "Is json")),
            e.let("jb", build(L, ctx, e.v("jpath"), scope, e.fld(v, "expr"))),
            L.cell("jopt", L.false()),
            e.match_of(
                L.call("assert_scalar", e.tup(L.g(ctx, "errs"), e.v("jpath"), e.fld(e.v("jb"), "type"))),
                "gt",
                None,
                (
                    "some",
                    e.seq(
                        L.drop(
                            L.call("check_general_same_type", e.tup(ctx, e.v("jpath"), e.v("gt"), simple(L, "string")))
                        ),
                        L.cset("jopt", e.fld(e.v("gt"), "opt")),
                    ),
                ),
                ("none", e.seq()),
            ),
            e.let("out", tok(L)),
            ts(L, e.v("out"), wrap_op(e.fld(v, "expr"), e.fld(e.v("jb"), "sql"))),
            ts(L, e.v("out"), "is"),
            L.if_(e.fld(v, "negated"), ts(L, e.v("out"), "not")),
            ts(L, e.v("out"), "json"),
            e.match_of(
                e.fld(v, "kind"),
                "jk",
                e.seq(),
                ("some", ts(L, e.v("out"), L.match(e.v("jk"), "_", [(k, L.s(k)) for k in JSON_KINDS]))),
            ),
            e.match_of(
                e.fld(v, "unique_keys"),
                "uk",
                e.seq(),
                (
                    "some",
                    ts(L, e.v("out"), L.cond(e.v("uk"), L.s("with unique keys"), L.s("without unique keys"))),
                ),
            ),
            L.ret(built(L, one_bt(L, simple(L, "bool", L.cv("jopt"))), text(L, e.v("out")))),
        )

    def chain_case():
        v = e.v("v")
        return e.seq(
            L.if_(
                L.not_(L.is_tag(e.fld(v, "op"), ["and", "or"])),
                cerr(
                    L,
                    path,
                    "Operator chains are only supported for and/or, not ",
                    L.call("binop_debug", e.fld(v, "op")),
                ),
                L.ret(empty_built(L)),
            ),
            e.let("token", L.cond(L.is_tag(e.fld(v, "op"), ["and"]), L.s("and"), L.s("or"))),
            *chain_body(L, ctx, path, scope, v, simple, lambda x, b: wrap_op(x, e.fld(b, "sql"))),
        )

    lit_cases = {
        "lit_bool": lambda v: lit(L, "bool", L.cond(v, L.s("true"), L.s("false"))),
        "lit_any_int": lambda v: lit(L, "any_int", L.to_s(v)),
        "lit_any_float": lambda v: lit(L, "any_float", L.call("float_debug", L.to_s(v))),
        "lit_auto": lambda v: lit(L, "auto", L.to_s(v)),
        "lit_i16": lambda v: lit(L, "i16", L.to_s(v)),
        "lit_i32": lambda v: lit(L, "i32", L.to_s(v)),
        "lit_i64": lambda v: lit(L, "i64", L.to_s(v)),
        "lit_u32": lambda v: lit(L, "u32", L.to_s(v)),
        "lit_f32": lambda v: lit(L, "f32", L.call("float_display", L.to_s(v))),
        "lit_f64": lambda v: lit(L, "f64", L.call("float_display", L.to_s(v))),
        "lit_string": lambda v: lit(L, "string", quote_str(L, v)),
        "lit_bytes": lambda v: lit(L, "bytes", L.cat("'\\x", L.call("bytes_hex", v), "'")),
        "lit_utctime": lambda v: lit(L, "utctime_s", L.cat("'", L.call("rfc3339_text", e.tup(v, L.int_(0))), "'")),
        "lit_fixed_offset_time": lambda v: lit(
            L,
            "fixed_offset_time",
            L.cat("'", L.call("rfc3339_text", e.tup(e.fld(v, "ms"), e.fld(v, "offset_minutes"))), "'"),
        ),
    }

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
                        L.ret(
                            built(
                                L,
                                one_bt(L, L.mk("type", p("arr", L.false()), p("opt", L.true()), p("type", v))),
                                L.s("null"),
                            )
                        ),
                    ),
                    *[(tag, fn(v)) for tag, fn in lit_cases.items()],
                    ("param", param_case(L, ctx, path, scope, lambda: L.cat("$", e.v("n")))),
                    ("field", field_case(L, ctx, path, scope, field_qualified)),
                    ("tuple", tuple_case()),
                    ("bin_op", L.ret(L.call("do_bin_op", e.tup(ctx, path, scope, v)))),
                    ("bin_op_chain", chain_case()),
                    ("prefix_op", prefix_case(L, ctx, path, scope, lambda v: "Prefix op")),
                    ("call", call_case(L, ctx, path, scope)),
                    ("window", window_case(L, ctx, path, scope)),
                    ("select", select_case(L, ctx, path, scope)),
                    (
                        "cast",
                        cast_case(
                            L,
                            ctx,
                            path,
                            scope,
                            "(",
                            "::",
                            lambda v: L.cond(
                                L.is_tag(prim(L, e.fld(v, "type")), ["auto"]),
                                L.s("bigint"),
                                L.call("to_sql_type", prim(L, e.fld(v, "type"))),
                            ),
                        ),
                    ),
                    ("exists", exists_case(L, ctx, path, scope)),
                    ("collate", collate_case(L, ctx, path, scope)),
                    ("is_json", is_json_case()),
                    ("like", like_case(L, ctx, path, scope, "ilike")),
                    ("between", between_case(L, ctx, path, scope, simple)),
                    ("case", case_case(L, ctx, path, scope)),
                    ("paren", paren_case(L, ctx, path, scope)),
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

    L.func(
        "frame_bound_build",
        ("tup", "qctx", ("list", "str"), "scope", "frame_bound"),
        "str",
        lambda: frame_bound_build(L),
    )

    L.func(
        "window_frame_build",
        ("tup", "qctx", ("list", "str"), "scope", "window_frame"),
        "str",
        lambda: window_frame_build(L, ctx, path, scope),
    )

    # ---- binary operators

    def do_bin_op():
        v = L.a(3)
        op = e.fld(v, "op")

        def bool_res(opt):
            return built(L, one_bt(L, simple(L, "bool", opt)), text(L, e.v("out")))

        def len_check(lt_, rt_):
            return cerr(
                L,
                path,
                "Operator ",
                L.call("binop_debug", op),
                " arms record type lengths don't match: left has ",
                L.to_s(L.len_(lt_)),
                " fields and right has ",
                L.to_s(L.len_(rt_)),
            )

        def in_branch():
            return e.seq(
                e.let("token", L.cond(L.is_tag(op, ["in"]), L.s("in"), L.s("not in"))),
                L.m(ctx, "set_parent", L.var("parent", "comparison")),
                e.let("lb", build(L, ctx, pp(L, path, "Operand 0"), scope, e.fld(v, "left"))),
                e.let("rx", e.fld(v, "right")),
                # an array operand: a lone array parameter in a row, or anything but a row or a subquery
                e.let(
                    "arr",
                    L.match(
                        L.g(e.v("rx"), "view"),
                        "rv",
                        [
                            (
                                "tuple",
                                L.cond(
                                    L.eq(L.len_(e.v("rv")), L.int_(1)),
                                    L.match(
                                        L.g(L.get(e.v("rv"), L.int_(0)), "view"),
                                        "rv0",
                                        [
                                            (
                                                "param",
                                                L.cond(
                                                    e.fld(e.v("rv0"), "type", "arr"),
                                                    L.some("expr", L.get(e.v("rv"), L.int_(0))),
                                                    L.none("expr"),
                                                ),
                                            )
                                        ],
                                        L.none("expr"),
                                    ),
                                    L.none("expr"),
                                ),
                            ),
                            ("select", L.none("expr")),
                        ],
                        L.some("expr", e.v("rx")),
                    ),
                ),
                e.let("out", tok(L)),
                e.match_of(
                    e.v("arr"),
                    "ap",
                    None,
                    (
                        "some",
                        e.seq(
                            e.let("rb", build(L, ctx, pp(L, path, "Operand 1"), scope, e.v("ap"))),
                            e.match_of(
                                L.call(
                                    "assert_scalar",
                                    e.tup(L.g(ctx, "errs"), pp(L, path, "Operand 1"), e.fld(e.v("rb"), "type")),
                                ),
                                "at",
                                None,
                                (
                                    "some",
                                    L.if_(
                                        L.not_(e.fld(e.v("at"), "arr")),
                                        cerr(
                                            L,
                                            path,
                                            "The right side of `",
                                            e.v("token"),
                                            "` must be a list, a subquery, or an array, but got ",
                                            L.call("type_debug", e.v("at")),
                                        ),
                                    ),
                                ),
                                ("none", e.seq()),
                            ),
                            *in_array_check(L, ctx, path),
                            ts(L, e.v("out"), e.fld(e.v("lb"), "sql")),
                            ts(L, e.v("out"), L.cond(L.is_tag(op, ["in"]), L.s("= any ("), L.s("<> all ("))),
                            ts(L, e.v("out"), e.fld(e.v("rb"), "sql")),
                            ts(L, e.v("out"), ")"),
                            L.ret(bool_res(any_opt(L, e.fld(e.v("lb"), "type")))),
                        ),
                    ),
                    ("none", e.seq()),
                ),
                L.m(ctx, "set_parent", L.var("parent", "in_list")),
                e.let("rb", build(L, ctx, pp(L, path, "Operand 1"), scope, e.v("rx"))),
                *in_set_check(L, ctx, path, lambda: len_check(e.v("lt_"), e.v("rt_"))),
                ts(L, e.v("out"), e.fld(e.v("lb"), "sql")),
                ts(L, e.v("out"), e.v("token")),
                ts(L, e.v("out"), e.fld(e.v("rb"), "sql")),
                L.ret(bool_res(any_opt(L, e.v("lt_"), e.v("rt_")))),
            )

        def other_branch():
            return e.seq(
                e.let("token", L.match(op, "_", [(t, L.s(tk)) for t, tk in TOKENS.items()], L.s(""))),
                e.let("is_tuple_cmp", L.is_tag(op, COMPARE_OPS)),
                e.let(
                    "operand_parent",
                    L.cond(e.v("is_tuple_cmp"), L.var("parent", "comparison"), L.var("parent", "other")),
                ),
                L.m(ctx, "set_parent", e.v("operand_parent")),
                e.let("lb", build(L, ctx, pp(L, path, "Bin op left"), scope, e.fld(v, "left"))),
                L.m(ctx, "set_parent", e.v("operand_parent")),
                e.let("rb", build(L, ctx, pp(L, path, "Bin op right"), scope, e.fld(v, "right"))),
                e.let("lt_", e.fld(e.v("lb"), "type")),
                e.let("rt_", e.fld(e.v("rb"), "type")),
                e.let(
                    "t",
                    L.cond(
                        L.and_(
                            e.v("is_tuple_cmp"),
                            L.or_(L.lt(L.int_(1), L.len_(e.v("lt_"))), L.lt(L.int_(1), L.len_(e.v("rt_")))),
                        ),
                        L.val(
                            L.if_(
                                L.and_(L.lt(L.int_(0), L.len_(e.v("lt_"))), L.lt(L.int_(0), L.len_(e.v("rt_")))),
                                L.ifel(
                                    L.eq(L.len_(e.v("lt_")), L.len_(e.v("rt_"))),
                                    [L.drop(L.call("check_general_same", e.tup(ctx, path, e.v("lt_"), e.v("rt_"))))],
                                    [len_check(e.v("lt_"), e.v("rt_"))],
                                ),
                            ),
                            L.none("type"),
                        ),
                        L.call("check_same", e.tup(L.g(ctx, "errs"), path, e.v("lt_"), e.v("rt_"))),
                    ),
                ),
                e.let("out", tok(L)),
                ts(L, e.v("out"), wrap_op(e.fld(v, "left"), e.fld(e.v("lb"), "sql"))),
                ts(L, e.v("out"), e.v("token")),
                ts(L, e.v("out"), wrap_op(e.fld(v, "right"), e.fld(e.v("rb"), "sql"))),
                e.let("aopt", any_opt(L, e.v("lt_"), e.v("rt_"))),
                L.if_(
                    L.is_tag(op, NULL_CHECKS),
                    *[
                        L.if_(
                            L.and_(
                                L.is_tag(L.g(e.fld(v, null_side), "view"), ["lit_null"]),
                                L.lt(L.int_(0), L.len_(e.v(other))),
                                L.not_(any_opt(L, e.v(other))),
                            ),
                            cerr(
                                L,
                                path,
                                "Comparing a non-optional value with null using ",
                                L.call("binop_debug", op),
                                ", this is always the same result",
                            ),
                        )
                        for null_side, other in [("right", "lt_"), ("left", "rt_")]
                    ],
                ),
                e.let(
                    "res_t",
                    L.cond(
                        L.is_tag(op, NULL_CHECKS),
                        simple(L, "bool"),
                        L.cond(
                            L.is_tag(op, BOOL_OPS),
                            simple(L, "bool", e.v("aopt")),
                            L.cond(
                                L.is_tag(op, ["string_concat"]),
                                simple(L, "string", e.v("aopt")),
                                L.match(e.v("t"), "ot", [("some", e.v("ot")), ("none", simple(L, "i32"))]),
                            ),
                        ),
                    ),
                ),
                L.ret(built(L, one_bt(L, e.v("res_t")), text(L, e.v("out")))),
            )

        return [L.if_(L.is_tag(op, ["in", "not_in"]), in_branch()), other_branch()]

    L.func("do_bin_op", ("tup", "qctx", ("list", "str"), "scope", "e_bin_op"), "built", do_bin_op)

    # ---- constructors

    L.mkexpr = partial(mkexpr, L)
    for tag, spec, _ in LITS:
        L.func(tag, spec, "expr", lambda tag=tag: [L.ret(mkexpr(L, tag, e.v("arg")))])
    L.func("lit_null", "type", "expr", lambda: [L.ret(mkexpr(L, "lit_null", L.arg("type")))])
    L.func("lit_array", ("list", "expr"), "expr", lambda: [L.ret(mkexpr(L, "lit_array", e.v("arg")))])
    L.func("e_paren", "expr", "expr", lambda: [L.ret(mkexpr(L, "paren", e.v("arg")))])
    L.func("e_tuple", ("list", "expr"), "expr", lambda: [L.ret(mkexpr(L, "tuple", e.v("arg")))])
    L.func(
        "e_is_json",
        ("tup", "expr", "bool", ("opt", "json_kind"), ("opt", "bool")),
        "expr",
        lambda: [
            L.ret(
                mkexpr(
                    L,
                    "is_json",
                    L.mk(
                        "e_is_json",
                        p("expr", L.a(0)),
                        p("negated", L.a(1)),
                        p("kind", L.a(2)),
                        p("unique_keys", L.a(3)),
                    ),
                )
            )
        ],
    )
    L.func(
        "e_param",
        ("tup", "str", "type"),
        "expr",
        lambda: [L.ret(mkexpr(L, "param", L.mk("param", p("name", L.a(0)), p("type", L.a(1)))))],
    )
    L.func("e_field", "field", "expr", lambda: [L.ret(mkexpr(L, "field", L.call("field_to_ref", e.v("arg"))))])
    L.func(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            L.ret(
                L.mk(
                    "field_ref",
                    p("field_id", L.g(e.v("arg"), "key")),
                    p("table_id", L.g(L.g(e.v("arg"), "table"), "id")),
                )
            )
        ],
    )
    L.func(
        "e_field_ref",
        ("tup", "str", "str"),
        "expr",
        lambda: [L.ret(mkexpr(L, "field", L.mk("field_ref", p("field_id", L.a(1)), p("table_id", L.a(0)))))],
    )
    L.func(
        "e_bin_op",
        ("tup", "expr", "binop", "expr"),
        "expr",
        lambda: [L.ret(mkexpr(L, "bin_op", L.mk("e_bin_op", p("left", L.a(0)), p("op", L.a(1)), p("right", L.a(2)))))],
    )
    L.func(
        "e_bin_op_chain",
        ("tup", "binop", ("list", "expr")),
        "expr",
        lambda: [L.ret(mkexpr(L, "bin_op_chain", L.mk("e_bin_op_chain", p("op", L.a(0)), p("exprs", L.a(1)))))],
    )
    L.func(
        "e_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        lambda: [L.ret(mkexpr(L, "prefix_op", L.mk("e_prefix_op", p("op", L.a(0)), p("right", L.a(1)))))],
    )
    L.func(
        "e_between",
        ("tup", "expr", "bool", "expr", "expr"),
        "expr",
        lambda: [
            L.ret(
                mkexpr(
                    L,
                    "between",
                    L.mk("e_between", p("e", L.a(0)), p("negated", L.a(1)), p("low", L.a(2)), p("high", L.a(3))),
                )
            )
        ],
    )
    L.func("e_call", "e_call", "expr", lambda: [L.ret(mkexpr(L, "call", e.v("arg")))])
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
        ("tup", "expr", "type"),
        "expr",
        lambda: [L.ret(mkexpr(L, "cast", L.mk("e_cast", p("e", L.a(0)), p("type", L.a(1)))))],
    )
    L.func(
        "e_collate",
        ("tup", "expr", "str"),
        "expr",
        lambda: [L.ret(mkexpr(L, "collate", L.mk("e_collate", p("e", L.a(0)), p("collation", L.a(1)))))],
    )
    L.func("e_exists", "select", "expr", lambda: [L.ret(mkexpr(L, "exists", e.v("arg")))])
    L.func("e_select", "select", "expr", lambda: [L.ret(mkexpr(L, "select", e.v("arg")))])
    L.func(
        "e_like",
        ("tup", "expr", "expr", ("opt", "expr"), "bool"),
        "expr",
        lambda: [
            L.ret(
                mkexpr(
                    L,
                    "like",
                    L.mk("e_like", p("expr", L.a(0)), p("pattern", L.a(1)), p("escape", L.a(2)), p("ilike", L.a(3))),
                )
            )
        ],
    )
    L.func(
        "e_window",
        ("tup", "expr", ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "expr",
        lambda: [
            e.let("obs", L.call("order_bys", L.a(2))),
            L.ret(
                mkexpr(
                    L,
                    "window",
                    L.mk(
                        "e_window",
                        p("expr", L.a(0)),
                        p("partition_by", L.a(1)),
                        p("order_by", e.v("obs")),
                        p("frame", L.a(3)),
                    ),
                )
            ),
        ],
    )
    L.func(
        "fixed_offset",
        ("tup", "long", "int"),
        "fixed_offset",
        lambda: [L.ret(L.mk("fixed_offset", p("ms", L.a(0)), p("offset_minutes", L.a(1))))],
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
    L.func(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound"), ("opt", "frame_exclude")),
        "window_frame",
        lambda: [
            L.ret(L.mk("window_frame", p("end", L.a(2)), p("exclude", L.a(3)), p("start", L.a(1)), p("type", L.a(0))))
        ],
    )

    # ---- helpers.rs

    L.call_of = partial(call_of, L)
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
        "set_field",
        ("tup", "str", "field"),
        ("tup", "field", "expr"),
        lambda: [L.ret(e.tup(L.a(1), L.call("field_param", e.tup(L.a(0), L.a(1)))))],
    )

    # compute types
    L.enum("fn_opt", ["never", "any_arg", "always"])
    for tag in ["never", "any_arg", "always"]:
        L.func("fn_opt_" + tag, "()", "fn_opt", lambda tag=tag: [L.ret(L.var("fn_opt", tag))])
    cargs = L.a(2)

    ct(
        L,
        "first_opt",
        [("x", "()")],
        lambda: [*first_type(L, cargs), L.ret(one_bt(L, L.with_flag(e.v("t"), "opt", L.true())))],
    )
    ct(
        L,
        "sum",
        [("x", "()")],
        lambda: [
            *first_type(L, cargs),
            e.let(
                "st",
                L.cond(
                    L.is_tag(prim(L, e.v("t")), ["any_int", "i16", "i32", "i64", "auto"]),
                    L.mk(
                        "type_simple",
                        p("custom", e.fld(e.v("t"), "type", "custom")),
                        p("type", L.var("type_prim", "i64")),
                    ),
                    e.fld(e.v("t"), "type"),
                ),
            ),
            L.ret(one_bt(L, L.mk("type", p("arr", e.fld(e.v("t"), "arr")), p("opt", L.true()), p("type", e.v("st"))))),
        ],
    )
    ct(L, "const", [("type", "type")], lambda: [L.ret(one_bt(L, L.inner("type")))])
    ct(
        L,
        "coalesce",
        [("x", "()")],
        lambda: [
            L.cell("out_t", L.none("type")),
            L.cell("all_opt", L.true()),
            L.range_(
                L.len_(cargs),
                "i",
                e.let("apath", pp(L, L.a(1), "Arg ", L.to_s(e.v("i")))),
                e.match_of(
                    L.call("assert_scalar", e.tup(L.g(L.a(0), "errs"), e.v("apath"), L.get(cargs, e.v("i")))),
                    "at",
                    None,
                    ("none", e.seq()),
                    (
                        "some",
                        e.seq(
                            L.cset("all_opt", L.and_(L.cv("all_opt"), e.fld(e.v("at"), "opt"))),
                            L.cset(
                                "out_t",
                                L.some(
                                    "type",
                                    L.match(
                                        L.cv("out_t"),
                                        "pt",
                                        [
                                            (
                                                "some",
                                                L.call(
                                                    "check_general_same_type",
                                                    e.tup(L.a(0), e.v("apath"), e.v("pt"), e.v("at")),
                                                ),
                                            ),
                                            ("none", e.v("at")),
                                        ],
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.match_of(
                L.cv("out_t"),
                "ot",
                None,
                (
                    "none",
                    e.seq(
                        L.cerr_ctx(L.a(0), L.a(1), "coalesce requires at least one argument"), L.ret(L.new_list("bt"))
                    ),
                ),
                ("some", L.ret(one_bt(L, L.with_flag(e.v("ot"), "opt", L.cv("all_opt"))))),
            ),
        ],
    )
    ct(
        L,
        "nullif",
        [("x", "()")],
        lambda: [
            L.if_(
                L.not_(L.eq(L.len_(cargs), L.int_(2))),
                L.cerr_ctx(L.a(0), L.a(1), "nullif requires exactly 2 arguments"),
                L.ret(L.new_list("bt")),
            ),
            e.match_of(
                L.call("assert_scalar", e.tup(L.g(L.a(0), "errs"), pp(L, L.a(1), "Arg 0"), L.get(cargs, L.int_(0)))),
                "na",
                None,
                ("none", L.ret(L.new_list("bt"))),
                (
                    "some",
                    e.match_of(
                        L.call(
                            "assert_scalar", e.tup(L.g(L.a(0), "errs"), pp(L, L.a(1), "Arg 1"), L.get(cargs, L.int_(1)))
                        ),
                        "nb",
                        None,
                        ("none", L.ret(L.new_list("bt"))),
                        (
                            "some",
                            e.seq(
                                L.drop(L.call("check_general_same_type", e.tup(L.a(0), L.a(1), e.v("na"), e.v("nb")))),
                                L.ret(one_bt(L, L.with_flag(e.v("na"), "opt", L.true()))),
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )

    ct(
        L,
        "str_to_str",
        [("x", "()")],
        lambda: scalar_arg(
            L,
            cargs,
            lambda: [
                L.if_(
                    L.not_(L.is_tag(prim(L, e.v("t")), ["string", "any_null"])),
                    L.cerr_ctx(
                        L.a(0), L.a(1), "This function requires a string argument, but got ", pdebug(L, e.v("t"))
                    ),
                ),
                L.ret(one_bt(L, simple(L, "string", e.fld(e.v("t"), "opt")))),
            ],
        ),
    )
    ct(
        L,
        "length",
        [("x", "()")],
        lambda: scalar_arg(
            L,
            cargs,
            lambda: [
                L.if_(
                    L.not_(L.is_tag(prim(L, e.v("t")), ["string", "bytes", "any_null"])),
                    L.cerr_ctx(
                        L.a(0), L.a(1), "length requires a string or bytes argument, but got ", pdebug(L, e.v("t"))
                    ),
                ),
                L.ret(one_bt(L, simple(L, "i32", e.fld(e.v("t"), "opt")))),
            ],
        ),
    )
    ct(
        L,
        "abs",
        [("x", "()")],
        lambda: scalar_arg(
            L,
            cargs,
            lambda: [
                L.if_(
                    L.not_(
                        L.is_tag(
                            prim(L, e.v("t")),
                            ["any_int", "any_float", "i16", "i32", "i64", "u32", "f32", "f64", "any_null"],
                        )
                    ),
                    L.cerr_ctx(L.a(0), L.a(1), "abs requires a numeric argument, but got ", pdebug(L, e.v("t"))),
                ),
                L.ret(one_bt(L, e.v("t"))),
            ],
        ),
    )
    ct(
        L,
        "fixed",
        [("ret", "type_prim"), ("opt", "fn_opt")],
        lambda: [
            L.cell("aopt", L.false()),
            L.range_(
                L.len_(cargs),
                "i",
                e.match_of(
                    L.call(
                        "assert_scalar",
                        e.tup(L.g(L.a(0), "errs"), pp(L, L.a(1), "Arg ", L.to_s(e.v("i"))), L.get(cargs, e.v("i"))),
                    ),
                    "at",
                    None,
                    ("some", L.cset("aopt", L.or_(L.cv("aopt"), e.fld(e.v("at"), "opt")))),
                    ("none", e.seq()),
                ),
            ),
            L.ret(
                one_bt(
                    L,
                    L.mk(
                        "type",
                        p("arr", L.false()),
                        p(
                            "opt",
                            L.match(
                                L.inner("opt"),
                                "_",
                                [("never", L.false()), ("any_arg", L.cv("aopt")), ("always", L.true())],
                            ),
                        ),
                        p("type", L.mk("type_simple", p("custom", L.none("str")), p("type", L.inner("ret")))),
                    ),
                )
            ),
        ],
    )
    ct(
        L,
        "same_as_first",
        [("x", "()")],
        lambda: [
            L.cell("aopt", L.false()),
            L.cell("first", L.none("type")),
            L.range_(
                L.len_(cargs),
                "i",
                e.match_of(
                    L.call(
                        "assert_scalar",
                        e.tup(L.g(L.a(0), "errs"), pp(L, L.a(1), "Arg ", L.to_s(e.v("i"))), L.get(cargs, e.v("i"))),
                    ),
                    "at",
                    None,
                    (
                        "some",
                        e.seq(
                            L.cset("aopt", L.or_(L.cv("aopt"), e.fld(e.v("at"), "opt"))),
                            L.if_(L.not_(L.is_some(L.cv("first"))), L.cset("first", L.some("type", e.v("at")))),
                        ),
                    ),
                    ("none", e.seq()),
                ),
            ),
            e.match_of(
                L.cv("first"),
                "ft",
                None,
                (
                    "none",
                    e.seq(
                        L.cerr_ctx(L.a(0), L.a(1), "This function requires at least one argument"),
                        L.ret(L.new_list("bt")),
                    ),
                ),
                ("some", L.ret(one_bt(L, L.with_flag(e.v("ft"), "opt", L.cv("aopt"))))),
            ),
        ],
    )

    for fname in ["avg", "max", "min"]:
        L.func(
            "fn_" + fname,
            "expr",
            "expr",
            lambda fname=fname: [L.ret(call_of(L, L.s(fname), L.new_list("expr", e.v("arg")), ct_new(L, "first_opt")))],
        )
    L.func(
        "fn_sum",
        "expr",
        "expr",
        lambda: [L.ret(call_of(L, L.s("sum"), L.new_list("expr", e.v("arg")), ct_new(L, "sum")))],
    )
    L.func(
        "fn_count",
        "expr",
        "expr",
        lambda: [
            L.ret(
                call_of(
                    L, L.s("count"), L.new_list("expr", e.v("arg")), ct_new(L, "const", p("type", simple(L, "i64")))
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
                call_of(
                    L,
                    L.s("count"),
                    L.new_list("expr", e.v("arg")),
                    ct_new(L, "const", p("type", simple(L, "i64"))),
                    L.true(),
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
                L.ret(call_of(L, L.s(fname), L.new_list("expr"), ct_new(L, "const", p("type", simple(L, "i64")))))
            ],
        )
    L.func(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(call_of(L, L.s("coalesce"), e.v("arg"), ct_new(L, "coalesce")))],
    )
    L.func(
        "fn_nullif",
        ("tup", "expr", "expr"),
        "expr",
        lambda: [L.ret(call_of(L, L.s("nullif"), L.new_list("expr", L.a(0), L.a(1)), ct_new(L, "nullif")))],
    )
    L.func(
        "fn_str_to_str",
        ("tup", "str", "expr"),
        "expr",
        lambda: [L.ret(call_of(L, L.a(0), L.new_list("expr", L.a(1)), ct_new(L, "str_to_str")))],
    )
    L.func(
        "fn_length",
        "expr",
        "expr",
        lambda: [L.ret(call_of(L, L.s("length"), L.new_list("expr", e.v("arg")), ct_new(L, "length")))],
    )
    L.func(
        "fn_abs",
        "expr",
        "expr",
        lambda: [L.ret(call_of(L, L.s("abs"), L.new_list("expr", e.v("arg")), ct_new(L, "abs")))],
    )
    L.func(
        "fn_fixed",
        ("tup", "str", ("list", "expr"), "type_prim", "fn_opt"),
        "expr",
        lambda: [L.ret(call_of(L, L.a(0), L.a(1), ct_new(L, "fixed", p("ret", L.a(2)), p("opt", L.a(3)))))],
    )
    L.func(
        "fn_same_as_first",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [L.ret(call_of(L, L.a(0), L.a(1), ct_new(L, "same_as_first")))],
    )
    L.func(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [L.ret(L.up(ct_new(L, "const", p("type", e.v("arg"))), "compute_type"))],
    )
