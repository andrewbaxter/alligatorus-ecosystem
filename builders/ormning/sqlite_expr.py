"""good_ormning_sqlite.atz, expression part: the crate's `sqlite/query/expr.rs` (the expression tree, its type
checking and SQL text) and `sqlite/query/helpers.rs` (expression shortcuts and the function result-type rules).

An expression is an `expr` object over the union `expr_view` (`view(())`), so trees nest through the object type. A
call's result type comes from a `compute_type` object (the crate's `ComputeType` closure): the interface's
`compute((ctx, path, args))` takes the query context, the error path and the argument types and yields the result
type; the helper functions make the crate's rules, and a user implements the interface for their own functions.
"""

from functools import partial

from ..source_builder import entry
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
ARITHMETIC_OPERATORS = [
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
    ("lit_utctime_ms", "long", "utctime_ms"),
    ("lit_utctime_s", "long", "utctime_s"),
]
INTEGERS = ["any_int", "auto", "i16", "i32", "i64", "u32"]
FLOATS = ["any_float", "f32", "f64"]


def declare(library):
    builder, module_builder = library.builder, library.module_builder
    library.enum("bin_op", [tag for tag, _ in BINARY_OPERATORS])
    library.enum("prefix_op", [tag for tag, _, _ in PREFIX_OPERATORS])
    library.enum("order", [tag for tag, _ in ORDERS])
    library.enum("parent", ["other", "comparison", "in_list"])
    library.enum("frame_exclude", ["current_row", "group", "no_others", "ties"])
    library.enum("frame_type", ["groups", "range", "rows"])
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
    library.record("expr_like", [("expr", "expr"), ("pattern", "expr"), ("escape", ("opt", "expr")), ("glob", "bool")])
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
            ("like", "expr_like"),
            ("lit_array", ("list", "expr")),
            ("lit_null", "type_simple"),
            *[(tag, spec) for tag, spec, _ in LITERALS],
            ("param", "param"),
            ("paren", "expr"),
            ("prefix_op", "expr_prefix_op"),
            ("select", "select"),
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

    # ---- enum constructors and names
    for name, tags in [
        ("bin_op", [tag for tag, _ in BINARY_OPERATORS]),
        ("prefix_op", [tag for tag, _, _ in PREFIX_OPERATORS]),
        ("order", [tag for tag, _ in ORDERS]),
        ("frame_exclude", ["current_row", "group", "no_others", "ties"]),
        ("frame_type", ["groups", "range", "rows"]),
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
                library.match(
                    builder.use("arg"), "_", [(tag, library.string(debug)) for tag, debug in BINARY_OPERATORS]
                )
            )
        ],
    )
    library.function(
        "prefix_op_debug",
        "prefix_op",
        "str",
        lambda: [
            library.return_value(
                library.match(
                    builder.use("arg"), "_", [(tag, library.string(debug)) for tag, debug, _ in PREFIX_OPERATORS]
                )
            )
        ],
    )
    library.function(
        "order_sql",
        "order",
        "str",
        lambda: [
            library.return_value(
                library.match(builder.use("arg"), "_", [(tag, library.string(sql)) for tag, sql in ORDERS])
            )
        ],
    )

    # ---- scopes, the context

    library.object("scope", [("entries", ("list", "binding_type")), ("index", ("map", "str", "int_box"))])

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
    library.function(
        "scope_put",
        ("tup", "scope", "binding", "type"),
        None,
        lambda: [
            builder.let("key", binding_key(library, library.argument_element(1))),
            builder.let(
                "new_entry",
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
                        builder.use("new_entry"),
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
                    library.push(library.accessor(library.argument_element(0), "entries"), builder.use("new_entry")),
                ],
            ),
        ],
    )
    library.function(
        "scope_get",
        ("tup", "scope", "binding"),
        ("opt", "type"),
        lambda: [
            builder.let("key", binding_key(library, library.argument_element(1))),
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
            builder.let("scope", library.call("scope_new")),
            library.each(
                library.accessor(builder.use("arg"), "entries"),
                "scope_entry",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("scope_entry"), "binding"),
                        builder.field(builder.use("scope_entry"), "type"),
                    ),
                ),
            ),
            library.return_value(builder.use("scope")),
        ],
    )
    library.function(
        "scope_option_all",
        "scope",
        None,
        lambda: [
            library.range_(
                library.length(library.accessor(builder.use("arg"), "entries")),
                "i",
                builder.let(
                    "scope_entry", library.get(library.accessor(builder.use("arg"), "entries"), builder.use("i"))
                ),
                library.list_set(
                    library.accessor(builder.use("arg"), "entries"),
                    builder.use("i"),
                    library.make_record(
                        "binding_type",
                        entry("binding", builder.field(builder.use("scope_entry"), "binding")),
                        entry(
                            "type",
                            library.with_flag(builder.field(builder.use("scope_entry"), "type"), "opt", library.true()),
                        ),
                    ),
                ),
            )
        ],
    )
    library.record("field_info", [("field_id", "str"), ("sql_name", "str"), ("type", "type")])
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
    library.object(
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
                    entry("outer", library.new_list("scope")),
                    entry("outer_length", library.int_(0)),
                    entry("args", library.new_list("param")),
                    entry("arg_index", library.new_map("str", "int_box")),
                    entry("table_aliases", library.new_map("str", "str")),
                    entry("tables", library.argument_element(1)),
                )
            )
        ],
    )

    # ---- types

    library.function(
        "unify_types",
        ("tup", "type_prim", "type_prim"),
        ("opt", "type_prim"),
        lambda: [
            builder.let("left", library.argument_element(0)),
            builder.let("right", library.argument_element(1)),
            library.if_(
                library.call("primitive_equal", builder.tuple(builder.use("left"), builder.use("right"))),
                library.return_value(library.some("type_prim", builder.use("left"))),
            ),
            library.if_(
                library.or_(
                    library.and_(
                        library.is_tag(builder.use("left"), ["auto"]), library.is_tag(builder.use("right"), ["i64"])
                    ),
                    library.and_(
                        library.is_tag(builder.use("left"), ["i64"]), library.is_tag(builder.use("right"), ["auto"])
                    ),
                ),
                library.return_value(library.some("type_prim", builder.use("left"))),
            ),
            library.if_(
                library.is_tag(builder.use("left"), ["any_null"]),
                library.return_value(library.some("type_prim", builder.use("right"))),
            ),
            library.if_(
                library.is_tag(builder.use("right"), ["any_null"]),
                library.return_value(library.some("type_prim", builder.use("left"))),
            ),
            library.if_(
                library.and_(
                    library.is_tag(builder.use("left"), ["any_float"]), library.is_tag(builder.use("right"), FLOATS)
                ),
                library.return_value(library.some("type_prim", builder.use("right"))),
            ),
            library.if_(
                library.and_(
                    library.is_tag(builder.use("right"), ["any_float"]), library.is_tag(builder.use("left"), FLOATS)
                ),
                library.return_value(library.some("type_prim", builder.use("left"))),
            ),
            library.if_(
                library.and_(
                    library.is_tag(builder.use("left"), ["any_int"]), library.is_tag(builder.use("right"), FLOATS)
                ),
                library.return_value(library.some("type_prim", builder.use("right"))),
            ),
            library.if_(
                library.and_(
                    library.is_tag(builder.use("right"), ["any_int"]), library.is_tag(builder.use("left"), FLOATS)
                ),
                library.return_value(library.some("type_prim", builder.use("left"))),
            ),
            library.if_(
                library.and_(
                    library.is_tag(builder.use("left"), ["any_int"]), library.is_tag(builder.use("right"), INTEGERS)
                ),
                library.return_value(library.some("type_prim", builder.use("right"))),
            ),
            library.if_(
                library.and_(
                    library.is_tag(builder.use("right"), ["any_int"]), library.is_tag(builder.use("left"), INTEGERS)
                ),
                library.return_value(library.some("type_prim", builder.use("left"))),
            ),
            library.return_value(library.none("type_prim")),
        ],
    )

    library.empty_binding = partial(empty_binding, library)
    library.one_binding_type = partial(one_binding_type, library)
    library.simple = partial(simple, library)
    library.path_push = partial(path_push, library)
    library.context_error = partial(context_error, library)
    library.context_error_in = lambda query_context, path_, *message: error(
        library, library.accessor(query_context, "errs"), path_, *message
    )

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
                    "Expected scalar expression but got ",
                    library.to_string(library.length(library.argument_element(2))),
                    " fields",
                ),
                library.return_value(library.none("type")),
            ),
            library.return_value(
                library.some("type", builder.field(library.get(library.argument_element(2), library.int_(0)), "type"))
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
                        library.if_(
                            library.not_(
                                library.equal(
                                    builder.field(builder.use("left"), "arr"),
                                    builder.field(builder.use("right"), "arr"),
                                )
                            ),
                            context_error(
                                library,
                                library.argument_element(1),
                                "Operator arms types don't match: left is ",
                                negation_unless(library, builder.field(builder.use("left"), "arr")),
                                "an array and right is ",
                                negation_unless(library, builder.field(builder.use("right"), "arr")),
                                "an array",
                            ),
                        ),
                        builder.let(
                            "base",
                            library.if_value(
                                library.call(
                                    "primitive_equal",
                                    builder.tuple(builder.use("unified"), primitive(library, builder.use("left"))),
                                ),
                                builder.use("left"),
                                builder.use("right"),
                            ),
                        ),
                        builder.let(
                            "custom",
                            library.match(
                                builder.field(builder.use("base"), "type", "custom"),
                                "base_custom",
                                [
                                    ("some", library.some("str", builder.use("base_custom"))),
                                    (
                                        "none",
                                        library.match(
                                            builder.field(builder.use("left"), "type", "custom"),
                                            "left_custom",
                                            [
                                                ("some", library.some("str", builder.use("left_custom"))),
                                                ("none", builder.field(builder.use("right"), "type", "custom")),
                                            ],
                                        ),
                                    ),
                                ],
                            ),
                        ),
                        library.return_value(
                            library.make_record(
                                "type",
                                entry("arr", builder.field(builder.use("base"), "arr")),
                                entry(
                                    "opt",
                                    library.or_(
                                        builder.field(builder.use("left"), "opt"),
                                        builder.field(builder.use("right"), "opt"),
                                    ),
                                ),
                                entry(
                                    "type",
                                    library.make_record(
                                        "type_simple",
                                        entry("custom", builder.use("custom")),
                                        entry("type", primitive(library, builder.use("base"))),
                                    ),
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
                        library.make_record(
                            "binding_type",
                            entry(
                                "binding", builder.field(library.get(builder.use("left"), library.int_(0)), "binding")
                            ),
                            entry(
                                "type",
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
                    library.make_record(
                        "binding_type",
                        entry("binding", builder.field(library.get(builder.use("left"), builder.use("i")), "binding")),
                        entry(
                            "type",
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
            ),
            library.return_value(builder.use("out")),
        ],
    )
    library.function(
        "check_general_same_type_assignable",
        ("tup", "errs", ("list", "str"), "type", "type", "bool"),
        None,
        lambda: [
            builder.let("destination_type", library.argument_element(2)),
            builder.let("expression_type", library.argument_element(3)),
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
                    library.argument_element(0),
                    library.argument_element(1),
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
                            library.argument_element(4),
                            library.is_tag(builder.field(builder.use("expression_type"), "type", "custom"), ["none"]),
                        )
                    ),
                ),
                error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "Expression has custom type ",
                    option_debug(library, builder.field(builder.use("expression_type"), "type", "custom")),
                    " which is not assignable to custom type ",
                    option_debug(library, builder.field(builder.use("destination_type"), "type", "custom")),
                ),
            ),
            library.if_(
                library.and_(
                    library.not_(
                        library.equal(
                            builder.field(builder.use("destination_type"), "arr"),
                            builder.field(builder.use("expression_type"), "arr"),
                        )
                    ),
                    library.not_(builder.use("expression_null")),
                ),
                error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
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
                error(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    "Expression is optional but destination is not",
                ),
            ),
        ],
    )
    literal_tags = [tag for tag, _, _ in LITERALS] + ["lit_null"]
    library.function(
        "is_sql_literal",
        "expr",
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    library.accessor(builder.use("arg"), "view"),
                    "payload",
                    [
                        *[(tag, library.true()) for tag in literal_tags],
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
    library.function(
        "check_assignable",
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
                "scalar_type",
                None,
                ("none", builder.sequence()),
                (
                    "some",
                    library.call(
                        "check_general_same_type_assignable",
                        builder.tuple(
                            library.argument_element(0),
                            library.argument_element(1),
                            library.argument_element(2),
                            builder.use("scalar_type"),
                            library.match(
                                library.argument_element(4),
                                "expression",
                                [
                                    ("some", library.call("is_sql_literal", builder.use("expression"))),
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
        "check_bool",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type")),
        None,
        lambda: [
            library.drop(
                library.call(
                    "check_general_same",
                    builder.tuple(
                        library.argument_element(0),
                        library.argument_element(1),
                        library.argument_element(2),
                        one_binding_type(library, simple(library, "bool")),
                    ),
                )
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
    context, path, scope = library.argument_element(0), library.argument_element(1), library.argument_element(2)

    library.field_ref_debug = partial(field_ref_debug, library)

    def field_qualified(payload):
        """`table.field` (the crate's `{}.{}` of the table id and the field's SQL name)."""
        return [
            builder.let("aliases", library.accessor(context, "table_aliases")),
            builder.let(
                "real_table",
                library.if_value(
                    builder.call_method(builder.use("aliases"), "has", builder.field(payload, "table_id")),
                    builder.call_method(builder.use("aliases"), "get", builder.field(payload, "table_id")),
                    builder.field(payload, "table_id"),
                ),
            ),
            field_sql(
                library,
                context,
                payload,
                builder.call_method(library.accessor(context, "tables"), "has", builder.use("real_table")),
            ),
            tokens_push_identifier(library, builder.use("out"), builder.field(payload, "table_id")),
            tokens_push(library, builder.use("out"), "."),
            tokens_push_identifier(library, builder.use("out"), builder.use("sql_field")),
        ]

    def literal_array_case():
        payload = builder.use("payload")
        return builder.sequence(
            library.if_(
                library.not_(library.is_tag(builder.use("parent"), ["comparison", "in_list"])),
                context_error(
                    library, path, "SQLite doesn't have arrays; lists can only be used with `in` or for comparing rows"
                ),
            ),
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "("),
            builder.let("types", library.new_list("binding_type")),
            library.cell("i", library.int_(0)),
            library.each(
                payload,
                "element",
                library.if_(
                    library.less(library.int_(0), library.cell_value("i")),
                    tokens_push(library, builder.use("out"), ","),
                ),
                library.if_(
                    library.is_tag(builder.use("parent"), ["in_list"]),
                    library.call_method(context, "set_parent", library.variant("parent", "comparison")),
                ),
                builder.let("element_built", build(library, context, path, scope, builder.use("element"))),
                tokens_push(library, builder.use("out"), builder.field(builder.use("element_built"), "sql")),
                library.each(
                    builder.field(builder.use("element_built"), "type"),
                    "element_binding",
                    library.push(
                        builder.use("types"),
                        library.make_record(
                            "binding_type",
                            entry(
                                "binding",
                                library.if_value(
                                    library.equal(
                                        builder.field(builder.use("element_binding"), "binding", "id"),
                                        library.string(""),
                                    ),
                                    library.make_record(
                                        "binding",
                                        entry(
                                            "id", library.concatenate("_", library.to_string(library.cell_value("i")))
                                        ),
                                        entry(
                                            "table_id",
                                            builder.field(builder.use("element_binding"), "binding", "table_id"),
                                        ),
                                    ),
                                    builder.field(builder.use("element_binding"), "binding"),
                                ),
                            ),
                            entry("type", builder.field(builder.use("element_binding"), "type")),
                        ),
                    ),
                ),
                library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
            ),
            tokens_push(library, builder.use("out"), ")"),
            library.return_value(built(library, builder.use("types"), text(library, builder.use("out")))),
        )

    library.order_list_into = partial(order_list, library, context, path, scope)

    literal_cases = {
        "lit_bool": lambda value: literal(
            library, "bool", library.if_value(value, library.string("1"), library.string("0"))
        ),
        "lit_any_int": lambda value: literal(library, "any_int", library.to_string(value)),
        "lit_any_float": lambda value: literal(
            library, "any_float", library.call("float_debug", library.to_string(value))
        ),
        "lit_auto": lambda value: literal(library, "auto", library.to_string(value)),
        "lit_i16": lambda value: literal(library, "i16", library.to_string(value)),
        "lit_i32": lambda value: literal(library, "i32", library.to_string(value)),
        "lit_i64": lambda value: literal(library, "i64", library.to_string(value)),
        "lit_u32": lambda value: literal(library, "u32", library.to_string(value)),
        "lit_f32": lambda value: literal(library, "f32", library.call("float_display", library.to_string(value))),
        "lit_f64": lambda value: literal(library, "f64", library.call("float_display", library.to_string(value))),
        "lit_string": lambda value: literal(library, "string", quote_string(library, value)),
        "lit_bytes": lambda value: literal(
            library, "bytes", library.concatenate("x'", library.call("bytes_hex", value), "'")
        ),
        "lit_utctime_s": lambda value: literal(library, "utctime_s", library.to_string(value)),
        "lit_utctime_ms": lambda value: literal(
            library, "utctime_ms", library.concatenate("'", library.call("utc_milliseconds_text", value), "'")
        ),
        "lit_fixed_offset_time": lambda value: literal(
            library,
            "fixed_offset_time",
            library.concatenate(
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
            builder.let("parent", library.accessor(context, "expr_parent")),
            library.call_method(context, "set_parent", library.variant("parent", "other")),
            library.match(
                library.accessor(library.argument_element(3), "view"),
                "payload",
                [
                    ("lit_array", literal_array_case()),
                    (
                        "lit_null",
                        library.return_value(
                            built(
                                library,
                                one_binding_type(
                                    library,
                                    library.make_record(
                                        "type",
                                        entry("arr", library.false()),
                                        entry("opt", library.true()),
                                        entry("type", payload),
                                    ),
                                ),
                                library.string("null"),
                            )
                        ),
                    ),
                    *[(tag, case(payload)) for tag, case in literal_cases.items()],
                    (
                        "param",
                        parameter_case(
                            library,
                            context,
                            path,
                            scope,
                            lambda: library.if_value(
                                builder.field(builder.use("parameter_type"), "arr"),
                                library.concatenate("rarray(?", builder.use("parameter_number"), ")"),
                                library.concatenate("?", builder.use("parameter_number")),
                            ),
                        ),
                    ),
                    ("field", field_case(library, context, path, scope, field_qualified)),
                    (
                        "bin_op",
                        library.return_value(
                            library.call(
                                "do_bin_op",
                                builder.tuple(
                                    context,
                                    path_push(
                                        library,
                                        path,
                                        "Bin op ",
                                        library.call("bin_op_debug", builder.field(payload, "op")),
                                    ),
                                    scope,
                                    builder.field(payload, "op"),
                                    library.new_list(
                                        "expr", builder.field(payload, "left"), builder.field(payload, "right")
                                    ),
                                ),
                            )
                        ),
                    ),
                    (
                        "bin_op_chain",
                        library.return_value(
                            library.call(
                                "do_bin_op",
                                builder.tuple(
                                    context,
                                    path_push(
                                        library,
                                        path,
                                        "Bin op chain ",
                                        library.call("bin_op_debug", builder.field(payload, "op")),
                                    ),
                                    scope,
                                    builder.field(payload, "op"),
                                    builder.field(payload, "exprs"),
                                ),
                            )
                        ),
                    ),
                    (
                        "prefix_op",
                        prefix_case(
                            library,
                            context,
                            path,
                            scope,
                            lambda payload: (
                                "Prefix op ",
                                library.call("prefix_op_debug", builder.field(payload, "op")),
                            ),
                        ),
                    ),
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
                            "cast (",
                            "as",
                            lambda payload: library.call(
                                "to_sql_type", primitive(library, builder.field(payload, "type"))
                            ),
                        ),
                    ),
                    ("exists", exists_case(library, context, path, scope)),
                    ("collate", collate_case(library, context, path, scope)),
                    ("like", like_case(library, context, path, scope, "glob")),
                    ("between", between_case(library, context, path, scope, simple)),
                    ("case", case_case(library, context, path, scope)),
                    ("paren", parenthesis_case(library, context, path, scope)),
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
                "inserted",
                library.push(builder.use("out"), builder.use("inserted")),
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
                                        "string_less", builder.tuple(builder.use("inserted"), builder.use("previous"))
                                    )
                                ),
                                builder.module_builder.return_label("insertion"),
                            ),
                            library.list_set(builder.use("out"), library.cell_value("j"), builder.use("previous")),
                            library.list_set(
                                builder.use("out"),
                                library.sub(library.cell_value("j"), library.int_(1)),
                                builder.use("inserted"),
                            ),
                            library.cell_set("j", library.sub(library.cell_value("j"), library.int_(1))),
                        )
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )

    library.function(
        "frame_bound_build",
        ("tup", "query_context", ("list", "str"), "scope", "frame_bound"),
        "str",
        lambda: frame_bound_build(library),
    )

    library.function(
        "window_frame_build",
        ("tup", "query_context", ("list", "str"), "scope", "window_frame"),
        "str",
        lambda: window_frame_build(library, context, path, scope),
    )

    # ---- binary operators

    def do_binary_operator():
        operator = library.argument_element(3)
        operands = library.argument_element(4)

        def operand_count_error():
            return builder.sequence(
                context_error(
                    library, path, "Operator ", library.call("bin_op_debug", operator), " requires exactly 2 operands"
                ),
                library.return_value(empty_built(library)),
            )

        def boolean_result(optional):
            return built(
                library, one_binding_type(library, simple(library, "bool", optional)), text(library, builder.use("out"))
            )

        def in_branch():
            return builder.sequence(
                library.if_(
                    library.not_(library.equal(library.length(operands), library.int_(2))), operand_count_error()
                ),
                builder.let(
                    "token",
                    library.if_value(library.is_tag(operator, ["in"]), library.string("in"), library.string("not in")),
                ),
                library.call_method(context, "set_parent", library.variant("parent", "comparison")),
                builder.let(
                    "left_built",
                    build(
                        library,
                        context,
                        path_push(library, path, "Operand 0"),
                        scope,
                        library.get(operands, library.int_(0)),
                    ),
                ),
                builder.let("right_operand", library.get(operands, library.int_(1))),
                builder.let(
                    "array_parameter",
                    library.match(
                        library.accessor(builder.use("right_operand"), "view"),
                        "right_view",
                        [
                            (
                                "param",
                                library.if_value(
                                    builder.field(builder.use("right_view"), "type", "arr"),
                                    library.some("expr", builder.use("right_operand")),
                                    library.none("expr"),
                                ),
                            ),
                            (
                                "lit_array",
                                library.if_value(
                                    library.equal(library.length(builder.use("right_view")), library.int_(1)),
                                    library.match(
                                        library.accessor(
                                            library.get(builder.use("right_view"), library.int_(0)), "view"
                                        ),
                                        "first_view",
                                        [
                                            (
                                                "param",
                                                library.if_value(
                                                    builder.field(builder.use("first_view"), "type", "arr"),
                                                    library.some(
                                                        "expr", library.get(builder.use("right_view"), library.int_(0))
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
                        ],
                        library.none("expr"),
                    ),
                ),
                builder.let("out", new_tokens(library)),
                builder.match_of(
                    builder.use("array_parameter"),
                    "parameter",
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
                                    builder.use("parameter"),
                                ),
                            ),
                            *in_array_check(library, context, path),
                            tokens_push(library, builder.use("out"), builder.field(builder.use("left_built"), "sql")),
                            tokens_push(library, builder.use("out"), builder.use("token")),
                            tokens_push(library, builder.use("out"), "(select value from"),
                            tokens_push(library, builder.use("out"), builder.field(builder.use("right_built"), "sql")),
                            tokens_push(library, builder.use("out"), ")"),
                            library.return_value(
                                boolean_result(any_optional(library, builder.field(builder.use("left_built"), "type")))
                            ),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
                library.call_method(context, "set_parent", library.variant("parent", "in_list")),
                builder.let(
                    "right_built",
                    build(library, context, path_push(library, path, "Operand 1"), scope, builder.use("right_operand")),
                ),
                *in_set_check(
                    library,
                    context,
                    path,
                    lambda: context_error(
                        library,
                        path,
                        "Operator ",
                        library.call("bin_op_debug", operator),
                        " arms record type lengths don't match: left has ",
                        library.to_string(library.length(builder.use("left_types"))),
                        " fields and right has ",
                        library.to_string(library.length(builder.use("right_types"))),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("left_built"), "sql")),
                tokens_push(library, builder.use("out"), builder.use("token")),
                tokens_push(library, builder.use("out"), builder.field(builder.use("right_built"), "sql")),
                library.return_value(
                    boolean_result(any_optional(library, builder.use("left_types"), builder.use("right_types")))
                ),
            )

        def compare_branch():
            return builder.sequence(
                library.if_(
                    library.not_(library.equal(library.length(operands), library.int_(2))), operand_count_error()
                ),
                builder.let(
                    "token",
                    library.match(
                        operator,
                        "_",
                        [(tag, library.string(token)) for tag, token in COMPARE_TOKENS.items()],
                        library.string(""),
                    ),
                ),
                library.call_method(context, "set_parent", library.variant("parent", "comparison")),
                builder.let(
                    "left_built",
                    build(
                        library,
                        context,
                        path_push(library, path, "Operand 0"),
                        scope,
                        library.get(operands, library.int_(0)),
                    ),
                ),
                library.call_method(context, "set_parent", library.variant("parent", "comparison")),
                builder.let(
                    "right_built",
                    build(
                        library,
                        context,
                        path_push(library, path, "Operand 1"),
                        scope,
                        library.get(operands, library.int_(1)),
                    ),
                ),
                builder.let("left_types", builder.field(builder.use("left_built"), "type")),
                builder.let("right_types", builder.field(builder.use("right_built"), "type")),
                library.if_(
                    library.and_(
                        library.less(library.int_(0), library.length(builder.use("left_types"))),
                        library.less(library.int_(0), library.length(builder.use("right_types"))),
                    ),
                    library.if_else(
                        library.equal(
                            library.length(builder.use("left_types")), library.length(builder.use("right_types"))
                        ),
                        [
                            library.drop(
                                library.call(
                                    "check_general_same",
                                    builder.tuple(context, path, builder.use("left_types"), builder.use("right_types")),
                                )
                            )
                        ],
                        [
                            context_error(
                                library,
                                path,
                                "Operator ",
                                library.call("bin_op_debug", operator),
                                " arms record type lengths don't match: left has ",
                                library.to_string(library.length(builder.use("left_types"))),
                                " fields and right has ",
                                library.to_string(library.length(builder.use("right_types"))),
                            )
                        ],
                    ),
                ),
                builder.let("is_null_check", library.is_tag(operator, NULL_CHECKS)),
                library.if_(
                    builder.use("is_null_check"),
                    *[
                        library.if_(
                            library.and_(
                                library.is_tag(
                                    library.accessor(library.get(operands, library.int_(side)), "view"), ["lit_null"]
                                ),
                                library.less(library.int_(0), library.length(builder.use(other))),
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
                        for side, other in [(1, "left_types"), (0, "right_types")]
                    ],
                ),
                builder.let("out", new_tokens(library)),
                tokens_push(library, builder.use("out"), builder.field(builder.use("left_built"), "sql")),
                tokens_push(library, builder.use("out"), builder.use("token")),
                tokens_push(library, builder.use("out"), builder.field(builder.use("right_built"), "sql")),
                library.return_value(
                    boolean_result(
                        library.and_(
                            library.not_(builder.use("is_null_check")),
                            any_optional(library, builder.use("left_types"), builder.use("right_types")),
                        )
                    )
                ),
            )

        def other_branch():
            return builder.sequence(
                library.if_(
                    library.is_tag(operator, ["bitwise_xor"]),
                    context_error(library, path, "SQLite has no bitwise xor operator"),
                    library.return_value(empty_built(library)),
                ),
                builder.let(
                    "token",
                    library.match(
                        operator,
                        "_",
                        [(tag, library.string(token)) for tag, token in OTHER_TOKENS.items()],
                        library.string(""),
                    ),
                ),
                builder.let("out", new_tokens(library)),
                library.cell("unified_type", library.none("type")),
                library.cell("any_optional", library.false()),
                library.cell("i", library.int_(0)),
                library.each(
                    operands,
                    "operand",
                    builder.module_builder.labeled(
                        "operand_iteration",
                        builder.sequence(
                            library.if_(
                                library.less(library.int_(0), library.cell_value("i")),
                                tokens_push(library, builder.use("out"), builder.use("token")),
                            ),
                            builder.let(
                                "operand_path",
                                path_push(library, path, "Operand ", library.to_string(library.cell_value("i"))),
                            ),
                            library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
                            builder.let(
                                "operand_built",
                                build(library, context, builder.use("operand_path"), scope, builder.use("operand")),
                            ),
                            builder.let(
                                "operand_sql",
                                library.if_value(
                                    library.is_tag(
                                        library.accessor(builder.use("operand"), "view"), ["bin_op", "bin_op_chain"]
                                    ),
                                    library.concatenate("( ", builder.field(builder.use("operand_built"), "sql"), " )"),
                                    builder.field(builder.use("operand_built"), "sql"),
                                ),
                            ),
                            builder.match_of(
                                library.call(
                                    "assert_scalar",
                                    builder.tuple(
                                        library.accessor(context, "errs"),
                                        builder.use("operand_path"),
                                        builder.field(builder.use("operand_built"), "type"),
                                    ),
                                ),
                                "operand_type",
                                None,
                                ("none", builder.module_builder.return_label("operand_iteration")),
                                (
                                    "some",
                                    builder.sequence(
                                        library.cell_set(
                                            "any_optional",
                                            library.or_(
                                                library.cell_value("any_optional"),
                                                builder.field(builder.use("operand_type"), "opt"),
                                            ),
                                        ),
                                        library.if_(
                                            library.is_tag(operator, ARITHMETIC_OPERATORS),
                                            library.if_(
                                                library.not_(
                                                    library.and_(
                                                        library.not_(
                                                            library.is_tag(
                                                                primitive(library, builder.use("operand_type")),
                                                                ["any_null", "any_int", "i32", "i64", "auto"],
                                                            )
                                                        ),
                                                        library.not_(
                                                            library.is_tag(
                                                                operator, ["plus", "minus", "multiply", "divide"]
                                                            )
                                                        ),
                                                    )
                                                ),
                                                library.if_(
                                                    library.not_(
                                                        library.is_tag(
                                                            primitive(library, builder.use("operand_type")),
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
                                                    context_error(
                                                        library,
                                                        builder.use("operand_path"),
                                                        "Arithmetic/Bitwise operator ",
                                                        library.call("bin_op_debug", operator),
                                                        " not supported for type ",
                                                        primitive_debug(library, builder.use("operand_type")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        library.if_(
                                            library.and_(
                                                library.is_tag(operator, ["and", "or"]),
                                                library.not_(
                                                    library.is_tag(
                                                        primitive(library, builder.use("operand_type")),
                                                        ["any_null", "bool"],
                                                    )
                                                ),
                                            ),
                                            context_error(
                                                library,
                                                builder.use("operand_path"),
                                                "Logical operator ",
                                                library.call("bin_op_debug", operator),
                                                " not supported for type ",
                                                primitive_debug(library, builder.use("operand_type")),
                                            ),
                                        ),
                                        library.cell_set(
                                            "unified_type",
                                            library.some(
                                                "type",
                                                library.match(
                                                    library.cell_value("unified_type"),
                                                    "previous_type",
                                                    [
                                                        (
                                                            "some",
                                                            library.call(
                                                                "check_general_same_type",
                                                                builder.tuple(
                                                                    context,
                                                                    path,
                                                                    builder.use("previous_type"),
                                                                    builder.use("operand_type"),
                                                                ),
                                                            ),
                                                        ),
                                                        ("none", builder.use("operand_type")),
                                                    ],
                                                ),
                                            ),
                                        ),
                                        tokens_push(library, builder.use("out"), builder.use("operand_sql")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "result_type",
                    library.if_value(
                        library.is_tag(operator, ["like", "glob", "regexp", "match"]),
                        simple(library, "bool", library.cell_value("any_optional")),
                        library.if_value(
                            library.is_tag(operator, ["string_concat"]),
                            simple(library, "string", library.cell_value("any_optional")),
                            library.match(
                                library.cell_value("unified_type"),
                                "unified",
                                [("some", builder.use("unified")), ("none", simple(library, "i32"))],
                            ),
                        ),
                    ),
                ),
                library.return_value(
                    built(
                        library,
                        one_binding_type(library, builder.use("result_type")),
                        text(library, builder.use("out")),
                    )
                ),
            )

        return [
            library.if_(library.is_tag(operator, ["in", "not_in"]), in_branch()),
            library.if_(library.is_tag(operator, list(COMPARE_TOKENS)), compare_branch()),
            other_branch(),
        ]

    library.function(
        "do_bin_op",
        ("tup", "query_context", ("list", "str"), "scope", "bin_op", ("list", "expr")),
        "built",
        do_binary_operator,
    )

    # ---- constructors

    library.make_expr = partial(make_expr, library)
    for tag, spec, _ in LITERALS:
        library.function(
            tag, spec, "expr", lambda tag=tag: [library.return_value(make_expr(library, tag, builder.use("arg")))]
        )
    library.function(
        "lit_null", "type", "expr", lambda: [library.return_value(make_expr(library, "lit_null", library.arg("type")))]
    )
    library.function(
        "lit_array",
        ("list", "expr"),
        "expr",
        lambda: [library.return_value(make_expr(library, "lit_array", builder.use("arg")))],
    )
    library.function(
        "expr_paren", "expr", "expr", lambda: [library.return_value(make_expr(library, "paren", builder.use("arg")))]
    )
    library.function(
        "expr_param",
        ("tup", "str", "type"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "param",
                    library.make_record(
                        "param", entry("name", library.argument_element(0)), entry("type", library.argument_element(1))
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_field",
        "field",
        "expr",
        lambda: [library.return_value(make_expr(library, "field", library.call("field_to_ref", builder.use("arg"))))],
    )
    library.function(
        "field_to_ref",
        "field",
        "field_ref",
        lambda: [
            library.return_value(
                library.make_record(
                    "field_ref",
                    entry("field_id", library.accessor(builder.use("arg"), "key")),
                    entry("table_id", library.accessor(library.accessor(builder.use("arg"), "table"), "id")),
                )
            )
        ],
    )
    library.function(
        "expr_field_ref",
        ("tup", "str", "str"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "field",
                    library.make_record(
                        "field_ref",
                        entry("field_id", library.argument_element(1)),
                        entry("table_id", library.argument_element(0)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_bin_op",
        ("tup", "expr", "bin_op", "expr"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "bin_op",
                    library.make_record(
                        "expr_bin_op",
                        entry("left", library.argument_element(0)),
                        entry("op", library.argument_element(1)),
                        entry("right", library.argument_element(2)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_bin_op_chain",
        ("tup", "bin_op", ("list", "expr")),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "bin_op_chain",
                    library.make_record(
                        "expr_bin_op_chain",
                        entry("op", library.argument_element(0)),
                        entry("exprs", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_prefix_op",
        ("tup", "prefix_op", "expr"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "prefix_op",
                    library.make_record(
                        "expr_prefix_op",
                        entry("op", library.argument_element(0)),
                        entry("right", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_between",
        ("tup", "expr", "bool", "expr", "expr"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "between",
                    library.make_record(
                        "expr_between",
                        entry("e", library.argument_element(0)),
                        entry("negated", library.argument_element(1)),
                        entry("low", library.argument_element(2)),
                        entry("high", library.argument_element(3)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_call", "expr_call", "expr", lambda: [library.return_value(make_expr(library, "call", builder.use("arg")))]
    )
    library.function(
        "expr_case",
        ("tup", ("opt", "expr"), ("list", ("tup", "expr", "expr")), ("opt", "expr")),
        "expr",
        lambda: [
            builder.let("conditions", library.new_list("case_branch")),
            library.each(
                library.argument_element(1),
                "branch",
                library.push(
                    builder.use("conditions"),
                    library.make_record(
                        "case_branch",
                        entry("cond", library.tuple_element(builder.use("branch"), 0)),
                        entry("res", library.tuple_element(builder.use("branch"), 1)),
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
                        entry("conditions", builder.use("conditions")),
                        entry("else_", library.argument_element(2)),
                    ),
                )
            ),
        ],
    )
    library.function(
        "expr_cast",
        ("tup", "expr", "type"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "cast",
                    library.make_record(
                        "expr_cast", entry("e", library.argument_element(0)), entry("type", library.argument_element(1))
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_collate",
        ("tup", "expr", "str"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "collate",
                    library.make_record(
                        "expr_collate",
                        entry("e", library.argument_element(0)),
                        entry("collation", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_exists",
        "select",
        "expr",
        lambda: [library.return_value(make_expr(library, "exists", builder.use("arg")))],
    )
    library.function(
        "expr_select",
        "select",
        "expr",
        lambda: [library.return_value(make_expr(library, "select", builder.use("arg")))],
    )
    library.function(
        "expr_like",
        ("tup", "expr", "expr", ("opt", "expr"), "bool"),
        "expr",
        lambda: [
            library.return_value(
                make_expr(
                    library,
                    "like",
                    library.make_record(
                        "expr_like",
                        entry("expr", library.argument_element(0)),
                        entry("pattern", library.argument_element(1)),
                        entry("escape", library.argument_element(2)),
                        entry("glob", library.argument_element(3)),
                    ),
                )
            )
        ],
    )
    library.function(
        "expr_window",
        ("tup", "expr", ("list", "expr"), ("list", ("tup", "expr", "order")), ("opt", "window_frame")),
        "expr",
        lambda: [
            builder.let("order_bys", library.call("order_bys", library.argument_element(2))),
            library.return_value(
                make_expr(
                    library,
                    "window",
                    library.make_record(
                        "expr_window",
                        entry("expr", library.argument_element(0)),
                        entry("partition_by", library.argument_element(1)),
                        entry("order_by", builder.use("order_bys")),
                        entry("frame", library.argument_element(3)),
                    ),
                )
            ),
        ],
    )
    library.function(
        "fixed_offset",
        ("tup", "long", "int"),
        "fixed_offset",
        lambda: [
            library.return_value(
                library.make_record(
                    "fixed_offset",
                    entry("ms", library.argument_element(0)),
                    entry("offset_minutes", library.argument_element(1)),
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
                "expression_order",
                library.push(
                    builder.use("out"),
                    library.make_record(
                        "order_by",
                        entry("expr", library.tuple_element(builder.use("expression_order"), 0)),
                        entry("order", library.tuple_element(builder.use("expression_order"), 1)),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )
    library.function(
        "window_frame",
        ("tup", "frame_type", "frame_bound", ("opt", "frame_bound"), ("opt", "frame_exclude")),
        "window_frame",
        lambda: [
            library.return_value(
                library.make_record(
                    "window_frame",
                    entry("end", library.argument_element(2)),
                    entry("exclude", library.argument_element(3)),
                    entry("start", library.argument_element(1)),
                    entry("type", library.argument_element(0)),
                )
            )
        ],
    )

    # ---- helpers.rs

    library.call_of = partial(call_of, library)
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
            "expr_field_" + name,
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
    library.enum("fn_opt", ["never", "any_arg", "always"])
    for tag in ["never", "any_arg", "always"]:
        library.function(
            "fn_opt_" + tag, "()", "fn_opt", lambda tag=tag: [library.return_value(library.variant("fn_opt", tag))]
        )
    argument_types = library.argument_element(2)

    compute_type(
        library,
        "first_opt",
        [("x", "()")],
        lambda: [
            *first_type(library, argument_types),
            library.return_value(
                one_binding_type(library, library.with_flag(builder.use("argument_type"), "opt", library.true()))
            ),
        ],
    )
    compute_type(
        library,
        "const",
        [("type", "type")],
        lambda: [library.return_value(one_binding_type(library, library.inner("type")))],
    )
    compute_type(
        library,
        "coalesce",
        [("x", "()")],
        lambda: [
            library.cell("unified_type", library.none("type")),
            library.cell("all_optional", library.true()),
            library.range_(
                library.length(argument_types),
                "i",
                builder.let(
                    "argument_path",
                    path_push(library, library.argument_element(1), "Arg ", library.to_string(builder.use("i"))),
                ),
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.accessor(library.argument_element(0), "errs"),
                            builder.use("argument_path"),
                            library.get(argument_types, builder.use("i")),
                        ),
                    ),
                    "argument_type",
                    None,
                    ("none", builder.sequence()),
                    (
                        "some",
                        builder.sequence(
                            library.cell_set(
                                "all_optional",
                                library.and_(
                                    library.cell_value("all_optional"),
                                    builder.field(builder.use("argument_type"), "opt"),
                                ),
                            ),
                            library.cell_set(
                                "unified_type",
                                library.some(
                                    "type",
                                    library.match(
                                        library.cell_value("unified_type"),
                                        "previous_type",
                                        [
                                            (
                                                "some",
                                                library.call(
                                                    "check_general_same_type",
                                                    builder.tuple(
                                                        library.argument_element(0),
                                                        builder.use("argument_path"),
                                                        builder.use("previous_type"),
                                                        builder.use("argument_type"),
                                                    ),
                                                ),
                                            ),
                                            ("none", builder.use("argument_type")),
                                        ],
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                library.cell_value("unified_type"),
                "unified",
                None,
                (
                    "none",
                    builder.sequence(
                        library.context_error_in(
                            library.argument_element(0),
                            library.argument_element(1),
                            "coalesce requires at least one argument",
                        ),
                        library.return_value(library.new_list("binding_type")),
                    ),
                ),
                (
                    "some",
                    library.return_value(
                        one_binding_type(
                            library,
                            library.with_flag(builder.use("unified"), "opt", library.cell_value("all_optional")),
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
                library.not_(library.equal(library.length(argument_types), library.int_(2))),
                library.context_error_in(
                    library.argument_element(0), library.argument_element(1), "nullif requires exactly 2 arguments"
                ),
                library.return_value(library.new_list("binding_type")),
            ),
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.accessor(library.argument_element(0), "errs"),
                        path_push(library, library.argument_element(1), "Arg 0"),
                        library.get(argument_types, library.int_(0)),
                    ),
                ),
                "first_type",
                None,
                ("none", library.return_value(library.new_list("binding_type"))),
                (
                    "some",
                    builder.match_of(
                        library.call(
                            "assert_scalar",
                            builder.tuple(
                                library.accessor(library.argument_element(0), "errs"),
                                path_push(library, library.argument_element(1), "Arg 1"),
                                library.get(argument_types, library.int_(1)),
                            ),
                        ),
                        "second_type",
                        None,
                        ("none", library.return_value(library.new_list("binding_type"))),
                        (
                            "some",
                            builder.sequence(
                                library.drop(
                                    library.call(
                                        "check_general_same_type",
                                        builder.tuple(
                                            library.argument_element(0),
                                            library.argument_element(1),
                                            builder.use("first_type"),
                                            builder.use("second_type"),
                                        ),
                                    )
                                ),
                                library.return_value(
                                    one_binding_type(
                                        library, library.with_flag(builder.use("first_type"), "opt", library.true())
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
                        library.argument_element(0),
                        library.argument_element(1),
                        "This function requires a string argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.return_value(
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
                        library.argument_element(0),
                        library.argument_element(1),
                        "length requires a string or bytes argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.return_value(
                    one_binding_type(
                        library, simple(library, "i64", builder.field(builder.use("argument_type"), "opt"))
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
                        library.argument_element(0),
                        library.argument_element(1),
                        "abs requires a numeric argument, but got ",
                        primitive_debug(library, builder.use("argument_type")),
                    ),
                ),
                library.return_value(one_binding_type(library, builder.use("argument_type"))),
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
                library.length(argument_types),
                "i",
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.accessor(library.argument_element(0), "errs"),
                            path_push(
                                library, library.argument_element(1), "Arg ", library.to_string(builder.use("i"))
                            ),
                            library.get(argument_types, builder.use("i")),
                        ),
                    ),
                    "argument_type",
                    None,
                    (
                        "some",
                        library.cell_set(
                            "any_optional",
                            library.or_(
                                library.cell_value("any_optional"), builder.field(builder.use("argument_type"), "opt")
                            ),
                        ),
                    ),
                    ("none", builder.sequence()),
                ),
            ),
            library.return_value(
                one_binding_type(
                    library,
                    library.make_record(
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
                            library.make_record(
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
                library.length(argument_types),
                "i",
                builder.match_of(
                    library.call(
                        "assert_scalar",
                        builder.tuple(
                            library.accessor(library.argument_element(0), "errs"),
                            path_push(
                                library, library.argument_element(1), "Arg ", library.to_string(builder.use("i"))
                            ),
                            library.get(argument_types, builder.use("i")),
                        ),
                    ),
                    "argument_type",
                    None,
                    (
                        "some",
                        builder.sequence(
                            library.cell_set(
                                "any_optional",
                                library.or_(
                                    library.cell_value("any_optional"),
                                    builder.field(builder.use("argument_type"), "opt"),
                                ),
                            ),
                            library.if_(
                                library.not_(library.is_some(library.cell_value("first"))),
                                library.cell_set("first", library.some("type", builder.use("argument_type"))),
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
                            library.argument_element(0),
                            library.argument_element(1),
                            "This function requires at least one argument",
                        ),
                        library.return_value(library.new_list("binding_type")),
                    ),
                ),
                (
                    "some",
                    library.return_value(
                        one_binding_type(
                            library,
                            library.with_flag(builder.use("first_type"), "opt", library.cell_value("any_optional")),
                        )
                    ),
                ),
            ),
        ],
    )
    compute_type(
        library,
        "as_utc",
        [("x", "()")],
        lambda: [
            builder.let("second_argument_types", library.get(argument_types, library.int_(1))),
            library.if_(
                library.less(library.int_(0), library.length(builder.use("second_argument_types"))),
                library.if_(
                    library.not_(
                        library.is_tag(
                            primitive(
                                library,
                                builder.field(
                                    library.get(builder.use("second_argument_types"), library.int_(0)), "type"
                                ),
                            ),
                            ["fixed_offset_time"],
                        )
                    ),
                    library.context_error_in(
                        library.argument_element(0),
                        library.argument_element(1),
                        "This method only operates on fixed-offset timestamps, but the argument is of type ",
                        primitive_debug(
                            library,
                            builder.field(library.get(builder.use("second_argument_types"), library.int_(0)), "type"),
                        ),
                    ),
                ),
            ),
            library.return_value(one_binding_type(library, simple(library, "utctime_ms"))),
        ],
    )

    for function_name in ["avg", "max", "min", "sum"]:
        library.function(
            "fn_" + function_name,
            "expr",
            "expr",
            lambda function_name=function_name: [
                library.return_value(
                    call_of(
                        library,
                        library.string(function_name),
                        library.new_list("expr", builder.use("arg")),
                        compute_type_new(library, "first_opt"),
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
                    library,
                    library.string("count"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "const", entry("type", simple(library, "i64"))),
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
                call_of(
                    library,
                    library.string("count"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "const", entry("type", simple(library, "i64"))),
                    library.true(),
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
                        library,
                        library.string(function_name),
                        library.new_list("expr"),
                        compute_type_new(library, "const", entry("type", simple(library, "i64"))),
                    )
                )
            ],
        )
    library.function(
        "fn_coalesce",
        ("list", "expr"),
        "expr",
        lambda: [
            library.return_value(
                call_of(library, library.string("coalesce"), builder.use("arg"), compute_type_new(library, "coalesce"))
            )
        ],
    )
    library.function(
        "fn_nullif",
        ("tup", "expr", "expr"),
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library,
                    library.string("nullif"),
                    library.new_list("expr", library.argument_element(0), library.argument_element(1)),
                    compute_type_new(library, "nullif"),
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
                    library,
                    library.argument_element(0),
                    library.new_list("expr", library.argument_element(1)),
                    compute_type_new(library, "str_to_str"),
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
                call_of(
                    library,
                    library.string("length"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "length"),
                )
            )
        ],
    )
    library.function(
        "fn_abs",
        "expr",
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library,
                    library.string("abs"),
                    library.new_list("expr", builder.use("arg")),
                    compute_type_new(library, "abs"),
                )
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
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    compute_type_new(
                        library,
                        "fixed",
                        entry("ret", library.argument_element(2)),
                        entry("opt", library.argument_element(3)),
                    ),
                )
            )
        ],
    )
    library.function(
        "fn_same_as_first",
        ("tup", "str", ("list", "expr")),
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    compute_type_new(library, "same_as_first"),
                )
            )
        ],
    )
    library.function(
        "as_utc",
        "expr",
        "expr",
        lambda: [
            library.return_value(
                call_of(
                    library,
                    library.string("strftime"),
                    library.new_list(
                        "expr", library.call("lit_string", library.string("%Y-%m-%d %H:%M:%f")), builder.use("arg")
                    ),
                    compute_type_new(library, "as_utc"),
                )
            )
        ],
    )
    library.function(
        "compute_type_const",
        "type",
        "compute_type",
        lambda: [
            library.return_value(
                library.as_type(compute_type_new(library, "const", entry("type", builder.use("arg"))), "compute_type")
            )
        ],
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
        library.function(
            "primitive_" + tag,
            "()",
            "type_prim",
            lambda tag=tag: [library.return_value(library.variant("type_prim", tag))],
        )
