"""good-ormning-sqlite.atz, expression part: the crate's `sqlite/query/expr.rs` (the expression tree, its type
checking and SQL text) and `sqlite/query/helpers.rs` (expression shortcuts and the function result-type rules).

An expression is an `expr` object over the union `expr_view` (`view(())`), so trees nest through the object type. A
call's result type comes from a `compute_type` object (the crate's `ComputeType` closure): the interface's
`compute((ctx, path, args))` takes the query context, the error path and the argument types and yields the result
type; the helper functions make the crate's rules, and a user implements the interface for their own functions.
"""

from functools import partial

from ..eco_mb import entry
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
COMPARE_TOKENS = {
    "equals": "=",
    "not_equals": "<>",
    "less_than": "<",
    "less_than_equal_to": "<=",
    "greater_than": ">",
    "greater_than_equal_to": ">=",
    "is": "is",
    "is_not": "is not",
    "is_distinct_from": "is distinct from",
    "is_not_distinct_from": "is not distinct from",
}
NULL_CHECKS = ["is", "is_not", "is_distinct_from", "is_not_distinct_from"]
OTHER_TOKENS = {
    "plus": "+",
    "minus": "-",
    "multiply": "*",
    "divide": "/",
    "and": "and",
    "or": "or",
    "like": "like",
    "string_concat": "||",
    "mod": "%",
    "bitwise_and": "&",
    "bitwise_or": "|",
    "bitwise_shift_left": "<<",
    "bitwise_shift_right": ">>",
    "glob": "glob",
    "regexp": "regexp",
    "match": "match",
}
ARITH = [
    "plus",
    "minus",
    "multiply",
    "divide",
    "mod",
    "bitwise_and",
    "bitwise_or",
    "bitwise_xor",
    "bitwise_shift_left",
    "bitwise_shift_right",
]
ORDERS = [
    ("asc", "asc"),
    ("desc", "desc"),
    ("asc_nulls_first", "asc nulls first"),
    ("asc_nulls_last", "asc nulls last"),
    ("desc_nulls_first", "desc nulls first"),
    ("desc_nulls_last", "desc nulls last"),
]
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
    ("lit_utctime_ms", "long", "utctime_ms"),
    ("lit_utctime_s", "long", "utctime_s"),
]
INTS = ["any_int", "auto", "i16", "i32", "i64", "u32"]
FLOATS = ["any_float", "f32", "f64"]


