"""good-ormning-pg.atz, expression part: the crate's `pg/query/expr.rs` (the expression tree, its type checking and
SQL text) and `pg/query/helpers.rs` (expression shortcuts and the function result-type rules).

An expression is an `expr` object over the union `expr_view` (`view(())`), so trees nest through the object type. A
call's result type comes from a `compute_type` object (the crate's `ComputeType` closure): the interface's
`compute((ctx, path, args))` takes the query context, the error path and the argument types and yields the result
type; the helper functions make the crate's rules, and a user implements the interface for their own functions.
"""

from functools import partial

from ..eco_mb import entry
from .common import text, tokens_push_identifier, new_tokens, tokens_push
from .expr_common import (
    PREFIX_OPERATORS,
    negation_unless,
    any_optional,
    between_case,
    binding_key,
    build,
    built,
    call_case,
    call_of,
    case_case,
    cast_case,
    context_error,
    chain_body,
    collate_case,
    compute_type,
    compute_type_new,
    empty_binding,
    empty_built,
    error,
    exists_case,
    field_case,
    field_ref_debug,
    field_sql,
    first_type,
    frame_bound_build,
    in_array_check,
    in_set_check,
    like_case,
    literal,
    make_expr,
    one_binding_type,
    option_debug,
    order_list,
    parameter_case,
    parenthesis_case,
    primitive_debug,
    path_push,
    prefix_case,
    primitive,
    quote_string,
    row_body,
    scalar_argument,
    select_case,
    simple,
    window_case,
    window_frame_build,
)