def declare(L):
    builder, mb = L.builder, L.module_builder
    L.enum("binop", [t for t, _ in BINOPS])
    L.enum("prefix_op", [t for t, _, _ in PREFIX_OPS])
    L.enum("order", [t for t, _ in ORDERS])
    L.enum("parent", ["other", "comparison", "in_list"])
    L.enum("frame_exclude", ["current_row", "group", "no_others", "ties"])
    L.enum("frame_type", ["groups", "range", "rows"])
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
    L.record("e_like", [("expr", "expr"), ("pattern", "expr"), ("escape", ("opt", "expr")), ("glob", "bool")])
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
            ("like", "e_like"),
            ("lit_array", ("list", "expr")),
            ("lit_null", "type_simple"),
            *[(tag, spec) for tag, spec, _ in LITS],
            ("param", "param"),
            ("paren", "expr"),
            ("prefix_op", "e_prefix_op"),
            ("select", "select"),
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
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(d)) for t, d in BINOPS]))],
    )
    L.func(
        "prefix_op_debug",
        "prefix_op",
        "str",
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(d)) for t, d, _ in PREFIX_OPS]))],
    )
    L.func(
        "order_sql", "order", "str", lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(s)) for t, s in ORDERS]))]
    )

    # ---- scopes, the context

    L.obj("scope", [("entries", ("list", "bt")), ("index", ("map", "str", "int_box"))])

    L.func(
        "scope_new",
        "()",
        "scope",
        lambda: [
            L.ret(L.new("scope", entry("entries", L.new_list("bt")), entry("index", L.new_map("str", "int_box"))))
        ],
    )
    L.func(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            builder.let("k", bkey(L, L.a(1))),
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
            builder.let("k", bkey(L, L.a(1))),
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
    L.func(
        "scope_opt_all",
        "scope",
        None,
        lambda: [
            L.range_(
                L.len_(L.g(builder.use("arg"), "entries")),
                "i",
                builder.let("x", L.get(L.g(builder.use("arg"), "entries"), builder.use("i"))),
                L.lset(
                    L.g(builder.use("arg"), "entries"),
                    builder.use("i"),
                    L.mk(
                        "bt",
                        entry("binding", builder.field(builder.use("x"), "binding")),
                        entry("type", L.with_flag(builder.field(builder.use("x"), "type"), "opt", L.true())),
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
                L.if_(
                    L.eq(builder.field(builder.use("f"), "field_id"), L.a(1)),
                    L.ret(L.some("field_info", builder.use("f"))),
                ),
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
    L.method("qctx", "set_errs", "errs", None, lambda: [L.lset(L.inner("errs_cell"), L.int_(0), builder.use("arg"))])
    L.method("qctx", "set_parent", "parent", None, lambda: [mb.set(L.inner("expr_parent"), builder.use("arg"))])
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
                    entry("outer", L.new_list("scope")),
                    entry("outer_len", L.int_(0)),
                    entry("args", L.new_list("param")),
                    entry("arg_index", L.new_map("str", "int_box")),
                    entry("table_aliases", L.new_map("str", "str")),
                    entry("tables", L.a(1)),
                )
            )
        ],
    )

    # ---- types

    L.func(
        "unify_types",
        ("tup", "type_prim", "type_prim"),
        ("opt", "type_prim"),
        lambda: [
            builder.let("l", L.a(0)),
            builder.let("r", L.a(1)),
            L.if_(
                L.call("prim_eq", builder.tuple(builder.use("l"), builder.use("r"))),
                L.ret(L.some("type_prim", builder.use("l"))),
            ),
            L.if_(
                L.or_(
                    L.and_(L.is_tag(builder.use("l"), ["auto"]), L.is_tag(builder.use("r"), ["i64"])),
                    L.and_(L.is_tag(builder.use("l"), ["i64"]), L.is_tag(builder.use("r"), ["auto"])),
                ),
                L.ret(L.some("type_prim", builder.use("l"))),
            ),
            L.if_(L.is_tag(builder.use("l"), ["any_null"]), L.ret(L.some("type_prim", builder.use("r")))),
            L.if_(L.is_tag(builder.use("r"), ["any_null"]), L.ret(L.some("type_prim", builder.use("l")))),
            L.if_(
                L.and_(L.is_tag(builder.use("l"), ["any_float"]), L.is_tag(builder.use("r"), FLOATS)),
                L.ret(L.some("type_prim", builder.use("r"))),
            ),
            L.if_(
                L.and_(L.is_tag(builder.use("r"), ["any_float"]), L.is_tag(builder.use("l"), FLOATS)),
                L.ret(L.some("type_prim", builder.use("l"))),
            ),
            L.if_(
                L.and_(L.is_tag(builder.use("l"), ["any_int"]), L.is_tag(builder.use("r"), FLOATS)),
                L.ret(L.some("type_prim", builder.use("r"))),
            ),
            L.if_(
                L.and_(L.is_tag(builder.use("r"), ["any_int"]), L.is_tag(builder.use("l"), FLOATS)),
                L.ret(L.some("type_prim", builder.use("l"))),
            ),
            L.if_(
                L.and_(L.is_tag(builder.use("l"), ["any_int"]), L.is_tag(builder.use("r"), INTS)),
                L.ret(L.some("type_prim", builder.use("r"))),
            ),
            L.if_(
                L.and_(L.is_tag(builder.use("r"), ["any_int"]), L.is_tag(builder.use("l"), INTS)),
                L.ret(L.some("type_prim", builder.use("l"))),
            ),
            L.ret(L.none("type_prim")),
        ],
    )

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
                err(L, L.a(0), L.a(1), "Expected scalar expression but got ", L.to_s(L.len_(L.a(2))), " fields"),
                L.ret(L.none("type")),
            ),
            L.ret(L.some("type", builder.field(L.get(L.a(2), L.int_(0)), "type"))),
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
                L.call("unify_types", builder.tuple(prim(L, builder.use("l")), prim(L, builder.use("r")))),
                "u",
                None,
                (
                    "none",
                    builder.sequence(
                        cerr(
                            L,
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
                        L.if_(
                            L.not_(
                                L.eq(builder.field(builder.use("l"), "arr"), builder.field(builder.use("r"), "arr"))
                            ),
                            cerr(
                                L,
                                L.a(1),
                                "Operator arms types don't match: left is ",
                                an(L, builder.field(builder.use("l"), "arr")),
                                "an array and right is ",
                                an(L, builder.field(builder.use("r"), "arr")),
                                "an array",
                            ),
                        ),
                        builder.let(
                            "base",
                            L.cond(
                                L.call("prim_eq", builder.tuple(builder.use("u"), prim(L, builder.use("l")))),
                                builder.use("l"),
                                builder.use("r"),
                            ),
                        ),
                        builder.let(
                            "custom",
                            L.match(
                                builder.field(builder.use("base"), "type", "custom"),
                                "bc",
                                [
                                    ("some", L.some("str", builder.use("bc"))),
                                    (
                                        "none",
                                        L.match(
                                            builder.field(builder.use("l"), "type", "custom"),
                                            "lc2",
                                            [
                                                ("some", L.some("str", builder.use("lc2"))),
                                                ("none", builder.field(builder.use("r"), "type", "custom")),
                                            ],
                                        ),
                                    ),
                                ],
                            ),
                        ),
                        L.ret(
                            L.mk(
                                "type",
                                entry("arr", builder.field(builder.use("base"), "arr")),
                                entry(
                                    "opt",
                                    L.or_(
                                        builder.field(builder.use("l"), "opt"), builder.field(builder.use("r"), "opt")
                                    ),
                                ),
                                entry(
                                    "type",
                                    L.mk(
                                        "type_simple",
                                        entry("custom", builder.use("custom")),
                                        entry("type", prim(L, builder.use("base"))),
                                    ),
                                ),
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
                        L.mk(
                            "bt",
                            entry("binding", builder.field(L.get(builder.use("l"), L.int_(0)), "binding")),
                            entry(
                                "type",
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
                    L.mk(
                        "bt",
                        entry("binding", builder.field(L.get(builder.use("l"), builder.use("i")), "binding")),
                        entry(
                            "type",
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
            ),
            L.ret(builder.use("out")),
        ],
    )
    L.func(
        "check_general_same_type_assignable",
        ("tup", "errs", ("list", "str"), "type", "type", "bool"),
        None,
        lambda: [
            builder.let("l", L.a(2)),
            builder.let("r", L.a(3)),
            L.if_(
                L.not_(
                    L.is_some(
                        L.call("unify_types", builder.tuple(prim(L, builder.use("l")), prim(L, builder.use("r"))))
                    )
                ),
                err(
                    L,
                    L.a(0),
                    L.a(1),
                    "Expression has type ",
                    pdebug(L, builder.use("r")),
                    " which is not assignable to ",
                    pdebug(L, builder.use("l")),
                ),
            ),
            builder.let("r_null", L.is_tag(prim(L, builder.use("r")), ["any_null"])),
            L.if_(
                L.and_(
                    L.not_(
                        L.call(
                            "opt_str_eq",
                            builder.tuple(
                                builder.field(builder.use("l"), "type", "custom"),
                                builder.field(builder.use("r"), "type", "custom"),
                            ),
                        )
                    ),
                    L.not_(builder.use("r_null")),
                    L.not_(L.and_(L.a(4), L.is_tag(builder.field(builder.use("r"), "type", "custom"), ["none"]))),
                ),
                err(
                    L,
                    L.a(0),
                    L.a(1),
                    "Expression has custom type ",
                    opt_debug(L, builder.field(builder.use("r"), "type", "custom")),
                    " which is not assignable to custom type ",
                    opt_debug(L, builder.field(builder.use("l"), "type", "custom")),
                ),
            ),
            L.if_(
                L.and_(
                    L.not_(L.eq(builder.field(builder.use("l"), "arr"), builder.field(builder.use("r"), "arr"))),
                    L.not_(builder.use("r_null")),
                ),
                err(
                    L,
                    L.a(0),
                    L.a(1),
                    "Expression is ",
                    an(L, builder.field(builder.use("r"), "arr")),
                    "an array but destination is ",
                    an(L, builder.field(builder.use("l"), "arr")),
                    "an array",
                ),
            ),
            L.if_(
                L.and_(L.not_(builder.field(builder.use("l"), "opt")), builder.field(builder.use("r"), "opt")),
                err(L, L.a(0), L.a(1), "Expression is optional but destination is not"),
            ),
        ],
    )
    lit_tags = [t for t, _, _ in LITS] + ["lit_null"]
    L.func(
        "is_sql_literal",
        "expr",
        "bool",
        lambda: [
            L.ret(
                L.match(
                    L.g(builder.use("arg"), "view"),
                    "v",
                    [
                        *[(t, L.true()) for t in lit_tags],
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
    L.func(
        "check_assignable",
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
                        "check_general_same_type_assignable",
                        builder.tuple(
                            L.a(0),
                            L.a(1),
                            L.a(2),
                            builder.use("r"),
                            L.match(
                                L.a(4),
                                "src",
                                [("some", L.call("is_sql_literal", builder.use("src"))), ("none", L.false())],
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
            L.drop(L.call("check_general_same", builder.tuple(L.a(0), L.a(1), L.a(2), one_bt(L, simple(L, "bool")))))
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
        """`table.field` (the crate's `{}.{}` of the table id and the field's SQL name)."""
        return [
            builder.let("aliases", L.g(ctx, "table_aliases")),
            builder.let(
                "real_table",
                L.cond(
                    builder.call_method(builder.use("aliases"), "has", builder.field(v, "table_id")),
                    builder.call_method(builder.use("aliases"), "get", builder.field(v, "table_id")),
                    builder.field(v, "table_id"),
                ),
            ),
            field_sql(L, ctx, v, builder.call_method(L.g(ctx, "tables"), "has", builder.use("real_table"))),
            tid(L, builder.use("out"), builder.field(v, "table_id")),
            ts(L, builder.use("out"), "."),
            tid(L, builder.use("out"), builder.use("sql_field")),
        ]

    def lit_array_case():
        v = builder.use("v")
        return builder.sequence(
            L.if_(
                L.not_(L.is_tag(builder.use("parent"), ["comparison", "in_list"])),
                cerr(L, path, "SQLite doesn't have arrays; lists can only be used with `in` or for comparing rows"),
            ),
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), "("),
            builder.let("types", L.new_list("bt")),
            L.cell("i", L.int_(0)),
            L.each(
                v,
                "el",
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, builder.use("out"), ",")),
                L.if_(
                    L.is_tag(builder.use("parent"), ["in_list"]), L.m(ctx, "set_parent", L.var("parent", "comparison"))
                ),
                builder.let("b", build(L, ctx, path, scope, builder.use("el"))),
                ts(L, builder.use("out"), builder.field(builder.use("b"), "sql")),
                L.each(
                    builder.field(builder.use("b"), "type"),
                    "x",
                    L.push(
                        builder.use("types"),
                        L.mk(
                            "bt",
                            entry(
                                "binding",
                                L.cond(
                                    L.eq(builder.field(builder.use("x"), "binding", "id"), L.s("")),
                                    L.mk(
                                        "binding",
                                        entry("id", L.cat("_", L.to_s(L.cv("i")))),
                                        entry("table_id", builder.field(builder.use("x"), "binding", "table_id")),
                                    ),
                                    builder.field(builder.use("x"), "binding"),
                                ),
                            ),
                            entry("type", builder.field(builder.use("x"), "type")),
                        ),
                    ),
                ),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            ts(L, builder.use("out"), ")"),
            L.ret(built(L, builder.use("types"), text(L, builder.use("out")))),
        )

    L.order_list_into = partial(order_list, L, ctx, path, scope)

    lit_cases = {
        "lit_bool": lambda v: lit(L, "bool", L.cond(v, L.s("1"), L.s("0"))),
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
        "lit_bytes": lambda v: lit(L, "bytes", L.cat("x'", L.call("bytes_hex", v), "'")),
        "lit_utctime_s": lambda v: lit(L, "utctime_s", L.to_s(v)),
        "lit_utctime_ms": lambda v: lit(L, "utctime_ms", L.cat("'", L.call("utc_ms_text", v), "'")),
        "lit_fixed_offset_time": lambda v: lit(
            L,
            "fixed_offset_time",
            L.cat(
                "'",
                L.call("rfc3339_text", builder.tuple(builder.field(v, "ms"), builder.field(v, "offset_minutes"))),
                "'",
            ),
        ),
    }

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
                        L.ret(
                            built(
                                L,
                                one_bt(
                                    L, L.mk("type", entry("arr", L.false()), entry("opt", L.true()), entry("type", v))
                                ),
                                L.s("null"),
                            )
                        ),
                    ),
                    *[(tag, fn(v)) for tag, fn in lit_cases.items()],
                    (
                        "param",
                        param_case(
                            L,
                            ctx,
                            path,
                            scope,
                            lambda: L.cond(
                                builder.field(builder.use("t"), "arr"),
                                L.cat("rarray(?", builder.use("n"), ")"),
                                L.cat("?", builder.use("n")),
                            ),
                        ),
                    ),
                    ("field", field_case(L, ctx, path, scope, field_qualified)),
                    (
                        "bin_op",
                        L.ret(
                            L.call(
                                "do_bin_op",
                                builder.tuple(
                                    ctx,
                                    pp(L, path, "Bin op ", L.call("binop_debug", builder.field(v, "op"))),
                                    scope,
                                    builder.field(v, "op"),
                                    L.new_list("expr", builder.field(v, "left"), builder.field(v, "right")),
                                ),
                            )
                        ),
                    ),
                    (
                        "bin_op_chain",
                        L.ret(
                            L.call(
                                "do_bin_op",
                                builder.tuple(
                                    ctx,
                                    pp(L, path, "Bin op chain ", L.call("binop_debug", builder.field(v, "op"))),
                                    scope,
                                    builder.field(v, "op"),
                                    builder.field(v, "exprs"),
                                ),
                            )
                        ),
                    ),
                    (
                        "prefix_op",
                        prefix_case(
                            L,
                            ctx,
                            path,
                            scope,
                            lambda v: ("Prefix op ", L.call("prefix_op_debug", builder.field(v, "op"))),
                        ),
                    ),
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
                            "cast (",
                            "as",
                            lambda v: L.call("to_sql_type", prim(L, builder.field(v, "type"))),
                        ),
                    ),
                    ("exists", exists_case(L, ctx, path, scope)),
                    ("collate", collate_case(L, ctx, path, scope)),
                    ("like", like_case(L, ctx, path, scope, "glob")),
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
        op = L.a(3)
        exprs = L.a(4)

        def n_err():
            return builder.sequence(
                cerr(L, path, "Operator ", L.call("binop_debug", op), " requires exactly 2 operands"),
                L.ret(empty_built(L)),
            )

        def bool_res(opt):
            return built(L, one_bt(L, simple(L, "bool", opt)), text(L, builder.use("out")))

        def in_branch():
            return builder.sequence(
                L.if_(L.not_(L.eq(L.len_(exprs), L.int_(2))), n_err()),
                builder.let("token", L.cond(L.is_tag(op, ["in"]), L.s("in"), L.s("not in"))),
                L.m(ctx, "set_parent", L.var("parent", "comparison")),
                builder.let("lb", build(L, ctx, pp(L, path, "Operand 0"), scope, L.get(exprs, L.int_(0)))),
                builder.let("rx", L.get(exprs, L.int_(1))),
                builder.let(
                    "arr_param",
                    L.match(
                        L.g(builder.use("rx"), "view"),
                        "rv",
                        [
                            (
                                "param",
                                L.cond(
                                    builder.field(builder.use("rv"), "type", "arr"),
                                    L.some("expr", builder.use("rx")),
                                    L.none("expr"),
                                ),
                            ),
                            (
                                "lit_array",
                                L.cond(
                                    L.eq(L.len_(builder.use("rv")), L.int_(1)),
                                    L.match(
                                        L.g(L.get(builder.use("rv"), L.int_(0)), "view"),
                                        "rv0",
                                        [
                                            (
                                                "param",
                                                L.cond(
                                                    builder.field(builder.use("rv0"), "type", "arr"),
                                                    L.some("expr", L.get(builder.use("rv"), L.int_(0))),
                                                    L.none("expr"),
                                                ),
                                            )
                                        ],
                                        L.none("expr"),
                                    ),
                                    L.none("expr"),
                                ),
                            ),
                        ],
                        L.none("expr"),
                    ),
                ),
                builder.let("out", tok(L)),
                builder.match_of(
                    builder.use("arr_param"),
                    "ap",
                    None,
                    (
                        "some",
                        builder.sequence(
                            builder.let("rb", build(L, ctx, pp(L, path, "Operand 1"), scope, builder.use("ap"))),
                            *in_array_check(L, ctx, path),
                            ts(L, builder.use("out"), builder.field(builder.use("lb"), "sql")),
                            ts(L, builder.use("out"), builder.use("token")),
                            ts(L, builder.use("out"), "(select value from"),
                            ts(L, builder.use("out"), builder.field(builder.use("rb"), "sql")),
                            ts(L, builder.use("out"), ")"),
                            L.ret(bool_res(any_opt(L, builder.field(builder.use("lb"), "type")))),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
                L.m(ctx, "set_parent", L.var("parent", "in_list")),
                builder.let("rb", build(L, ctx, pp(L, path, "Operand 1"), scope, builder.use("rx"))),
                *in_set_check(
                    L,
                    ctx,
                    path,
                    lambda: cerr(
                        L,
                        path,
                        "Operator ",
                        L.call("binop_debug", op),
                        " arms record type lengths don't match: left has ",
                        L.to_s(L.len_(builder.use("lt_"))),
                        " fields and right has ",
                        L.to_s(L.len_(builder.use("rt_"))),
                    ),
                ),
                ts(L, builder.use("out"), builder.field(builder.use("lb"), "sql")),
                ts(L, builder.use("out"), builder.use("token")),
                ts(L, builder.use("out"), builder.field(builder.use("rb"), "sql")),
                L.ret(bool_res(any_opt(L, builder.use("lt_"), builder.use("rt_")))),
            )

        def compare_branch():
            return builder.sequence(
                L.if_(L.not_(L.eq(L.len_(exprs), L.int_(2))), n_err()),
                builder.let("token", L.match(op, "_", [(t, L.s(tk)) for t, tk in COMPARE_TOKENS.items()], L.s(""))),
                L.m(ctx, "set_parent", L.var("parent", "comparison")),
                builder.let("lb", build(L, ctx, pp(L, path, "Operand 0"), scope, L.get(exprs, L.int_(0)))),
                L.m(ctx, "set_parent", L.var("parent", "comparison")),
                builder.let("rb", build(L, ctx, pp(L, path, "Operand 1"), scope, L.get(exprs, L.int_(1)))),
                builder.let("lt_", builder.field(builder.use("lb"), "type")),
                builder.let("rt_", builder.field(builder.use("rb"), "type")),
                L.if_(
                    L.and_(L.lt(L.int_(0), L.len_(builder.use("lt_"))), L.lt(L.int_(0), L.len_(builder.use("rt_")))),
                    L.ifel(
                        L.eq(L.len_(builder.use("lt_")), L.len_(builder.use("rt_"))),
                        [
                            L.drop(
                                L.call(
                                    "check_general_same",
                                    builder.tuple(ctx, path, builder.use("lt_"), builder.use("rt_")),
                                )
                            )
                        ],
                        [
                            cerr(
                                L,
                                path,
                                "Operator ",
                                L.call("binop_debug", op),
                                " arms record type lengths don't match: left has ",
                                L.to_s(L.len_(builder.use("lt_"))),
                                " fields and right has ",
                                L.to_s(L.len_(builder.use("rt_"))),
                            )
                        ],
                    ),
                ),
                builder.let("is_null_check", L.is_tag(op, NULL_CHECKS)),
                L.if_(
                    builder.use("is_null_check"),
                    *[
                        L.if_(
                            L.and_(
                                L.is_tag(L.g(L.get(exprs, L.int_(side)), "view"), ["lit_null"]),
                                L.lt(L.int_(0), L.len_(builder.use(other))),
                                L.not_(any_opt(L, builder.use(other))),
                            ),
                            cerr(
                                L,
                                path,
                                "Comparing a non-optional value with null using ",
                                L.call("binop_debug", op),
                                ", this is always the same result",
                            ),
                        )
                        for side, other in [(1, "lt_"), (0, "rt_")]
                    ],
                ),
                builder.let("out", tok(L)),
                ts(L, builder.use("out"), builder.field(builder.use("lb"), "sql")),
                ts(L, builder.use("out"), builder.use("token")),
                ts(L, builder.use("out"), builder.field(builder.use("rb"), "sql")),
                L.ret(
                    bool_res(
                        L.and_(L.not_(builder.use("is_null_check")), any_opt(L, builder.use("lt_"), builder.use("rt_")))
                    )
                ),
            )

        def other_branch():
            return builder.sequence(
                L.if_(
                    L.is_tag(op, ["bitwise_xor"]),
                    cerr(L, path, "SQLite has no bitwise xor operator"),
                    L.ret(empty_built(L)),
                ),
                builder.let("token", L.match(op, "_", [(t, L.s(tk)) for t, tk in OTHER_TOKENS.items()], L.s(""))),
                builder.let("out", tok(L)),
                L.cell("out_t", L.none("type")),
                L.cell("aopt", L.false()),
                L.cell("i", L.int_(0)),
                L.each(
                    exprs,
                    "ox",
                    builder.module_builder.labeled(
                        "opnd",
                        builder.sequence(
                            L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, builder.use("out"), builder.use("token"))),
                            builder.let("opath", pp(L, path, "Operand ", L.to_s(L.cv("i")))),
                            L.cset("i", L.add(L.cv("i"), L.int_(1))),
                            builder.let("ob", build(L, ctx, builder.use("opath"), scope, builder.use("ox"))),
                            builder.let(
                                "osql",
                                L.cond(
                                    L.is_tag(L.g(builder.use("ox"), "view"), ["bin_op", "bin_op_chain"]),
                                    L.cat("( ", builder.field(builder.use("ob"), "sql"), " )"),
                                    builder.field(builder.use("ob"), "sql"),
                                ),
                            ),
                            builder.match_of(
                                L.call(
                                    "assert_scalar",
                                    builder.tuple(
                                        L.g(ctx, "errs"), builder.use("opath"), builder.field(builder.use("ob"), "type")
                                    ),
                                ),
                                "got",
                                None,
                                ("none", builder.module_builder.return_label("opnd")),
                                (
                                    "some",
                                    builder.sequence(
                                        L.cset("aopt", L.or_(L.cv("aopt"), builder.field(builder.use("got"), "opt"))),
                                        L.if_(
                                            L.is_tag(op, ARITH),
                                            L.if_(
                                                L.not_(
                                                    L.and_(
                                                        L.not_(
                                                            L.is_tag(
                                                                prim(L, builder.use("got")),
                                                                ["any_null", "any_int", "i32", "i64", "auto"],
                                                            )
                                                        ),
                                                        L.not_(L.is_tag(op, ["plus", "minus", "multiply", "divide"])),
                                                    )
                                                ),
                                                L.if_(
                                                    L.not_(
                                                        L.is_tag(
                                                            prim(L, builder.use("got")),
                                                            [
                                                                "any_null",
                                                                "any_int",
                                                                "i32",
                                                                "i64",
                                                                "any_float",
                                                                "f32",
                                                                "f64",
                                                                "auto",
                                                            ],
                                                        )
                                                    ),
                                                    cerr(
                                                        L,
                                                        builder.use("opath"),
                                                        "Arithmetic/Bitwise operator ",
                                                        L.call("binop_debug", op),
                                                        " not supported for type ",
                                                        pdebug(L, builder.use("got")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        L.if_(
                                            L.and_(
                                                L.is_tag(op, ["and", "or"]),
                                                L.not_(L.is_tag(prim(L, builder.use("got")), ["any_null", "bool"])),
                                            ),
                                            cerr(
                                                L,
                                                builder.use("opath"),
                                                "Logical operator ",
                                                L.call("binop_debug", op),
                                                " not supported for type ",
                                                pdebug(L, builder.use("got")),
                                            ),
                                        ),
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
                                                                builder.tuple(
                                                                    ctx, path, builder.use("pt"), builder.use("got")
                                                                ),
                                                            ),
                                                        ),
                                                        ("none", builder.use("got")),
                                                    ],
                                                ),
                                            ),
                                        ),
                                        ts(L, builder.use("out"), builder.use("osql")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "res_t",
                    L.cond(
                        L.is_tag(op, ["like", "glob", "regexp", "match"]),
                        simple(L, "bool", L.cv("aopt")),
                        L.cond(
                            L.is_tag(op, ["string_concat"]),
                            simple(L, "string", L.cv("aopt")),
                            L.match(L.cv("out_t"), "ot", [("some", builder.use("ot")), ("none", simple(L, "i32"))]),
                        ),
                    ),
                ),
                L.ret(built(L, one_bt(L, builder.use("res_t")), text(L, builder.use("out")))),
            )

        return [
            L.if_(L.is_tag(op, ["in", "not_in"]), in_branch()),
            L.if_(L.is_tag(op, list(COMPARE_TOKENS)), compare_branch()),
            other_branch(),
        ]

    L.func("do_bin_op", ("tup", "qctx", ("list", "str"), "scope", "binop", ("list", "expr")), "built", do_bin_op)

    # ---- constructors

    L.mkexpr = partial(mkexpr, L)
    for tag, spec, _ in LITS:
        L.func(tag, spec, "expr", lambda tag=tag: [L.ret(mkexpr(L, tag, builder.use("arg")))])
    L.func("lit_null", "type", "expr", lambda: [L.ret(mkexpr(L, "lit_null", L.arg("type")))])
    L.func("lit_array", ("list", "expr"), "expr", lambda: [L.ret(mkexpr(L, "lit_array", builder.use("arg")))])
    L.func("e_paren", "expr", "expr", lambda: [L.ret(mkexpr(L, "paren", builder.use("arg")))])
    L.func(
        "e_param",
        ("tup", "str", "type"),
        "expr",
        lambda: [L.ret(mkexpr(L, "param", L.mk("param", entry("name", L.a(0)), entry("type", L.a(1)))))],
    )
    L.func("e_field", "field", "expr", lambda: [L.ret(mkexpr(L, "field", L.call("field_to_ref", builder.use("arg"))))])
    L.func(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            L.ret(
                L.mk(
                    "field_ref",
                    entry("field_id", L.g(builder.use("arg"), "key")),
                    entry("table_id", L.g(L.g(builder.use("arg"), "table"), "id")),
                )
            )
        ],
    )
    L.func(
        "e_field_ref",
        ("tup", "str", "str"),
        "expr",
        lambda: [L.ret(mkexpr(L, "field", L.mk("field_ref", entry("field_id", L.a(1)), entry("table_id", L.a(0)))))],
    )
    L.func(
        "e_bin_op",
        ("tup", "expr", "binop", "expr"),
        "expr",
        lambda: [
            L.ret(
                mkexpr(
                    L, "bin_op", L.mk("e_bin_op", entry("left", L.a(0)), entry("op", L.a(1)), entry("right", L.a(2)))
                )
            )
        ],
    )
    L.func(
        "e_bin_op_chain",
        ("tup", "binop", ("list", "expr")),
        "expr",
        lambda: [L.ret(mkexpr(L, "bin_op_chain", L.mk("e_bin_op_chain", entry("op", L.a(0)), entry("exprs", L.a(1)))))],
    )
    L.func(
        "e_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        lambda: [L.ret(mkexpr(L, "prefix_op", L.mk("e_prefix_op", entry("op", L.a(0)), entry("right", L.a(1)))))],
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
                    L.mk(
                        "e_between",
                        entry("e", L.a(0)),
                        entry("negated", L.a(1)),
                        entry("low", L.a(2)),
                        entry("high", L.a(3)),
                    ),
                )
            )
        ],
    )
    L.func("e_call", "e_call", "expr", lambda: [L.ret(mkexpr(L, "call", builder.use("arg")))])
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
        ("tup", "expr", "type"),
        "expr",
        lambda: [L.ret(mkexpr(L, "cast", L.mk("e_cast", entry("e", L.a(0)), entry("type", L.a(1)))))],
    )
    L.func(
        "e_collate",
        ("tup", "expr", "str"),
        "expr",
        lambda: [L.ret(mkexpr(L, "collate", L.mk("e_collate", entry("e", L.a(0)), entry("collation", L.a(1)))))],
    )
    L.func("e_exists", "select", "expr", lambda: [L.ret(mkexpr(L, "exists", builder.use("arg")))])
    L.func("e_select", "select", "expr", lambda: [L.ret(mkexpr(L, "select", builder.use("arg")))])
    L.func(
        "e_like",
        ("tup", "expr", "expr", ("opt", "expr"), "bool"),
        "expr",
        lambda: [
            L.ret(
                mkexpr(
                    L,
                    "like",
                    L.mk(
                        "e_like",
                        entry("expr", L.a(0)),
                        entry("pattern", L.a(1)),
                        entry("escape", L.a(2)),
                        entry("glob", L.a(3)),
                    ),
                )
            )
        ],
    )
    L.func(
        "e_window",
        ("tup", "expr", ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "expr",
        lambda: [
            builder.let("obs", L.call("order_bys", L.a(2))),
            L.ret(
                mkexpr(
                    L,
                    "window",
                    L.mk(
                        "e_window",
                        entry("expr", L.a(0)),
                        entry("partition_by", L.a(1)),
                        entry("order_by", builder.use("obs")),
                        entry("frame", L.a(3)),
                    ),
                )
            ),
        ],
    )
    L.func(
        "fixed_offset",
        ("tup", "long", "int"),
        "fixed_offset",
        lambda: [L.ret(L.mk("fixed_offset", entry("ms", L.a(0)), entry("offset_minutes", L.a(1))))],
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
    L.func(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound"), ("opt", "frame_exclude")),
        "window_frame",
        lambda: [
            L.ret(
                L.mk(
                    "window_frame",
                    entry("end", L.a(2)),
                    entry("exclude", L.a(3)),
                    entry("start", L.a(1)),
                    entry("type", L.a(0)),
                )
            )
        ],
    )

    # ---- helpers.rs

    L.call_of = partial(call_of, L)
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
            "expr_field_" + name,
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
        "set_field",
        ("tup", "str", "field"),
        ("tup", "field", "expr"),
        lambda: [L.ret(builder.tuple(L.a(1), L.call("field_param", builder.tuple(L.a(0), L.a(1)))))],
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
        lambda: [*first_type(L, cargs), L.ret(one_bt(L, L.with_flag(builder.use("t"), "opt", L.true())))],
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
                builder.let("apath", pp(L, L.a(1), "Arg ", L.to_s(builder.use("i")))),
                builder.match_of(
                    L.call(
                        "assert_scalar",
                        builder.tuple(L.g(L.a(0), "errs"), builder.use("apath"), L.get(cargs, builder.use("i"))),
                    ),
                    "at",
                    None,
                    ("none", builder.sequence()),
                    (
                        "some",
                        builder.sequence(
                            L.cset("all_opt", L.and_(L.cv("all_opt"), builder.field(builder.use("at"), "opt"))),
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
                                                    builder.tuple(
                                                        L.a(0),
                                                        builder.use("apath"),
                                                        builder.use("pt"),
                                                        builder.use("at"),
                                                    ),
                                                ),
                                            ),
                                            ("none", builder.use("at")),
                                        ],
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                L.cv("out_t"),
                "ot",
                None,
                (
                    "none",
                    builder.sequence(
                        L.cerr_ctx(L.a(0), L.a(1), "coalesce requires at least one argument"), L.ret(L.new_list("bt"))
                    ),
                ),
                ("some", L.ret(one_bt(L, L.with_flag(builder.use("ot"), "opt", L.cv("all_opt"))))),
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
            builder.match_of(
                L.call(
                    "assert_scalar", builder.tuple(L.g(L.a(0), "errs"), pp(L, L.a(1), "Arg 0"), L.get(cargs, L.int_(0)))
                ),
                "na",
                None,
                ("none", L.ret(L.new_list("bt"))),
                (
                    "some",
                    builder.match_of(
                        L.call(
                            "assert_scalar",
                            builder.tuple(L.g(L.a(0), "errs"), pp(L, L.a(1), "Arg 1"), L.get(cargs, L.int_(1))),
                        ),
                        "nb",
                        None,
                        ("none", L.ret(L.new_list("bt"))),
                        (
                            "some",
                            builder.sequence(
                                L.drop(
                                    L.call(
                                        "check_general_same_type",
                                        builder.tuple(L.a(0), L.a(1), builder.use("na"), builder.use("nb")),
                                    )
                                ),
                                L.ret(one_bt(L, L.with_flag(builder.use("na"), "opt", L.true()))),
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
                    L.not_(L.is_tag(prim(L, builder.use("t")), ["string", "any_null"])),
                    L.cerr_ctx(
                        L.a(0),
                        L.a(1),
                        "This function requires a string argument, but got ",
                        pdebug(L, builder.use("t")),
                    ),
                ),
                L.ret(one_bt(L, simple(L, "string", builder.field(builder.use("t"), "opt")))),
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
                    L.not_(L.is_tag(prim(L, builder.use("t")), ["string", "bytes", "any_null"])),
                    L.cerr_ctx(
                        L.a(0),
                        L.a(1),
                        "length requires a string or bytes argument, but got ",
                        pdebug(L, builder.use("t")),
                    ),
                ),
                L.ret(one_bt(L, simple(L, "i64", builder.field(builder.use("t"), "opt")))),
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
                            prim(L, builder.use("t")),
                            ["any_int", "any_float", "i16", "i32", "i64", "u32", "f32", "f64", "any_null"],
                        )
                    ),
                    L.cerr_ctx(
                        L.a(0), L.a(1), "abs requires a numeric argument, but got ", pdebug(L, builder.use("t"))
                    ),
                ),
                L.ret(one_bt(L, builder.use("t"))),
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
                builder.match_of(
                    L.call(
                        "assert_scalar",
                        builder.tuple(
                            L.g(L.a(0), "errs"),
                            pp(L, L.a(1), "Arg ", L.to_s(builder.use("i"))),
                            L.get(cargs, builder.use("i")),
                        ),
                    ),
                    "at",
                    None,
                    ("some", L.cset("aopt", L.or_(L.cv("aopt"), builder.field(builder.use("at"), "opt")))),
                    ("none", builder.sequence()),
                ),
            ),
            L.ret(
                one_bt(
                    L,
                    L.mk(
                        "type",
                        entry("arr", L.false()),
                        entry(
                            "opt",
                            L.match(
                                L.inner("opt"),
                                "_",
                                [("never", L.false()), ("any_arg", L.cv("aopt")), ("always", L.true())],
                            ),
                        ),
                        entry(
                            "type", L.mk("type_simple", entry("custom", L.none("str")), entry("type", L.inner("ret")))
                        ),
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
                builder.match_of(
                    L.call(
                        "assert_scalar",
                        builder.tuple(
                            L.g(L.a(0), "errs"),
                            pp(L, L.a(1), "Arg ", L.to_s(builder.use("i"))),
                            L.get(cargs, builder.use("i")),
                        ),
                    ),
                    "at",
                    None,
                    (
                        "some",
                        builder.sequence(
                            L.cset("aopt", L.or_(L.cv("aopt"), builder.field(builder.use("at"), "opt"))),
                            L.if_(L.not_(L.is_some(L.cv("first"))), L.cset("first", L.some("type", builder.use("at")))),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
            ),
            builder.match_of(
                L.cv("first"),
                "ft",
                None,
                (
                    "none",
                    builder.sequence(
                        L.cerr_ctx(L.a(0), L.a(1), "This function requires at least one argument"),
                        L.ret(L.new_list("bt")),
                    ),
                ),
                ("some", L.ret(one_bt(L, L.with_flag(builder.use("ft"), "opt", L.cv("aopt"))))),
            ),
        ],
    )
    ct(
        L,
        "as_utc",
        [("x", "()")],
        lambda: [
            builder.let("arg1", L.get(cargs, L.int_(1))),
            L.if_(
                L.lt(L.int_(0), L.len_(builder.use("arg1"))),
                L.if_(
                    L.not_(
                        L.is_tag(
                            prim(L, builder.field(L.get(builder.use("arg1"), L.int_(0)), "type")), ["fixed_offset_time"]
                        )
                    ),
                    L.cerr_ctx(
                        L.a(0),
                        L.a(1),
                        "This method only operates on fixed-offset timestamps, but the argument is of type ",
                        pdebug(L, builder.field(L.get(builder.use("arg1"), L.int_(0)), "type")),
                    ),
                ),
            ),
            L.ret(one_bt(L, simple(L, "utctime_ms"))),
        ],
    )

    for fname in ["avg", "max", "min", "sum"]:
        L.func(
            "fn_" + fname,
            "expr",
            "expr",
            lambda fname=fname: [
                L.ret(call_of(L, L.s(fname), L.new_list("expr", builder.use("arg")), ct_new(L, "first_opt")))
            ],
        )
    L.func(
        "fn_count",
        "expr",
        "expr",
        lambda: [
            L.ret(
                call_of(
                    L,
                    L.s("count"),
                    L.new_list("expr", builder.use("arg")),
                    ct_new(L, "const", entry("type", simple(L, "i64"))),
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
                    L.new_list("expr", builder.use("arg")),
                    ct_new(L, "const", entry("type", simple(L, "i64"))),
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
                L.ret(call_of(L, L.s(fname), L.new_list("expr"), ct_new(L, "const", entry("type", simple(L, "i64")))))
            ],
        )
    L.func(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [L.ret(call_of(L, L.s("coalesce"), builder.use("arg"), ct_new(L, "coalesce")))],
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
        lambda: [L.ret(call_of(L, L.s("length"), L.new_list("expr", builder.use("arg")), ct_new(L, "length")))],
    )
    L.func(
        "fn_abs",
        "expr",
        "expr",
        lambda: [L.ret(call_of(L, L.s("abs"), L.new_list("expr", builder.use("arg")), ct_new(L, "abs")))],
    )
    L.func(
        "fn_fixed",
        ("tup", "str", ("list", "expr"), "type_prim", "fn_opt"),
        "expr",
        lambda: [L.ret(call_of(L, L.a(0), L.a(1), ct_new(L, "fixed", entry("ret", L.a(2)), entry("opt", L.a(3)))))],
    )
    L.func(
        "fn_same_as_first",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [L.ret(call_of(L, L.a(0), L.a(1), ct_new(L, "same_as_first")))],
    )
    L.func(
        "as_utc",
        "expr",
        "expr",
        lambda: [
            L.ret(
                call_of(
                    L,
                    L.s("strftime"),
                    L.new_list("expr", L.call("lit_string", L.s("%Y-%m-%d %H:%M:%f")), builder.use("arg")),
                    ct_new(L, "as_utc"),
                )
            )
        ],
    )
    L.func(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [L.ret(L.up(ct_new(L, "const", entry("type", builder.use("arg"))), "compute_type"))],
    )
    for tag in [
        "any_float",
        "any_int",
        "any_null",
        "auto",
        "bool",
        "bytes",
        "f32",
        "f64",
        "fixed_offset_time",
        "i16",
        "i32",
        "i64",
        "string",
        "u32",
        "utctime_ms",
        "utctime_s",
    ]:
        L.func("prim_" + tag, "()", "type_prim", lambda tag=tag: [L.ret(L.var("type_prim", tag))])