BINARY_OPERATORS = [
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
# the operators whose operands may be rows (`is_tuple_compare`)
COMPARE_OPERATORS = [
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
BOOLEAN_OPERATORS = [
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
LITERALS = [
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
SQL_LITERALS = [tag for tag, _, _ in LITERALS] + ["lit_null"]


def declare(library):
    builder, module_builder = library.builder, library.module_builder
    library.enum("bin_op", [tag for tag, _ in BINARY_OPERATORS])
    library.enum("prefix_op", [tag for tag, _, _ in PREFIX_OPERATORS])
    library.enum("order", [tag for tag, _ in ORDERS])
    library.enum("parent", ["other", "comparison", "in_list"])
    library.enum("frame_exclude", ["current_row", "group", "no_others", "ties"])
    library.enum("frame_type", ["groups", "range", "rows"])
    library.enum("json_kind", JSON_KINDS)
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
    library.record(
        "window_frame",
        [
            ("end", ("opt", "frame_bound")),
            ("exclude", ("opt", "frame_exclude")),
            ("start", "frame_bound"),
            ("type", "frame_type"),
        ],
    )
    library.record("binding", [("id", "str"), ("table_id", "str")])
    library.record("binding_type", [("binding", "binding"), ("type", "type")])
    library.record("built", [("type", ("list", "binding_type")), ("sql", "str")])
    library.record("field_ref", [("field_id", "str"), ("table_id", "str")])
    library.record("param", [("name", "str"), ("type", "type")])
    library.record("order_by", [("expr", "expr"), ("order", "order")])
    library.record("fixed_offset", [("ms", "long"), ("offset_minutes", "int")])
    library.record("expr_between", [("e", "expr"), ("negated", "bool"), ("low", "expr"), ("high", "expr")])
    library.record("expr_bin_op", [("left", "expr"), ("op", "bin_op"), ("right", "expr")])
    library.record("expr_bin_op_chain", [("op", "bin_op"), ("exprs", ("list", "expr"))])
    library.record(
        "expr_call",
        [
            ("func", "str"),
            ("args", ("list", "expr")),
            ("compute_type", "compute_type"),
            ("filter", ("opt", "expr")),
            ("distinct", "bool"),
            ("order_by", ("list", "order_by")),
        ],
    )
    library.record("case_branch", [("cond", "expr"), ("res", "expr")])
    library.record(
        "expr_case", [("operand", ("opt", "expr")), ("conditions", ("list", "case_branch")), ("else_", ("opt", "expr"))]
    )
    library.record("expr_cast", [("e", "expr"), ("type", "type")])
    library.record("expr_collate", [("e", "expr"), ("collation", "str")])
    library.record(
        "expr_is_json",
        [("expr", "expr"), ("negated", "bool"), ("kind", ("opt", "json_kind")), ("unique_keys", ("opt", "bool"))],
    )
    library.record("expr_like", [("expr", "expr"), ("pattern", "expr"), ("escape", ("opt", "expr")), ("ilike", "bool")])
    library.record("expr_prefix_op", [("op", "prefix_op"), ("right", "expr")])
    library.record(
        "expr_window",
        [
            ("expr", "expr"),
            ("partition_by", ("list", "expr")),
            ("order_by", ("list", "order_by")),
            ("frame", ("opt", "window_frame")),
        ],
    )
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
            ("field", "field_ref"),
            ("is_json", "expr_is_json"),
            ("like", "expr_like"),
            ("lit_array", ("list", "expr")),
            ("lit_null", "type_simple"),
            *[(tag, spec) for tag, spec, _ in LITERALS],
            ("param", "param"),
            ("paren", "expr"),
            ("prefix_op", "expr_prefix_op"),
            ("select", "select"),
            ("tuple", ("list", "expr")),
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

    # ---- enum constructors and names
    for name, tags in [
        ("bin_op", [tag for tag, _ in BINARY_OPERATORS]),
        ("prefix_op", [tag for tag, _, _ in PREFIX_OPERATORS]),
        ("order", [tag for tag, _ in ORDERS]),
        ("frame_exclude", ["current_row", "group", "no_others", "ties"]),
        ("frame_type", ["groups", "range", "rows"]),
        ("json_kind", JSON_KINDS),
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
                library.match(builder.use("arg"), "_", [(tag, library.s(debug)) for tag, debug in BINARY_OPERATORS])
            )
        ],
    )
    library.func(
        "prefix_op_debug",
        "prefix_op",
        "str",
        lambda: [
            library.ret(
                library.match(builder.use("arg"), "_", [(tag, library.s(debug)) for tag, debug, _ in PREFIX_OPERATORS])
            )
        ],
    )
    library.func(
        "order_sql",
        "order",
        "str",
        lambda: [library.ret(library.match(builder.use("arg"), "_", [(tag, library.s(sql)) for tag, sql in ORDERS]))],
    )

    # ---- scopes, the context

    library.obj("scope", [("entries", ("list", "binding_type")), ("index", ("map", "str", "int_box"))])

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
    library.func(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            builder.let("key", binding_key(library, library.a(1))),
            builder.let(
                "entry", library.mk("binding_type", entry("binding", library.a(1)), entry("type", library.a(2)))
            ),
            library.ifel(
                builder.call_method(library.g(library.a(0), "index"), "has", builder.use("key")),
                [
                    library.list_set(
                        library.g(library.a(0), "entries"),
                        module_builder.as_(
                            builder.call_method(library.g(library.a(0), "index"), "get", builder.use("key")),
                            module_builder.types_int(),
                        ),
                        builder.use("entry"),
                    )
                ],
                [
                    builder.call_method(
                        library.g(library.a(0), "index"),
                        "put",
                        builder.tuple(
                            builder.use("key"),
                            module_builder.as_(
                                library.len_(library.g(library.a(0), "entries")), library.type_lowered("int_box")
                            ),
                        ),
                    ),
                    library.push(library.g(library.a(0), "entries"), builder.use("entry")),
                ],
            ),
        ],
    )
    library.func(
        "scope_get",
        ("tup", "scope", "binding"),
        ("opt", "type"),
        lambda: [
            builder.let("key", binding_key(library, library.a(1))),
            library.if_(
                builder.call_method(library.g(library.a(0), "index"), "has", builder.use("key")),
                library.ret(
                    library.some(
                        "type",
                        builder.field(
                            library.get(
                                library.g(library.a(0), "entries"),
                                module_builder.as_(
                                    builder.call_method(library.g(library.a(0), "index"), "get", builder.use("key")),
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
            builder.let("clone", library.call("scope_new")),
            library.each(
                library.g(builder.use("arg"), "entries"),
                "entry",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("clone"),
                        builder.field(builder.use("entry"), "binding"),
                        builder.field(builder.use("entry"), "type"),
                    ),
                ),
            ),
            library.ret(builder.use("clone")),
        ],
    )
    library.func(
        "scope_option_all",
        "scope",
        None,
        lambda: [
            library.range_(
                library.len_(library.g(builder.use("arg"), "entries")),
                "i",
                builder.let("entry", library.get(library.g(builder.use("arg"), "entries"), builder.use("i"))),
                library.list_set(
                    library.g(builder.use("arg"), "entries"),
                    builder.use("i"),
                    library.mk(
                        "binding_type",
                        entry("binding", builder.field(builder.use("entry"), "binding")),
                        entry(
                            "type",
                            library.with_flag(builder.field(builder.use("entry"), "type"), "opt", library.true()),
                        ),
                    ),
                ),
            )
        ],
    )
    library.record("field_info", [("field_id", "str"), ("sql_name", "str"), ("type", "type")])
    library.obj("table_info", [("sql_name", "str"), ("fields", ("list", "field_info"))])
    library.func(
        "table_info_field",
        ("tup", "table_info", "str"),
        ("opt", "field_info"),
        lambda: [
            library.each(
                library.g(library.a(0), "fields"),
                "field",
                library.if_(
                    library.eq(builder.field(builder.use("field"), "field_id"), library.a(1)),
                    library.ret(library.some("field_info", builder.use("field"))),
                ),
            ),
            library.ret(library.none("field_info")),
        ],
    )
    library.obj(
        "query_context",
        [
            ("errs_cell", ("list", "errs")),
            ("expr_parent", "parent"),
            ("outer", ("list", "scope")),
            ("outer_length", "int"),
            ("args", ("list", "param")),
            ("arg_index", ("map", "str", "int_box")),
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
                    entry("outer", library.new_list("scope")),
                    entry("outer_length", library.int_(0)),
                    entry("args", library.new_list("param")),
                    entry("arg_index", library.new_map("str", "int_box")),
                    entry("table_aliases", library.new_map("str", "str")),
                    entry("tables", library.a(1)),
                )
            )
        ],
    )

    # ---- types (`unify_types` is in pg_schema)

    library.empty_binding = partial(empty_binding, library)
    library.one_binding_type = partial(one_binding_type, library)
    library.simple = partial(simple, library)
    library.path_push = partial(path_push, library)
    library.context_error = partial(context_error, library)
    library.context_error_in = lambda query_context, path_, *message: error(
        library, library.g(query_context, "errs"), path_, *message
    )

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
    # the crate's `unified_type(left, right, unified)`
    library.func(
        "unified_type",
        ("tup", "type", "type", "type_prim"),
        "type",
        lambda: [
            builder.let("left", library.a(0)),
            builder.let("right", library.a(1)),
            library.if_(
                library.call("primitive_equal", builder.tuple(library.a(2), primitive(library, builder.use("left")))),
                library.ret(builder.use("left")),
            ),
            library.if_(
                library.call("primitive_equal", builder.tuple(library.a(2), primitive(library, builder.use("right")))),
                library.ret(builder.use("right")),
            ),
            library.ret(
                library.mk(
                    "type",
                    entry("arr", builder.field(builder.use("left"), "arr")),
                    entry("opt", builder.field(builder.use("left"), "opt")),
                    entry(
                        "type",
                        library.mk(
                            "type_simple",
                            entry(
                                "custom",
                                library.match(
                                    builder.field(builder.use("left"), "type", "custom"),
                                    "left_custom",
                                    [
                                        ("some", library.some("str", builder.use("left_custom"))),
                                        ("none", builder.field(builder.use("right"), "type", "custom")),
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

    def array_mismatch(errors, path_, left, right):
        return library.if_(
            library.not_(library.eq(builder.field(left, "arr"), builder.field(right, "arr"))),
            error(
                library,
                errors,
                path_,
                "Operator arms types don't match: left is ",
                negation_unless(library, builder.field(left, "arr")),
                "an array and right is ",
                negation_unless(library, builder.field(right, "arr")),
                "an array",
            ),
        )

    def unified_optional(left, right, primitive):
        return [
            builder.let("unified_result", library.call("unified_type", builder.tuple(left, right, primitive))),
            library.ret(
                library.with_flag(
                    builder.use("unified_result"),
                    "opt",
                    library.or_(builder.field(left, "opt"), builder.field(right, "opt")),
                )
            ),
        ]

    library.func(
        "check_general_same_type",
        ("tup", "query_context", ("list", "str"), "type", "type"),
        "type",
        lambda: [
            builder.let("left", library.a(2)),
            builder.let("right", library.a(3)),
            builder.match_of(
                library.call(
                    "unify_types",
                    builder.tuple(primitive(library, builder.use("left")), primitive(library, builder.use("right"))),
                ),
                "unified",
                None,
                (
                    "none",
                    builder.sequence(
                        context_error(
                            library,
                            library.a(1),
                            "Operator arms types don't match: left has type ",
                            primitive_debug(library, builder.use("left")),
                            " and right has ",
                            primitive_debug(library, builder.use("right")),
                        ),
                        library.ret(builder.use("left")),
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
                                                library.eq(builder.use("left_custom"), builder.use("right_custom"))
                                            ),
                                            context_error(
                                                library,
                                                library.a(1),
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
                        array_mismatch(
                            library.g(library.a(0), "errs"), library.a(1), builder.use("left"), builder.use("right")
                        ),
                        *unified_optional(builder.use("left"), builder.use("right"), builder.use("unified")),
                    ),
                ),
            ),
        ],
    )
    # the crate's `check_same` (binary operator operands)
    library.func(
        "check_same",
        ("tup", "errs", ("list", "str"), ("list", "binding_type"), ("list", "binding_type")),
        ("opt", "type"),
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar", builder.tuple(library.a(0), path_push(library, library.a(1), "Left"), library.a(2))
                ),
                "left",
                None,
                ("none", library.ret(library.none("type"))),
                (
                    "some",
                    builder.match_of(
                        library.call(
                            "assert_scalar",
                            builder.tuple(library.a(0), path_push(library, library.a(1), "Right"), library.a(3)),
                        ),
                        "right",
                        None,
                        ("none", library.ret(library.none("type"))),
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
                                        library.a(0),
                                        library.a(1),
                                        "Operator arms custom types don't match: left has type ",
                                        option_debug(library, builder.field(builder.use("left"), "type", "custom")),
                                        " and right has ",
                                        option_debug(library, builder.field(builder.use("right"), "type", "custom")),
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
                                                library.a(0),
                                                library.a(1),
                                                "Operator arms types don't match: left has type ",
                                                primitive_debug(library, builder.use("left")),
                                                " and right has ",
                                                primitive_debug(library, builder.use("right")),
                                            ),
                                            library.ret(library.some("type", builder.use("left"))),
                                        ),
                                    ),
                                    (
                                        "some",
                                        builder.sequence(
                                            array_mismatch(
                                                library.a(0), library.a(1), builder.use("left"), builder.use("right")
                                            ),
                                            builder.let(
                                                "unified_result",
                                                library.call(
                                                    "unified_type",
                                                    builder.tuple(
                                                        builder.use("left"),
                                                        builder.use("right"),
                                                        builder.use("unified"),
                                                    ),
                                                ),
                                            ),
                                            library.ret(
                                                library.some(
                                                    "type",
                                                    library.with_flag(
                                                        builder.use("unified_result"),
                                                        "opt",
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
    library.func(
        "check_general_same",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type"), ("list", "binding_type")),
        ("list", "binding_type"),
        lambda: [
            builder.let("left", library.a(2)),
            builder.let("right", library.a(3)),
            library.if_(
                library.not_(library.eq(library.len_(builder.use("left")), library.len_(builder.use("right")))),
                context_error(
                    library,
                    library.a(1),
                    "Operator arms record type lengths don't match: left has ",
                    library.to_s(library.len_(builder.use("left"))),
                    " fields and right has ",
                    library.to_s(library.len_(builder.use("right"))),
                ),
                library.ret(builder.use("left")),
            ),
            library.if_(
                library.and_(
                    library.eq(library.len_(builder.use("left")), library.int_(1)),
                    library.eq(library.len_(builder.use("right")), library.int_(1)),
                ),
                library.ret(
                    library.new_list(
                        "binding_type",
                        library.mk(
                            "binding_type",
                            entry(
                                "binding", builder.field(library.get(builder.use("left"), library.int_(0)), "binding")
                            ),
                            entry(
                                "type",
                                library.call(
                                    "check_general_same_type",
                                    builder.tuple(
                                        library.a(0),
                                        library.a(1),
                                        builder.field(library.get(builder.use("left"), library.int_(0)), "type"),
                                        builder.field(library.get(builder.use("right"), library.int_(0)), "type"),
                                    ),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.let("out", library.new_list("binding_type")),
            library.range_(
                library.len_(builder.use("left")),
                "i",
                library.push(
                    builder.use("out"),
                    library.mk(
                        "binding_type",
                        entry("binding", builder.field(library.get(builder.use("left"), builder.use("i")), "binding")),
                        entry(
                            "type",
                            library.call(
                                "check_general_same_type",
                                builder.tuple(
                                    library.a(0),
                                    path_push(library, library.a(1), "Record pair ", library.to_s(builder.use("i"))),
                                    builder.field(library.get(builder.use("left"), builder.use("i")), "type"),
                                    builder.field(library.get(builder.use("right"), builder.use("i")), "type"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )
    library.func(
        "check_general_same_type_assignable",
        ("tup", "errs", ("list", "str"), "type", "type", "bool"),
        None,
        lambda: [
            builder.let("destination_type", library.a(2)),
            builder.let("expression_type", library.a(3)),
            library.if_(
                library.not_(
                    library.is_some(
                        library.call(
                            "unify_types",
                            builder.tuple(
                                primitive(library, builder.use("destination_type")),
                                primitive(library, builder.use("expression_type")),
                            ),
                        )
                    )
                ),
                error(
                    library,
                    library.a(0),
                    library.a(1),
                    "Expression has type ",
                    primitive_debug(library, builder.use("expression_type")),
                    " which is not assignable to ",
                    primitive_debug(library, builder.use("destination_type")),
                ),
            ),
            builder.let(
                "expression_null", library.is_tag(primitive(library, builder.use("expression_type")), ["any_null"])
            ),
            library.if_(
                library.and_(
                    library.not_(
                        library.call(
                            "option_string_equal",
                            builder.tuple(
                                builder.field(builder.use("destination_type"), "type", "custom"),
                                builder.field(builder.use("expression_type"), "type", "custom"),
                            ),
                        )
                    ),
                    library.not_(builder.use("expression_null")),
                    library.not_(
                        library.and_(
                            library.a(4),
                            library.is_tag(builder.field(builder.use("expression_type"), "type", "custom"), ["none"]),
                        )
                    ),
                ),
                error(
                    library,
                    library.a(0),
                    library.a(1),
                    "Expression has custom type ",
                    option_debug(library, builder.field(builder.use("expression_type"), "type", "custom")),
                    " which is not assignable to custom type ",
                    option_debug(library, builder.field(builder.use("destination_type"), "type", "custom")),
                ),
            ),
            library.if_(
                library.and_(
                    library.not_(
                        library.eq(
                            builder.field(builder.use("destination_type"), "arr"),
                            builder.field(builder.use("expression_type"), "arr"),
                        )
                    ),
                    library.not_(builder.use("expression_null")),
                ),
                error(
                    library,
                    library.a(0),
                    library.a(1),
                    "Expression is ",
                    negation_unless(library, builder.field(builder.use("expression_type"), "arr")),
                    "an array but destination is ",
                    negation_unless(library, builder.field(builder.use("destination_type"), "arr")),
                    "an array",
                ),
            ),
            library.if_(
                library.and_(
                    library.not_(builder.field(builder.use("destination_type"), "opt")),
                    builder.field(builder.use("expression_type"), "opt"),
                ),
                error(library, library.a(0), library.a(1), "Expression is optional but destination is not"),
            ),
        ],
    )
    library.func(
        "is_sql_literal",
        "expr",
        "bool",
        lambda: [
            library.ret(
                library.match(
                    library.g(builder.use("arg"), "view"),
                    "payload",
                    [
                        *[(tag, library.true()) for tag in SQL_LITERALS],
                        (
                            "lit_array",
                            library.block_value(
                                library.each(
                                    builder.use("payload"),
                                    "element",
                                    library.if_(
                                        library.not_(library.call("is_sql_literal", builder.use("element"))),
                                        library.ret(library.false()),
                                    ),
                                ),
                                library.true(),
                            ),
                        ),
                        ("paren", library.call("is_sql_literal", builder.use("payload"))),
                        (
                            "prefix_op",
                            library.cond(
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
    library.func(
        "check_assignable",
        ("tup", "errs", ("list", "str"), "type", ("list", "binding_type"), ("opt", "expr")),
        None,
        lambda: [
            builder.match_of(
                library.call("assert_scalar", builder.tuple(library.a(0), library.a(1), library.a(3))),
                "expression_type",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.call(
                        "check_general_same_type_assignable",
                        builder.tuple(
                            library.a(0),
                            library.a(1),
                            library.a(2),
                            builder.use("expression_type"),
                            library.match(
                                library.a(4),
                                "value_expr",
                                [
                                    ("some", library.call("is_sql_literal", builder.use("value_expr"))),
                                    ("none", library.false()),
                                ],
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
                    "assert_scalar", builder.tuple(library.g(library.a(0), "errs"), library.a(1), library.a(2))
                ),
                "scalar_type",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.if_(
                        library.not_(library.is_tag(primitive(library, builder.use("scalar_type")), ["bool"])),
                        context_error(
                            library,
                            library.a(1),
                            "Expected bool but type is non-bool: got ",
                            primitive_debug(library, builder.use("scalar_type")),
                        ),
                    ),
                ),
            )
        ],
    )

    # ---- building

    library.build = partial(build, library)

    library.built = partial(built, library)

    library.empty_built = partial(empty_built, library)

    library.new_tokens, library.tokens_push, library.tokens_push_identifier, library.text = (
        partial(new_tokens, library),
        partial(tokens_push, library),
        partial(tokens_push_identifier, library),
        partial(text, library),
    )

    library.any_optional = partial(any_optional, library)
    context, path, scope = library.a(0), library.a(1), library.a(2)

    library.field_ref_debug = partial(field_ref_debug, library)

    def field_qualified(payload):
        """`table.field`, the table's SQL name unless aliased."""
        return [
            builder.let("aliases", library.g(context, "table_aliases")),
            builder.let(
                "is_alias", builder.call_method(builder.use("aliases"), "has", builder.field(payload, "table_id"))
            ),
            builder.let(
                "real_table",
                library.cond(
                    builder.use("is_alias"),
                    builder.call_method(builder.use("aliases"), "get", builder.field(payload, "table_id")),
                    builder.field(payload, "table_id"),
                ),
            ),
            builder.let(
                "has_info", builder.call_method(library.g(context, "tables"), "has", builder.use("real_table"))
            ),
            builder.let(
                "sql_table",
                library.cond(
                    library.and_(builder.use("has_info"), library.not_(builder.use("is_alias"))),
                    library.g(
                        builder.call_method(library.g(context, "tables"), "get", builder.use("real_table")), "sql_name"
                    ),
                    builder.field(payload, "table_id"),
                ),
            ),
            field_sql(library, context, payload, builder.use("has_info")),
            tokens_push_identifier(library, builder.use("out"), builder.use("sql_table")),
            tokens_push(library, builder.use("out"), "."),
            tokens_push_identifier(library, builder.use("out"), builder.use("sql_field")),
        ]

    def literal_array_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "array ["),
            builder.let("element_types", library.new_list(("list", "binding_type"))),
            library.cell("i", library.int_(0)),
            library.each(
                payload,
                "element",
                library.if_(
                    library.lt(library.int_(0), library.cell_value("i")), tokens_push(library, builder.use("out"), ",")
                ),
                builder.let(
                    "element_built",
                    build(
                        library,
                        context,
                        path_push(library, path, "Array element ", library.to_s(library.cell_value("i"))),
                        scope,
                        builder.use("element"),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("element_built"), "sql")),
                library.push(builder.use("element_types"), builder.field(builder.use("element_built"), "type")),
                library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
            ),
            tokens_push(library, builder.use("out"), "]"),
            library.cell("out_type", library.none(("list", "binding_type"))),
            library.range_(
                library.len_(builder.use("element_types")),
                "j",
                builder.let("element_type", library.get(builder.use("element_types"), builder.use("j"))),
                library.cell_set(
                    "out_type",
                    library.some(
                        ("list", "binding_type"),
                        library.match(
                            library.cell_value("out_type"),
                            "previous",
                            [
                                (
                                    "some",
                                    library.call(
                                        "check_general_same",
                                        builder.tuple(
                                            context,
                                            path_push(library, path, "Array element ", library.to_s(builder.use("j"))),
                                            builder.use("previous"),
                                            builder.use("element_type"),
                                        ),
                                    ),
                                ),
                                ("none", builder.use("element_type")),
                            ],
                        ),
                    ),
                ),
            ),
            builder.let("array_types", library.new_list("binding_type")),
            builder.match_of(
                library.cell_value("out_type"),
                "common_types",
                None,
                (
                    "some",
                    library.each(
                        builder.use("common_types"),
                        "common_type",
                        library.push(
                            builder.use("array_types"),
                            library.mk(
                                "binding_type",
                                entry("binding", builder.field(builder.use("common_type"), "binding")),
                                entry(
                                    "type",
                                    library.with_flag(
                                        builder.field(builder.use("common_type"), "type"), "arr", library.true()
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                ("none", builder.sequence()),
            ),
            library.ret(built(library, builder.use("array_types"), text(library, builder.use("out")))),
        )

    def tuple_case():
        payload = builder.use("payload")
        return builder.sequence(
            library.if_(
                library.not_(library.is_tag(builder.use("parent"), ["comparison", "in_list"])),
                context_error(library, path, "Row values can only be used with `in` or for comparing rows"),
            ),
            *row_body(library, context, path, scope, payload),
        )

    library.order_list_into = partial(order_list, library, context, path, scope)

    def wrap_operator(operand, sql):
        """The SQL of `operand`, in parentheses when it's an operator (to preserve the tree structure)."""
        return library.cond(
            library.is_tag(library.g(operand, "view"), ["bin_op", "bin_op_chain"]), library.cat("( ", sql, " )"), sql
        )

    def is_json_case():
        payload = builder.use("payload")
        return builder.sequence(
            builder.let("is_json_path", path_push(library, path, "Is json")),
            builder.let(
                "operand_built",
                build(library, context, builder.use("is_json_path"), scope, builder.field(payload, "expr")),
            ),
            library.cell("operand_optional", library.false()),
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.g(context, "errs"),
                        builder.use("is_json_path"),
                        builder.field(builder.use("operand_built"), "type"),
                    ),
                ),
                "operand_type",
                None,
                (
                    "some",
                    builder.sequence(
                        library.drop(
                            library.call(
                                "check_general_same_type",
                                builder.tuple(
                                    context,
                                    builder.use("is_json_path"),
                                    builder.use("operand_type"),
                                    simple(library, "string"),
                                ),
                            )
                        ),
                        library.cell_set("operand_optional", builder.field(builder.use("operand_type"), "opt")),
                    ),
                ),
                ("none", builder.sequence()),
            ),
            builder.let("out", new_tokens(library)),
            tokens_push(
                library,
                builder.use("out"),
                wrap_operator(builder.field(payload, "expr"), builder.field(builder.use("operand_built"), "sql")),
            ),
            tokens_push(library, builder.use("out"), "is"),
            library.if_(builder.field(payload, "negated"), tokens_push(library, builder.use("out"), "not")),
            tokens_push(library, builder.use("out"), "json"),
            builder.match_of(
                builder.field(payload, "kind"),
                "json_kind",
                builder.sequence(),
                (
                    "some",
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.match(builder.use("json_kind"), "_", [(kind, library.s(kind)) for kind in JSON_KINDS]),
                    ),
                ),
            ),
            builder.match_of(
                builder.field(payload, "unique_keys"),
                "unique_keys",
                builder.sequence(),
                (
                    "some",
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.cond(
                            builder.use("unique_keys"), library.s("with unique keys"), library.s("without unique keys")
                        ),
                    ),
                ),
            ),
            library.ret(
                built(
                    library,
                    one_binding_type(library, simple(library, "bool", library.cell_value("operand_optional"))),
                    text(library, builder.use("out")),
                )
            ),
        )

    def chain_case():
        payload = builder.use("payload")
        return builder.sequence(
            library.if_(
                library.not_(library.is_tag(builder.field(payload, "op"), ["and", "or"])),
                context_error(
                    library,
                    path,
                    "Operator chains are only supported for and/or, not ",
                    library.call("bin_op_debug", builder.field(payload, "op")),
                ),
                library.ret(empty_built(library)),
            ),
            builder.let(
                "token",
                library.cond(library.is_tag(builder.field(payload, "op"), ["and"]), library.s("and"), library.s("or")),
            ),
            *chain_body(
                library,
                context,
                path,
                scope,
                payload,
                simple,
                lambda operand, built_operand: wrap_operator(operand, builder.field(built_operand, "sql")),
            ),
        )

    literal_cases = {
        "lit_bool": lambda value: literal(library, "bool", library.cond(value, library.s("true"), library.s("false"))),
        "lit_any_int": lambda value: literal(library, "any_int", library.to_s(value)),
        "lit_any_float": lambda value: literal(library, "any_float", library.call("float_debug", library.to_s(value))),
        "lit_auto": lambda value: literal(library, "auto", library.to_s(value)),
        "lit_i16": lambda value: literal(library, "i16", library.to_s(value)),
        "lit_i32": lambda value: literal(library, "i32", library.to_s(value)),
        "lit_i64": lambda value: literal(library, "i64", library.to_s(value)),
        "lit_u32": lambda value: literal(library, "u32", library.to_s(value)),
        "lit_f32": lambda value: literal(library, "f32", library.call("float_display", library.to_s(value))),
        "lit_f64": lambda value: literal(library, "f64", library.call("float_display", library.to_s(value))),
        "lit_string": lambda value: literal(library, "string", quote_string(library, value)),
        "lit_bytes": lambda value: literal(
            library, "bytes", library.cat("'\\x", library.call("bytes_hex", value), "'")
        ),
        "lit_utctime": lambda value: literal(
            library,
            "utctime_s",
            library.cat("'", library.call("rfc3339_text", builder.tuple(value, library.int_(0))), "'"),
        ),
        "lit_fixed_offset_time": lambda value: literal(
            library,
            "fixed_offset_time",
            library.cat(
                "'",
                library.call(
                    "rfc3339_text", builder.tuple(builder.field(value, "ms"), builder.field(value, "offset_minutes"))
                ),
                "'",
            ),
        ),
    }

    def expr_build():
        payload = builder.use("payload")
        return [
            builder.let("parent", library.g(context, "expr_parent")),
            library.m(context, "set_parent", library.variant("parent", "other")),
            library.match(
                library.g(library.a(3), "view"),
                "payload",
                [
                    ("lit_array", literal_array_case()),
                    (
                        "lit_null",
                        library.ret(
                            built(
                                library,
                                one_binding_type(
                                    library,
                                    library.mk(
                                        "type",
                                        entry("arr", library.false()),
                                        entry("opt", library.true()),
                                        entry("type", payload),
                                    ),
                                ),
                                library.s("null"),
                            )
                        ),
                    ),
                    *[(tag, case(payload)) for tag, case in literal_cases.items()],
                    (
                        "param",
                        parameter_case(
                            library, context, path, scope, lambda: library.cat("$", builder.use("parameter_number"))
                        ),
                    ),
                    ("field", field_case(library, context, path, scope, field_qualified)),
                    ("tuple", tuple_case()),
                    ("bin_op", library.ret(library.call("do_bin_op", builder.tuple(context, path, scope, payload)))),
                    ("bin_op_chain", chain_case()),
                    ("prefix_op", prefix_case(library, context, path, scope, lambda payload: "Prefix op")),
                    ("call", call_case(library, context, path, scope)),
                    ("window", window_case(library, context, path, scope)),
                    ("select", select_case(library, context, path, scope)),
                    (
                        "cast",
                        cast_case(
                            library,
                            context,
                            path,
                            scope,
                            "(",
                            "::",
                            lambda payload: library.cond(
                                library.is_tag(primitive(library, builder.field(payload, "type")), ["auto"]),
                                library.s("bigint"),
                                library.call("to_sql_type", primitive(library, builder.field(payload, "type"))),
                            ),
                        ),
                    ),
                    ("exists", exists_case(library, context, path, scope)),
                    ("collate", collate_case(library, context, path, scope)),
                    ("is_json", is_json_case()),
                    ("like", like_case(library, context, path, scope, "ilike")),
                    ("between", between_case(library, context, path, scope, simple)),
                    ("case", case_case(library, context, path, scope)),
                    ("paren", parenthesis_case(library, context, path, scope)),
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
                "element",
                library.push(builder.use("out"), builder.use("element")),
                library.cell("j", library.sub(library.len_(builder.use("out")), library.int_(1))),
                builder.module_builder.labeled(
                    "insertion",
                    builder.module_builder.loop(
                        builder.sequence(
                            library.if_(
                                library.not_(library.lt(library.int_(0), library.cell_value("j"))),
                                builder.module_builder.return_label("insertion"),
                            ),
                            builder.let(
                                "previous",
                                library.get(builder.use("out"), library.sub(library.cell_value("j"), library.int_(1))),
                            ),
                            library.if_(
                                library.not_(
                                    library.call(
                                        "string_less", builder.tuple(builder.use("element"), builder.use("previous"))
                                    )
                                ),
                                builder.module_builder.return_label("insertion"),
                            ),
                            library.list_set(builder.use("out"), library.cell_value("j"), builder.use("previous")),
                            library.list_set(
                                builder.use("out"),
                                library.sub(library.cell_value("j"), library.int_(1)),
                                builder.use("element"),
                            ),
                            library.cell_set("j", library.sub(library.cell_value("j"), library.int_(1))),
                        )
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )

    library.func(
        "frame_bound_build",
        ("tup", "query_context", ("list", "str"), "scope", "frame_bound"),
        "str",
        lambda: frame_bound_build(library),
    )

    library.func(
        "window_frame_build",
        ("tup", "query_context", ("list", "str"), "scope", "window_frame"),
        "str",
        lambda: window_frame_build(library, context, path, scope),
    )

    # ---- binary operators

    def do_binary_operator():
        payload = library.a(3)
        operator = builder.field(payload, "op")

        def boolean_result(optional):
            return built(
                library, one_binding_type(library, simple(library, "bool", optional)), text(library, builder.use("out"))
            )

        def length_check(left_types, right_types):
            return context_error(
                library,
                path,
                "Operator ",
                library.call("bin_op_debug", operator),
                " arms record type lengths don't match: left has ",
                library.to_s(library.len_(left_types)),
                " fields and right has ",
                library.to_s(library.len_(right_types)),
            )

        def in_branch():
            return builder.sequence(
                builder.let(
                    "token", library.cond(library.is_tag(operator, ["in"]), library.s("in"), library.s("not in"))
                ),
                library.m(context, "set_parent", library.variant("parent", "comparison")),
                builder.let(
                    "left_built",
                    build(
                        library, context, path_push(library, path, "Operand 0"), scope, builder.field(payload, "left")
                    ),
                ),
                builder.let("right_operand", builder.field(payload, "right")),
                # an array operand: a lone array parameter in a row, or anything but a row or a subquery
                builder.let(
                    "array_operand",
                    library.match(
                        library.g(builder.use("right_operand"), "view"),
                        "right_row",
                        [
                            (
                                "tuple",
                                library.cond(
                                    library.eq(library.len_(builder.use("right_row")), library.int_(1)),
                                    library.match(
                                        library.g(library.get(builder.use("right_row"), library.int_(0)), "view"),
                                        "first_view",
                                        [
                                            (
                                                "param",
                                                library.cond(
                                                    builder.field(builder.use("first_view"), "type", "arr"),
                                                    library.some(
                                                        "expr", library.get(builder.use("right_row"), library.int_(0))
                                                    ),
                                                    library.none("expr"),
                                                ),
                                            )
                                        ],
                                        library.none("expr"),
                                    ),
                                    library.none("expr"),
                                ),
                            ),
                            ("select", library.none("expr")),
                        ],
                        library.some("expr", builder.use("right_operand")),
                    ),
                ),
                builder.let("out", new_tokens(library)),
                builder.match_of(
                    builder.use("array_operand"),
                    "array_expr",
                    None,
                    (
                        "some",
                        builder.sequence(
                            builder.let(
                                "right_built",
                                build(
                                    library,
                                    context,
                                    path_push(library, path, "Operand 1"),
                                    scope,
                                    builder.use("array_expr"),
                                ),
                            ),
                            builder.match_of(
                                library.call(
                                    "assert_scalar",
                                    builder.tuple(
                                        library.g(context, "errs"),
                                        path_push(library, path, "Operand 1"),
                                        builder.field(builder.use("right_built"), "type"),
                                    ),
                                ),
                                "array_type",
                                None,
                                (
                                    "some",
                                    library.if_(
                                        library.not_(builder.field(builder.use("array_type"), "arr")),
                                        context_error(
                                            library,
                                            path,
                                            "The right side of `",
                                            builder.use("token"),
                                            "` must be a list, a subquery, or an array, but got ",
                                            library.call("type_debug", builder.use("array_type")),
                                        ),
                                    ),
                                ),
                                ("none", builder.sequence()),
                            ),
                            *in_array_check(library, context, path),
                            tokens_push(library, builder.use("out"), builder.field(builder.use("left_built"), "sql")),
                            tokens_push(
                                library,
                                builder.use("out"),
                                library.cond(
                                    library.is_tag(operator, ["in"]), library.s("= any ("), library.s("<> all (")
                                ),
                            ),
                            tokens_push(library, builder.use("out"), builder.field(builder.use("right_built"), "sql")),
                            tokens_push(library, builder.use("out"), ")"),
                            library.ret(
                                boolean_result(any_optional(library, builder.field(builder.use("left_built"), "type")))
                            ),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
                library.m(context, "set_parent", library.variant("parent", "in_list")),
                builder.let(
                    "right_built",
                    build(library, context, path_push(library, path, "Operand 1"), scope, builder.use("right_operand")),
                ),
                *in_set_check(
                    library, context, path, lambda: length_check(builder.use("left_types"), builder.use("right_types"))
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("left_built"), "sql")),
                tokens_push(library, builder.use("out"), builder.use("token")),
                tokens_push(library, builder.use("out"), builder.field(builder.use("right_built"), "sql")),
                library.ret(
                    boolean_result(any_optional(library, builder.use("left_types"), builder.use("right_types")))
                ),
            )

        def other_branch():
            return builder.sequence(
                builder.let(
                    "token",
                    library.match(
                        operator, "_", [(tag, library.s(token)) for tag, token in TOKENS.items()], library.s("")
                    ),
                ),
                builder.let("is_tuple_compare", library.is_tag(operator, COMPARE_OPERATORS)),
                builder.let(
                    "operand_parent",
                    library.cond(
                        builder.use("is_tuple_compare"),
                        library.variant("parent", "comparison"),
                        library.variant("parent", "other"),
                    ),
                ),
                library.m(context, "set_parent", builder.use("operand_parent")),
                builder.let(
                    "left_built",
                    build(
                        library, context, path_push(library, path, "Bin op left"), scope, builder.field(payload, "left")
                    ),
                ),
                library.m(context, "set_parent", builder.use("operand_parent")),
                builder.let(
                    "right_built",
                    build(
                        library,
                        context,
                        path_push(library, path, "Bin op right"),
                        scope,
                        builder.field(payload, "right"),
                    ),
                ),
                builder.let("left_types", builder.field(builder.use("left_built"), "type")),
                builder.let("right_types", builder.field(builder.use("right_built"), "type")),
                builder.let(
                    "operand_type_option",
                    library.cond(
                        library.and_(
                            builder.use("is_tuple_compare"),
                            library.or_(
                                library.lt(library.int_(1), library.len_(builder.use("left_types"))),
                                library.lt(library.int_(1), library.len_(builder.use("right_types"))),
                            ),
                        ),
                        library.block_value(
                            library.if_(
                                library.and_(
                                    library.lt(library.int_(0), library.len_(builder.use("left_types"))),
                                    library.lt(library.int_(0), library.len_(builder.use("right_types"))),
                                ),
                                library.ifel(
                                    library.eq(
                                        library.len_(builder.use("left_types")),
                                        library.len_(builder.use("right_types")),
                                    ),
                                    [
                                        library.drop(
                                            library.call(
                                                "check_general_same",
                                                builder.tuple(
                                                    context, path, builder.use("left_types"), builder.use("right_types")
                                                ),
                                            )
                                        )
                                    ],
                                    [length_check(builder.use("left_types"), builder.use("right_types"))],
                                ),
                            ),
                            library.none("type"),
                        ),
                        library.call(
                            "check_same",
                            builder.tuple(
                                library.g(context, "errs"), path, builder.use("left_types"), builder.use("right_types")
                            ),
                        ),
                    ),
                ),
                builder.let("out", new_tokens(library)),
                tokens_push(
                    library,
                    builder.use("out"),
                    wrap_operator(builder.field(payload, "left"), builder.field(builder.use("left_built"), "sql")),
                ),
                tokens_push(library, builder.use("out"), builder.use("token")),
                tokens_push(
                    library,
                    builder.use("out"),
                    wrap_operator(builder.field(payload, "right"), builder.field(builder.use("right_built"), "sql")),
                ),
                builder.let(
                    "result_optional", any_optional(library, builder.use("left_types"), builder.use("right_types"))
                ),
                library.if_(
                    library.is_tag(operator, NULL_CHECKS),
                    *[
                        library.if_(
                            library.and_(
                                library.is_tag(library.g(builder.field(payload, null_side), "view"), ["lit_null"]),
                                library.lt(library.int_(0), library.len_(builder.use(other))),
                                library.not_(any_optional(library, builder.use(other))),
                            ),
                            context_error(
                                library,
                                path,
                                "Comparing a non-optional value with null using ",
                                library.call("bin_op_debug", operator),
                                ", this is always the same result",
                            ),
                        )
                        for null_side, other in [("right", "left_types"), ("left", "right_types")]
                    ],
                ),
                builder.let(
                    "result_type",
                    library.cond(
                        library.is_tag(operator, NULL_CHECKS),
                        simple(library, "bool"),
                        library.cond(
                            library.is_tag(operator, BOOLEAN_OPERATORS),
                            simple(library, "bool", builder.use("result_optional")),
                            library.cond(
                                library.is_tag(operator, ["string_concat"]),
                                simple(library, "string", builder.use("result_optional")),
                                library.match(
                                    builder.use("operand_type_option"),
                                    "operand_type",
                                    [("some", builder.use("operand_type")), ("none", simple(library, "i32"))],
                                ),
                            ),
                        ),
                    ),
                ),
                library.ret(
                    built(
                        library,
                        one_binding_type(library, builder.use("result_type")),
                        text(library, builder.use("out")),
                    )
                ),
            )

        return [library.if_(library.is_tag(operator, ["in", "not_in"]), in_branch()), other_branch()]

    library.func(
        "do_bin_op", ("tup", "query_context", ("list", "str"), "scope", "expr_bin_op"), "built", do_binary_operator
    )

    # ---- constructors

    library.make_expr = partial(make_expr, library)
    for tag, spec, _ in LITERALS:
        library.func(tag, spec, "expr", lambda tag=tag: [library.ret(make_expr(library, tag, builder.use("arg")))])
    library.func("lit_null", "type", "expr", lambda: [library.ret(make_expr(library, "lit_null", library.arg("type")))])
    library.func(
        "lit_array",
        ("list", "expr"),
        "expr",
        lambda: [library.ret(make_expr(library, "lit_array", builder.use("arg")))],
    )
    library.func("expr_paren", "expr", "expr", lambda: [library.ret(make_expr(library, "paren", builder.use("arg")))])
    library.func(
        "expr_tuple", ("list", "expr"), "expr", lambda: [library.ret(make_expr(library, "tuple", builder.use("arg")))]
    )
    library.func(
        "expr_is_json",
        ("tup", "expr", "bool", ("opt", "json_kind"), ("opt", "bool")),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "is_json",
                    library.mk(
                        "expr_is_json",
                        entry("expr", library.a(0)),
                        entry("negated", library.a(1)),
                        entry("kind", library.a(2)),
                        entry("unique_keys", library.a(3)),
                    ),
                )
            )
        ],
    )
    library.func(
        "expr_param",
        ("tup", "str", "type"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library, "param", library.mk("param", entry("name", library.a(0)), entry("type", library.a(1)))
                )
            )
        ],
    )
    library.func(
        "expr_field",
        "field",
        "expr",
        lambda: [library.ret(make_expr(library, "field", library.call("field_to_ref", builder.use("arg"))))],
    )
    library.func(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            library.ret(
                library.mk(
                    "field_ref",
                    entry("field_id", library.g(builder.use("arg"), "key")),
                    entry("table_id", library.g(library.g(builder.use("arg"), "table"), "id")),
                )
            )
        ],
    )
    library.func(
        "expr_field_ref",
        ("tup", "str", "str"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "field",
                    library.mk("field_ref", entry("field_id", library.a(1)), entry("table_id", library.a(0))),
                )
            )
        ],
    )
    library.func(
        "expr_bin_op",
        ("tup", "expr", "bin_op", "expr"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "bin_op",
                    library.mk(
                        "expr_bin_op",
                        entry("left", library.a(0)),
                        entry("op", library.a(1)),
                        entry("right", library.a(2)),
                    ),
                )
            )
        ],
    )
    library.func(
        "expr_bin_op_chain",
        ("tup", "bin_op", ("list", "expr")),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "bin_op_chain",
                    library.mk("expr_bin_op_chain", entry("op", library.a(0)), entry("exprs", library.a(1))),
                )
            )
        ],
    )
    library.func(
        "expr_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "prefix_op",
                    library.mk("expr_prefix_op", entry("op", library.a(0)), entry("right", library.a(1))),
                )
            )
        ],
    )
    library.func(
        "expr_between",
        ("tup", "expr", "bool", "expr", "expr"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "between",
                    library.mk(
                        "expr_between",
                        entry("e", library.a(0)),
                        entry("negated", library.a(1)),
                        entry("low", library.a(2)),
                        entry("high", library.a(3)),
                    ),
                )
            )
        ],
    )
    library.func(
        "expr_call", "expr_call", "expr", lambda: [library.ret(make_expr(library, "call", builder.use("arg")))]
    )
    library.func(
        "expr_case",
        ("tup", ("opt", "expr"), ("list", ("tup", "expr", "expr")), ("opt", "expr")),
        "expr",
        lambda: [
            builder.let("branches", library.new_list("case_branch")),
            library.each(
                library.a(1),
                "branch",
                library.push(
                    builder.use("branches"),
                    library.mk(
                        "case_branch",
                        entry("cond", library.tuple_element(builder.use("branch"), 0)),
                        entry("res", library.tuple_element(builder.use("branch"), 1)),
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
                        entry("conditions", builder.use("branches")),
                        entry("else_", library.a(2)),
                    ),
                )
            ),
        ],
    )
    library.func(
        "expr_cast",
        ("tup", "expr", "type"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library, "cast", library.mk("expr_cast", entry("e", library.a(0)), entry("type", library.a(1)))
                )
            )
        ],
    )
    library.func(
        "expr_collate",
        ("tup", "expr", "str"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "collate",
                    library.mk("expr_collate", entry("e", library.a(0)), entry("collation", library.a(1))),
                )
            )
        ],
    )
    library.func(
        "expr_exists", "select", "expr", lambda: [library.ret(make_expr(library, "exists", builder.use("arg")))]
    )
    library.func(
        "expr_select", "select", "expr", lambda: [library.ret(make_expr(library, "select", builder.use("arg")))]
    )
    library.func(
        "expr_like",
        ("tup", "expr", "expr", ("opt", "expr"), "bool"),
        "expr",
        lambda: [
            library.ret(
                make_expr(
                    library,
                    "like",
                    library.mk(
                        "expr_like",
                        entry("expr", library.a(0)),
                        entry("pattern", library.a(1)),
                        entry("escape", library.a(2)),
                        entry("ilike", library.a(3)),
                    ),
                )
            )
        ],
    )
    library.func(
        "expr_window",
        ("tup", "expr", ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "expr",
        lambda: [
            builder.let("orders", library.call("order_bys", library.a(2))),
            library.ret(
                make_expr(
                    library,
                    "window",
                    library.mk(
                        "expr_window",
                        entry("expr", library.a(0)),
                        entry("partition_by", library.a(1)),
                        entry("order_by", builder.use("orders")),
                        entry("frame", library.a(3)),
                    ),
                )
            ),
        ],
    )
    library.func(
        "fixed_offset",
        ("tup", "long", "int"),
        "fixed_offset",
        lambda: [
            library.ret(library.mk("fixed_offset", entry("ms", library.a(0)), entry("offset_minutes", library.a(1))))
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
                "order_pair",
                library.push(
                    builder.use("out"),
                    library.mk(
                        "order_by",
                        entry("expr", library.tuple_element(builder.use("order_pair"), 0)),
                        entry("order", library.tuple_element(builder.use("order_pair"), 1)),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )
    library.func(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound"), ("opt", "frame_exclude")),
        "window_frame",
        lambda: [
            library.ret(
                library.mk(
                    "window_frame",
                    entry("end", library.a(2)),
                    entry("exclude", library.a(3)),
                    entry("start", library.a(1)),
                    entry("type", library.a(0)),
                )
            )
        ],
    )

    # ---- helpers.rs

    library.call_of = partial(call_of, library)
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
    library.enum("fn_opt", ["never", "any_arg", "always"])
    for tag in ["never", "any_arg", "always"]:
        library.func("fn_opt_" + tag, "()", "fn_opt", lambda tag=tag: [library.ret(library.variant("fn_opt", tag))])
    argument_types = library.a(2)

    compute_type(
        library,
        "first_opt",
        [("x", "()")],
        lambda: [
            *first_type(library, argument_types),
            library.ret(
                one_binding_type(library, library.with_flag(builder.use("argument_type"), "opt", library.true()))
            ),
        ],
    )
    compute_type(
        library,
        "sum",
        [("x", "()")],
        lambda: [
            *first_type(library, argument_types),
            builder.let(
                "simple_type",
                library.cond(
                    library.is_tag(
                        primitive(library, builder.use("argument_type")), ["any_int", "i16", "i32", "i64", "auto"]
                    ),
                    library.mk(
                        "type_simple",
                        entry("custom", builder.field(builder.use("argument_type"), "type", "custom")),
                        entry("type", library.variant("type_prim", "i64")),
                    ),
                    builder.field(builder.use("argument_type"), "type"),
                ),
            ),
            library.ret(
                one_binding_type(
                    library,
                    library.mk(
                        "type",
                        entry("arr", builder.field(builder.use("argument_type"), "arr")),
                        entry("opt", library.true()),
                        entry("type", builder.use("simple_type")),
                    ),
                )
            ),
        ],
    )
    compute_type(
        library, "const", [("type", "type")], lambda: [library.ret(one_binding_type(library, library.inner("type")))]
    )
    compute_type(
        library,
        "coalesce",
        [("x", "()")],
        lambda: [
            library.cell("result_type", library.none("type")),
            library.cell("all_optional", library.true()),
            library.range_(
                library.len_(argument_types),
                "i",
                builder.let("argument_path", path_push(library, library.a(1), "Arg ", library.to_s(builder.use("i")))),
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.g(library.a(0), "errs"),
                            builder.use("argument_path"),
                            library.get(argument_types, builder.use("i")),
                        ),
                    ),
                    "scalar_type",
                    None,
                    ("none", builder.sequence()),
                    (
                        "some",
                        builder.sequence(
                            library.cell_set(
                                "all_optional",
                                library.and_(
                                    library.cell_value("all_optional"), builder.field(builder.use("scalar_type"), "opt")
                                ),
                            ),
                            library.cell_set(
                                "result_type",
                                library.some(
                                    "type",
                                    library.match(
                                        library.cell_value("result_type"),
                                        "previous_type",
                                        [
                                            (
                                                "some",
                                                library.call(
                                                    "check_general_same_type",
                                                    builder.tuple(
                                                        library.a(0),
                                                        builder.use("argument_path"),
                                                        builder.use("previous_type"),
                                                        builder.use("scalar_type"),
                                                    ),
                                                ),
                                            ),
                                            ("none", builder.use("scalar_type")),
                                        ],
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                library.cell_value("result_type"),
                "result",
                None,
                (
                    "none",
                    builder.sequence(
                        library.context_error_in(library.a(0), library.a(1), "coalesce requires at least one argument"),
                        library.ret(library.new_list("binding_type")),
                    ),
                ),
                (
                    "some",
                    library.ret(
                        one_binding_type(
                            library, library.with_flag(builder.use("result"), "opt", library.cell_value("all_optional"))
                        )
                    ),
                ),
            ),
        ],
    )
    compute_type(
        library,
        "nullif",
        [("x", "()")],
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(argument_types), library.int_(2))),
                library.context_error_in(library.a(0), library.a(1), "nullif requires exactly 2 arguments"),
                library.ret(library.new_list("binding_type")),
            ),
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.g(library.a(0), "errs"),
                        path_push(library, library.a(1), "Arg 0"),
                        library.get(argument_types, library.int_(0)),
                    ),
                ),
                "left_type",
                None,
                ("none", library.ret(library.new_list("binding_type"))),
                (
                    "some",
                    builder.match_of(
                        library.call(
                            "assert_scalar",
                            builder.tuple(
                                library.g(library.a(0), "errs"),
                                path_push(library, library.a(1), "Arg 1"),
                                library.get(argument_types, library.int_(1)),
                            ),
                        ),
                        "right_type",
                        None,
                        ("none", library.ret(library.new_list("binding_type"))),
                        (
                            "some",
                            builder.sequence(
                                library.drop(
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            library.a(0),
                                            library.a(1),
                                            builder.use("left_type"),
                                            builder.use("right_type"),
                                        ),
                                    )
                                ),
                                library.ret(
                                    one_binding_type(
                                        library, library.with_flag(builder.use("left_type"), "opt", library.true())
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
        library,
        "str_to_str",
        [("x", "()")],
        lambda: scalar_argument(
            library,
            argument_types,
            lambda: [
                library.if_(
                    library.not_(
                        library.is_tag(primitive(library, builder.use("argument_type")), ["string", "any_null"])
                    ),
                    library.context_error_in(
                        library.a(0),
                        library.a(1),
                        "This function requires a string argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.ret(
                    one_binding_type(
                        library, simple(library, "string", builder.field(builder.use("argument_type"), "opt"))
                    )
                ),
            ],
        ),
    )
    compute_type(
        library,
        "length",
        [("x", "()")],
        lambda: scalar_argument(
            library,
            argument_types,
            lambda: [
                library.if_(
                    library.not_(
                        library.is_tag(
                            primitive(library, builder.use("argument_type")), ["string", "bytes", "any_null"]
                        )
                    ),
                    library.context_error_in(
                        library.a(0),
                        library.a(1),
                        "length requires a string or bytes argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.ret(
                    one_binding_type(
                        library, simple(library, "i32", builder.field(builder.use("argument_type"), "opt"))
                    )
                ),
            ],
        ),
    )
    compute_type(
        library,
        "abs",
        [("x", "()")],
        lambda: scalar_argument(
            library,
            argument_types,
            lambda: [
                library.if_(
                    library.not_(
                        library.is_tag(
                            primitive(library, builder.use("argument_type")),
                            ["any_int", "any_float", "i16", "i32", "i64", "u32", "f32", "f64", "any_null"],
                        )
                    ),
                    library.context_error_in(
                        library.a(0),
                        library.a(1),
                        "abs requires a numeric argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.ret(one_binding_type(library, builder.use("argument_type"))),
            ],
        ),
    )
    compute_type(
        library,
        "fixed",
        [("ret", "type_prim"), ("opt", "fn_opt")],
        lambda: [
            library.cell("any_optional", library.false()),
            library.range_(
                library.len_(argument_types),
                "i",
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.g(library.a(0), "errs"),
                            path_push(library, library.a(1), "Arg ", library.to_s(builder.use("i"))),
                            library.get(argument_types, builder.use("i")),
                        ),
                    ),
                    "scalar_type",
                    None,
                    (
                        "some",
                        library.cell_set(
                            "any_optional",
                            library.or_(
                                library.cell_value("any_optional"), builder.field(builder.use("scalar_type"), "opt")
                            ),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
            ),
            library.ret(
                one_binding_type(
                    library,
                    library.mk(
                        "type",
                        entry("arr", library.false()),
                        entry(
                            "opt",
                            library.match(
                                library.inner("opt"),
                                "_",
                                [
                                    ("never", library.false()),
                                    ("any_arg", library.cell_value("any_optional")),
                                    ("always", library.true()),
                                ],
                            ),
                        ),
                        entry(
                            "type",
                            library.mk(
                                "type_simple", entry("custom", library.none("str")), entry("type", library.inner("ret"))
                            ),
                        ),
                    ),
                )
            ),
        ],
    )
    compute_type(
        library,
        "same_as_first",
        [("x", "()")],
        lambda: [
            library.cell("any_optional", library.false()),
            library.cell("first", library.none("type")),
            library.range_(
                library.len_(argument_types),
                "i",
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.g(library.a(0), "errs"),
                            path_push(library, library.a(1), "Arg ", library.to_s(builder.use("i"))),
                            library.get(argument_types, builder.use("i")),
                        ),
                    ),
                    "scalar_type",
                    None,
                    (
                        "some",
                        builder.sequence(
                            library.cell_set(
                                "any_optional",
                                library.or_(
                                    library.cell_value("any_optional"), builder.field(builder.use("scalar_type"), "opt")
                                ),
                            ),
                            library.if_(
                                library.not_(library.is_some(library.cell_value("first"))),
                                library.cell_set("first", library.some("type", builder.use("scalar_type"))),
                            ),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
            ),
            builder.match_of(
                library.cell_value("first"),
                "first_type",
                None,
                (
                    "none",
                    builder.sequence(
                        library.context_error_in(
                            library.a(0), library.a(1), "This function requires at least one argument"
                        ),
                        library.ret(library.new_list("binding_type")),
                    ),
                ),
                (
                    "some",
                    library.ret(
                        one_binding_type(
                            library,
                            library.with_flag(builder.use("first_type"), "opt", library.cell_value("any_optional")),
                        )
                    ),
                ),
            ),
        ],
    )

    for function_name in ["avg", "max", "min"]:
        library.func(
            "fn_" + function_name,
            "expr",
            "expr",
            lambda function_name=function_name: [
                library.ret(
                    call_of(
                        library,
                        library.s(function_name),
                        library.new_list("expr", builder.use("arg")),
                        compute_type_new(library, "first_opt"),
                    )
                )
            ],
        )
    library.func(
        "fn_sum",
        "expr",
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library,
                    library.s("sum"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "sum"),
                )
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
                    library,
                    library.s("count"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "const", entry("type", simple(library, "i64"))),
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
                call_of(
                    library,
                    library.s("count"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "const", entry("type", simple(library, "i64"))),
                    library.true(),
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
                        library,
                        library.s(function_name),
                        library.new_list("expr"),
                        compute_type_new(library, "const", entry("type", simple(library, "i64"))),
                    )
                )
            ],
        )
    library.func(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [
            library.ret(
                call_of(library, library.s("coalesce"), builder.use("arg"), compute_type_new(library, "coalesce"))
            )
        ],
    )
    library.func(
        "fn_nullif",
        ("tup", "expr", "expr"),
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library,
                    library.s("nullif"),
                    library.new_list("expr", library.a(0), library.a(1)),
                    compute_type_new(library, "nullif"),
                )
            )
        ],
    )
    library.func(
        "fn_str_to_str",
        ("tup", "str", "expr"),
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library,
                    library.a(0),
                    library.new_list("expr", library.a(1)),
                    compute_type_new(library, "str_to_str"),
                )
            )
        ],
    )
    library.func(
        "fn_length",
        "expr",
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library,
                    library.s("length"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "length"),
                )
            )
        ],
    )
    library.func(
        "fn_abs",
        "expr",
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library,
                    library.s("abs"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "abs"),
                )
            )
        ],
    )
    library.func(
        "fn_fixed",
        ("tup", "str", ("list", "expr"), "type_prim", "fn_opt"),
        "expr",
        lambda: [
            library.ret(
                call_of(
                    library,
                    library.a(0),
                    library.a(1),
                    compute_type_new(library, "fixed", entry("ret", library.a(2)), entry("opt", library.a(3))),
                )
            )
        ],
    )
    library.func(
        "fn_same_as_first",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [library.ret(call_of(library, library.a(0), library.a(1), compute_type_new(library, "same_as_first")))],
    )
    library.func(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [
            library.ret(
                library.as_type(compute_type_new(library, "const", entry("type", builder.use("arg"))), "compute_type")
            )
        ],
    )
