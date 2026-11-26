"""Shared expression-part builders of the good-ormning ports (sqlite, pg, mariadb): the expression helpers and case
builders the dialects' `expr.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..source_builder import entry
from .common import text, tokens_push_identifier, new_tokens, tokens_push
from .schema_common import SEPARATOR

PREFIX_OPERATORS = [("bitwise_not", "BitwiseNot", "~"), ("minus", "Minus", "-"), ("not", "Not", "not")]


def binding_key(library, binding):
    builder = library.builder
    return library.concatenate(builder.field(binding, "table_id"), SEPARATOR, builder.field(binding, "id"))


def error(library, errors, path, *message):
    builder = library.builder
    return library.call_method(errors, "err", builder.tuple(path, library.concatenate(*message)))


def context_error(library, path, *message):
    return error(library, library.accessor(library.argument_element(0), "errs"), path, *message)


def path_push(library, path, *segments):
    builder = library.builder
    return library.call("path_push", builder.tuple(path, library.concatenate(*segments)))


def primitive(library, type_):
    builder = library.builder
    return builder.field(type_, "type", "type")


def primitive_debug(library, type_):
    return library.call("primitive_debug", primitive(library, type_))


def option_debug(library, option):
    builder = library.builder
    return library.match(
        option,
        "option_value",
        [
            ("some", library.concatenate("Some(", library.call("string_debug", builder.use("option_value")), ")")),
            ("none", library.string("None")),
        ],
    )


def negation_unless(library, flag):
    return library.if_value(flag, library.string(""), library.string("not "))


def one_binding_type(library, type_):
    return library.new_list(
        "binding_type",
        library.make_record("binding_type", entry("binding", empty_binding(library)), entry("type", type_)),
    )


def empty_binding(library):
    return library.make_record("binding", entry("id", library.string("")), entry("table_id", library.string("")))


def simple(library, tag, optional=None):
    return library.make_record(
        "type",
        entry("arr", library.false()),
        entry("opt", optional if optional is not None else library.false()),
        entry(
            "type",
            library.make_record(
                "type_simple", entry("custom", library.none("str")), entry("type", library.variant("type_prim", tag))
            ),
        ),
    )


def build(library, context, path, scope, expr):
    builder = library.builder
    return library.call("expr_build", builder.tuple(context, path, scope, expr))


def built(library, type_list, sql):
    return library.make_record("built", entry("type", type_list), entry("sql", sql))


def empty_built(library):
    return built(library, library.new_list("binding_type"), library.string(""))


def any_optional(library, *lists):
    """Whether any type in the binding type lists is optional."""
    builder = library.builder
    label = library.label("any_optional")
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            *[
                library.each(
                    binding_types,
                    "element",
                    library.if_(
                        builder.field(builder.use("element"), "type", "opt"),
                        builder.module_builder.return_to(label, library.true()),
                    ),
                )
                for binding_types in lists
            ],
            builder.module_builder.return_to(label, library.false()),
        ),
    )


def literal(library, tag, sql):
    return library.return_value(built(library, one_binding_type(library, simple(library, tag)), sql))


def field_ref_debug(library, field_reference):
    builder = library.builder
    return library.concatenate(
        "FieldRef { field_id: ",
        library.call("string_debug", builder.field(field_reference, "field_id")),
        ", table_id: ",
        library.call("string_debug", builder.field(field_reference, "table_id")),
        " }",
    )


def sub(library, context, path, scope, name, expr, segment):
    """`let name = build(library, expr)` under the path segment `segment` (a string or cat parts tuple)."""
    builder = library.builder
    segments = segment if isinstance(segment, tuple) else (segment,)
    return builder.let(name, build(library, context, path_push(library, path, *segments), scope, expr))


def order_list(library, context, path, scope, tokens, list_, segment):
    builder = library.builder
    return builder.sequence(
        library.cell("order_index", library.int_(0)),
        library.each(
            list_,
            "order_by",
            library.if_(
                library.less(library.int_(0), library.cell_value("order_index")), tokens_push(library, tokens, ",")
            ),
            builder.let(
                "order_built",
                build(
                    library,
                    context,
                    path_push(library, path, segment, library.to_string(library.cell_value("order_index"))),
                    scope,
                    builder.field(builder.use("order_by"), "expr"),
                ),
            ),
            tokens_push(library, tokens, builder.field(builder.use("order_built"), "sql")),
            tokens_push(library, tokens, library.call("order_sql", builder.field(builder.use("order_by"), "order"))),
            library.cell_set("order_index", library.add(library.cell_value("order_index"), library.int_(1))),
        ),
    )


def call_case(library, context, path, scope):
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), builder.field(payload, "func")),
        tokens_push(library, builder.use("out"), "("),
        library.if_(builder.field(payload, "distinct"), tokens_push(library, builder.use("out"), "distinct")),
        builder.let("argument_types", library.new_list(("list", "binding_type"))),
        library.cell("i", library.int_(0)),
        library.each(
            builder.field(payload, "args"),
            "argument",
            library.if_(
                library.less(library.int_(0), library.cell_value("i")), tokens_push(library, builder.use("out"), ",")
            ),
            builder.let(
                "argument_built",
                build(
                    library,
                    context,
                    path_push(library, path, "Call arg ", library.to_string(library.cell_value("i"))),
                    scope,
                    builder.use("argument"),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("argument_built"), "sql")),
            library.push(builder.use("argument_types"), builder.field(builder.use("argument_built"), "type")),
            library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
        ),
        library.if_(
            library.less(library.int_(0), library.length(builder.field(payload, "order_by"))),
            tokens_push(library, builder.use("out"), "order by"),
            order_list(
                library, context, path, scope, builder.use("out"), builder.field(payload, "order_by"), "Call order by "
            ),
        ),
        tokens_push(library, builder.use("out"), ")"),
        builder.match_of(
            builder.field(payload, "filter"),
            "filter_expr",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "filter (where"),
                    builder.let(
                        "filter_built",
                        build(library, context, path_push(library, path, "Filter"), scope, builder.use("filter_expr")),
                    ),
                    library.call(
                        "check_bool",
                        builder.tuple(
                            context,
                            path_push(library, path, "Filter"),
                            builder.field(builder.use("filter_built"), "type"),
                        ),
                    ),
                    tokens_push(library, builder.use("out"), builder.field(builder.use("filter_built"), "sql")),
                    tokens_push(library, builder.use("out"), ")"),
                ),
            ),
        ),
        library.return_value(
            built(
                library,
                builder.call(
                    builder.field(library.type_lowered("compute_type"), "compute"),
                    builder.tuple(builder.field(payload, "compute_type"), context, path, builder.use("argument_types")),
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def window_case(library, context, path, scope):
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, context, path, scope, "window_built", builder.field(payload, "expr"), "Window expr"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("window_built"), "sql")),
        tokens_push(library, builder.use("out"), "over ("),
        library.cell("first", library.true()),
        *window_spec_body(library, context, path, scope, payload, partial(order_list, library, context, path, scope)),
        tokens_push(library, builder.use("out"), ")"),
        library.return_value(
            built(library, builder.field(builder.use("window_built"), "type"), text(library, builder.use("out")))
        ),
    )


def select_case(library, context, path, scope):
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "("),
        builder.let("in_set_operator", library.is_tag(builder.use("parent"), ["in_list"])),
        library.call_method(context, "push_outer", library.call("scope_clone", scope)),
        builder.let(
            "select_built",
            library.call(
                "select_build",
                builder.tuple(
                    payload, context, path_push(library, path, "Subselect"), library.variant("res_count", "many")
                ),
            ),
        ),
        library.call_method(context, "pop_outer"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("select_built"), "sql")),
        tokens_push(library, builder.use("out"), ")"),
        builder.let("binding_types", library.new_list("binding_type")),
        library.each(
            builder.field(builder.use("select_built"), "type"),
            "binding_type",
            library.push(
                builder.use("binding_types"),
                library.if_value(
                    builder.use("in_set_operator"),
                    builder.use("binding_type"),
                    library.make_record(
                        "binding_type",
                        entry("binding", builder.field(builder.use("binding_type"), "binding")),
                        entry(
                            "type",
                            library.with_flag(
                                builder.field(builder.use("binding_type"), "type"), "opt", library.true()
                            ),
                        ),
                    ),
                ),
            ),
        ),
        library.return_value(built(library, builder.use("binding_types"), text(library, builder.use("out")))),
    )


def exists_case(library, context, path, scope):
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "exists ("),
        library.call_method(context, "push_outer", library.call("scope_clone", scope)),
        builder.let(
            "select_built",
            library.call(
                "select_build",
                builder.tuple(
                    payload, context, path_push(library, path, "Exists"), library.variant("res_count", "many")
                ),
            ),
        ),
        library.call_method(context, "pop_outer"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("select_built"), "sql")),
        tokens_push(library, builder.use("out"), ")"),
        library.return_value(
            built(library, one_binding_type(library, simple(library, "bool")), text(library, builder.use("out")))
        ),
    )


def collate_case(library, context, path, scope):
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, context, path, scope, "collated_built", builder.field(payload, "e"), "Collate"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("collated_built"), "sql")),
        tokens_push(library, builder.use("out"), "collate"),
        tokens_push(
            library,
            builder.use("out"),
            library.concatenate(
                '"',
                library.call(
                    "string_replace",
                    builder.tuple(builder.field(payload, "collation"), library.string('"'), library.string('""')),
                ),
                '"',
            ),
        ),
        library.return_value(
            built(library, builder.field(builder.use("collated_built"), "type"), text(library, builder.use("out")))
        ),
    )


def check_string(library, context, path, scope, binding_types, segment):
    builder = library.builder
    return builder.match_of(
        library.call(
            "assert_scalar",
            builder.tuple(library.accessor(context, "errs"), path_push(library, path, segment), binding_types),
        ),
        "general_type",
        None,
        (
            "some",
            library.drop(
                library.call(
                    "check_general_same_type",
                    builder.tuple(
                        context,
                        path_push(library, path, segment),
                        builder.use("general_type"),
                        simple(library, "string"),
                    ),
                )
            ),
        ),
        ("none", builder.sequence()),
    )


def between_case(library, context, path, scope, simple_type):
    """`simple_type`: the dialect's `simple` (a non-custom type)."""
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, context, path, scope, "between_built", builder.field(payload, "e"), "Between expr"),
        sub(library, context, path, scope, "low_built", builder.field(payload, "low"), "Between low"),
        sub(library, context, path, scope, "high_built", builder.field(payload, "high"), "Between high"),
        library.drop(
            library.call(
                "check_general_same",
                builder.tuple(
                    context,
                    path,
                    builder.field(builder.use("between_built"), "type"),
                    builder.field(builder.use("low_built"), "type"),
                ),
            )
        ),
        library.drop(
            library.call(
                "check_general_same",
                builder.tuple(
                    context,
                    path,
                    builder.field(builder.use("between_built"), "type"),
                    builder.field(builder.use("high_built"), "type"),
                ),
            )
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("between_built"), "sql")),
        library.if_(builder.field(payload, "negated"), tokens_push(library, builder.use("out"), "not")),
        tokens_push(library, builder.use("out"), "between"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("low_built"), "sql")),
        tokens_push(library, builder.use("out"), "and"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("high_built"), "sql")),
        library.return_value(
            built(
                library,
                one_binding_type(
                    library,
                    simple_type(
                        library,
                        "bool",
                        any_optional(
                            library,
                            builder.field(builder.use("between_built"), "type"),
                            builder.field(builder.use("low_built"), "type"),
                            builder.field(builder.use("high_built"), "type"),
                        ),
                    ),
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def case_case(library, context, path, scope):
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "case"),
        builder.let(
            "operand_type",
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
                                    library,
                                    context,
                                    path_push(library, path, "Case operand"),
                                    scope,
                                    builder.use("operand"),
                                ),
                            ),
                            tokens_push(
                                library, builder.use("out"), builder.field(builder.use("operand_built"), "sql")
                            ),
                            library.some(("list", "binding_type"), builder.field(builder.use("operand_built"), "type")),
                        ),
                    ),
                    ("none", library.none(("list", "binding_type"))),
                ],
            ),
        ),
        library.cell("result_type", library.none(("list", "binding_type"))),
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
                build(
                    library, context, builder.use("condition_path"), scope, builder.field(builder.use("branch"), "cond")
                ),
            ),
            builder.match_of(
                builder.use("operand_type"),
                "known_operand_type",
                None,
                (
                    "some",
                    library.drop(
                        library.call(
                            "check_general_same",
                            builder.tuple(
                                context,
                                builder.use("condition_path"),
                                builder.use("known_operand_type"),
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
                build(library, context, builder.use("result_path"), scope, builder.field(builder.use("branch"), "res")),
            ),
            library.cell_set(
                "result_type",
                library.some(
                    ("list", "binding_type"),
                    library.match(
                        library.cell_value("result_type"),
                        "previous_result_type",
                        [
                            (
                                "some",
                                library.call(
                                    "check_general_same",
                                    builder.tuple(
                                        context,
                                        builder.use("result_path"),
                                        builder.use("previous_result_type"),
                                        builder.field(builder.use("result_built"), "type"),
                                    ),
                                ),
                            ),
                            ("none", builder.field(builder.use("result_built"), "type")),
                        ],
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("result_built"), "sql")),
            library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
        ),
        builder.match_of(
            builder.field(payload, "else_"),
            "else_expr",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "else"),
                    builder.let(
                        "else_built",
                        build(library, context, path_push(library, path, "Case else"), scope, builder.use("else_expr")),
                    ),
                    library.cell_set(
                        "result_type",
                        library.some(
                            ("list", "binding_type"),
                            library.match(
                                library.cell_value("result_type"),
                                "previous_result_type",
                                [
                                    (
                                        "some",
                                        library.call(
                                            "check_general_same",
                                            builder.tuple(
                                                context,
                                                path_push(library, path, "Case else"),
                                                builder.use("previous_result_type"),
                                                builder.field(builder.use("else_built"), "type"),
                                            ),
                                        ),
                                    ),
                                    ("none", builder.field(builder.use("else_built"), "type")),
                                ],
                            ),
                        ),
                    ),
                    tokens_push(library, builder.use("out"), builder.field(builder.use("else_built"), "sql")),
                ),
            ),
        ),
        tokens_push(library, builder.use("out"), "end"),
        builder.match_of(
            library.cell_value("result_type"),
            "known_result_type",
            None,
            (
                "some",
                library.return_value(
                    built(library, builder.use("known_result_type"), text(library, builder.use("out")))
                ),
            ),
            (
                "none",
                builder.sequence(
                    context_error(library, path, "Case must have at least one branch"),
                    library.return_value(
                        built(library, library.new_list("binding_type"), text(library, builder.use("out")))
                    ),
                ),
            ),
        ),
    )


def parenthesis_case(library, context, path, scope):
    builder = library.builder
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, context, path, scope, "inner_built", builder.use("payload"), "Paren"),
        tokens_push(library, builder.use("out"), "("),
        tokens_push(library, builder.use("out"), builder.field(builder.use("inner_built"), "sql")),
        tokens_push(library, builder.use("out"), ")"),
        library.return_value(
            built(library, builder.field(builder.use("inner_built"), "type"), text(library, builder.use("out")))
        ),
    )


def quote_string(library, text):
    builder = library.builder
    return library.concatenate(
        "'", library.call("string_replace", builder.tuple(text, library.string("'"), library.string("''"))), "'"
    )


def frame_bound_build(library):
    builder = library.builder
    return [
        library.return_value(
            library.match(
                library.argument_element(3),
                "bound_expr",
                [
                    ("unbounded_preceding", library.string("unbounded preceding")),
                    (
                        "preceding",
                        library.concatenate(
                            builder.field(
                                build(
                                    library,
                                    library.argument_element(0),
                                    library.argument_element(1),
                                    library.argument_element(2),
                                    builder.use("bound_expr"),
                                ),
                                "sql",
                            ),
                            " preceding",
                        ),
                    ),
                    ("current_row", library.string("current row")),
                    (
                        "following",
                        library.concatenate(
                            builder.field(
                                build(
                                    library,
                                    library.argument_element(0),
                                    library.argument_element(1),
                                    library.argument_element(2),
                                    builder.use("bound_expr"),
                                ),
                                "sql",
                            ),
                            " following",
                        ),
                    ),
                    ("unbounded_following", library.string("unbounded following")),
                ],
            )
        )
    ]


def window_frame_build(library, context, path, scope):
    builder = library.builder
    frame = library.argument_element(3)
    return [
        builder.let("out", new_tokens(library)),
        tokens_push(
            library,
            builder.use("out"),
            library.match(
                builder.field(frame, "type"),
                "_",
                [
                    ("rows", library.string("rows")),
                    ("range", library.string("range")),
                    ("groups", library.string("groups")),
                ],
            ),
        ),
        builder.let(
            "start",
            library.call(
                "frame_bound_build",
                builder.tuple(context, path_push(library, path, "Start"), scope, builder.field(frame, "start")),
            ),
        ),
        builder.match_of(
            builder.field(frame, "end"),
            "frame_end",
            None,
            (
                "some",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "between"),
                    tokens_push(library, builder.use("out"), builder.use("start")),
                    tokens_push(library, builder.use("out"), "and"),
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.call(
                            "frame_bound_build",
                            builder.tuple(context, path_push(library, path, "End"), scope, builder.use("frame_end")),
                        ),
                    ),
                ),
            ),
            ("none", tokens_push(library, builder.use("out"), builder.use("start"))),
        ),
        builder.match_of(
            builder.field(frame, "exclude"),
            "frame_exclude",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "exclude"),
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.match(
                            builder.use("frame_exclude"),
                            "_",
                            [
                                ("current_row", library.string("current row")),
                                ("group", library.string("group")),
                                ("ties", library.string("ties")),
                                ("no_others", library.string("no others")),
                            ],
                        ),
                    ),
                ),
            ),
        ),
        library.return_value(text(library, builder.use("out"))),
    ]


def make_expr(library, tag, payload=None):
    return library.new("expr", entry("view", library.variant("expr_view", tag, payload)))


def call_of(library, name, arguments, compute, distinct=None):
    return make_expr(
        library,
        "call",
        library.make_record(
            "expr_call",
            entry("func", name),
            entry("args", arguments),
            entry("compute_type", library.as_type(compute, "compute_type")),
            entry("filter", library.none("expr")),
            entry("distinct", distinct if distinct is not None else library.false()),
            entry("order_by", library.new_list("order_by")),
        ),
    )


def first_type(library, argument_types):
    """`args.first().and_then(|a| a.0.first())`'s type, or return the empty type."""
    builder = library.builder
    return [
        library.if_(
            library.equal(library.length(argument_types), library.int_(0)),
            library.return_value(library.new_list("binding_type")),
        ),
        library.if_(
            library.equal(library.length(library.get(argument_types, library.int_(0))), library.int_(0)),
            library.return_value(library.new_list("binding_type")),
        ),
        builder.let(
            "argument_type",
            builder.field(library.get(library.get(argument_types, library.int_(0)), library.int_(0)), "type"),
        ),
    ]


def compute_type(library, name, fields, body):
    library.object("compute_type_" + name, fields, getters=False)
    library.implement_interface("compute_type_" + name, "compute_type", [("compute", body)])


def scalar_argument(library, argument_types, then):
    """The first argument's scalar type as `argument_type`, or return the empty type."""
    builder = library.builder
    return [
        library.if_(
            library.equal(library.length(argument_types), library.int_(0)),
            library.return_value(library.new_list("binding_type")),
        ),
        builder.match_of(
            library.call(
                "assert_scalar",
                builder.tuple(
                    library.accessor(library.argument_element(0), "errs"),
                    library.argument_element(1),
                    library.get(argument_types, library.int_(0)),
                ),
            ),
            "argument_type",
            None,
            ("none", library.return_value(library.new_list("binding_type"))),
            ("some", builder.sequence(*then())),
        ),
    ]


def compute_type_new(library, name, *pairs):
    builder = library.builder
    return library.new("compute_type_" + name, *(pairs or [entry("x", builder.tuple())]))


def parameter_case(library, context, path, scope, marker):
    """`marker()`: the SQL of the parameter (over the lets `parameter_type`, its type, and `parameter_number`, its
    1-based number)."""
    builder, module_builder = library.builder, library.module_builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("parameter_path", path_push(library, path, "Param (", builder.field(payload, "name"), ")")),
        builder.let("parameter_type", builder.field(payload, "type")),
        builder.let("argument_index", library.accessor(context, "arg_index")),
        library.cell("i", library.int_(0)),
        library.if_else(
            builder.call_method(builder.use("argument_index"), "has", builder.field(payload, "name")),
            [
                library.cell_set(
                    "i",
                    module_builder.as_(
                        builder.call_method(builder.use("argument_index"), "get", builder.field(payload, "name")),
                        module_builder.types_int(),
                    ),
                ),
                builder.let(
                    "previous_type",
                    builder.field(library.get(library.accessor(context, "args"), library.cell_value("i")), "type"),
                ),
                library.if_(
                    library.not_(
                        library.call(
                            "type_equal", builder.tuple(builder.use("parameter_type"), builder.use("previous_type"))
                        )
                    ),
                    context_error(
                        library,
                        builder.use("parameter_path"),
                        "Parameter ",
                        builder.field(payload, "name"),
                        " specified with multiple types: ",
                        library.call("type_debug", builder.use("parameter_type")),
                        ", ",
                        library.call("type_debug", builder.use("previous_type")),
                    ),
                ),
            ],
            [
                library.cell_set("i", library.length(library.accessor(context, "args"))),
                builder.call_method(
                    builder.use("argument_index"),
                    "put",
                    builder.tuple(
                        builder.field(payload, "name"),
                        module_builder.as_(library.cell_value("i"), library.type_lowered("int_box")),
                    ),
                ),
                library.push(library.accessor(context, "args"), payload),
            ],
        ),
        builder.let("parameter_number", library.to_string(library.add(library.cell_value("i"), library.int_(1)))),
        library.return_value(
            built(
                library,
                library.new_list(
                    "binding_type",
                    library.make_record(
                        "binding_type",
                        entry(
                            "binding",
                            library.make_record(
                                "binding",
                                entry("id", builder.field(payload, "name")),
                                entry("table_id", library.string("")),
                            ),
                        ),
                        entry("type", builder.use("parameter_type")),
                    ),
                ),
                marker(),
            )
        ),
    )


def outer_scopes_reversed(library, context, name, *statements):
    """A loop over the context's outer scopes, innermost first, each bound as `name`, running `statements`."""
    builder = library.builder
    return library.range_(
        library.accessor(context, "outer_length"),
        name + "j",
        builder.let(
            name,
            library.get(
                library.accessor(context, "outer"),
                library.sub(
                    library.sub(library.accessor(context, "outer_length"), library.int_(1)), builder.use(name + "j")
                ),
            ),
        ),
        *statements,
    )


def field_case(library, context, path, scope, qualified):
    """`qualified(payload)`: the statements writing the table-qualified field `payload` to `out`."""
    builder = library.builder
    payload = builder.use("payload")
    binding = library.make_record(
        "binding",
        entry("id", builder.field(payload, "field_id")),
        entry("table_id", builder.field(payload, "table_id")),
    )

    return builder.sequence(
        builder.let("name", binding),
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
                                library.not_(library.equal(builder.field(payload, "table_id"), library.string(""))),
                                builder.let("available", library.new_list("str")),
                                library.each(
                                    library.accessor(scope, "entries"),
                                    "scope_entry",
                                    library.push(
                                        builder.use("available"),
                                        library.if_value(
                                            library.equal(
                                                builder.field(builder.use("scope_entry"), "binding", "table_id"),
                                                library.string(""),
                                            ),
                                            builder.field(builder.use("scope_entry"), "binding", "id"),
                                            library.concatenate(
                                                builder.field(builder.use("scope_entry"), "binding", "table_id"),
                                                ".",
                                                builder.field(builder.use("scope_entry"), "binding", "id"),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let("sorted", library.call("strings_sorted", builder.use("available"))),
                                builder.let("quoted", library.new_list("str")),
                                library.each(
                                    builder.use("sorted"),
                                    "available_name",
                                    library.push(
                                        builder.use("quoted"),
                                        library.call("string_debug", builder.use("available_name")),
                                    ),
                                ),
                                context_error(
                                    library,
                                    path,
                                    "Expression references ",
                                    field_ref_debug(library, payload),
                                    " but this field isn't available here (available fields: [",
                                    library.join(builder.use("quoted"), ", "),
                                    "])",
                                ),
                                library.return_value(empty_built(library)),
                            ),
                            builder.let("found_list", library.new_list("type")),
                            library.each(
                                library.accessor(scope, "entries"),
                                "scope_entry",
                                library.if_(
                                    library.equal(
                                        builder.field(builder.use("scope_entry"), "binding", "id"),
                                        builder.field(payload, "field_id"),
                                    ),
                                    library.push(
                                        builder.use("found_list"), builder.field(builder.use("scope_entry"), "type")
                                    ),
                                ),
                            ),
                            library.if_(
                                library.equal(library.length(builder.use("found_list")), library.int_(0)),
                                builder.module_builder.labeled(
                                    "outer_search_all",
                                    outer_scopes_reversed(
                                        library,
                                        context,
                                        "outer_scope_all",
                                        library.each(
                                            library.accessor(builder.use("outer_scope_all"), "entries"),
                                            "scope_entry",
                                            library.if_(
                                                library.equal(
                                                    builder.field(builder.use("scope_entry"), "binding", "id"),
                                                    builder.field(payload, "field_id"),
                                                ),
                                                library.push(
                                                    builder.use("found_list"),
                                                    builder.field(builder.use("scope_entry"), "type"),
                                                ),
                                            ),
                                        ),
                                        library.if_(
                                            library.less(library.int_(0), library.length(builder.use("found_list"))),
                                            builder.module_builder.return_label("outer_search_all"),
                                        ),
                                    ),
                                ),
                            ),
                            library.if_(
                                library.less(library.int_(1), library.length(builder.use("found_list"))),
                                context_error(
                                    library,
                                    path,
                                    "Field ",
                                    library.call("string_debug", builder.field(payload, "field_id")),
                                    " is ambiguous (found in multiple tables)",
                                ),
                                library.return_value(empty_built(library)),
                            ),
                            library.if_(
                                library.equal(library.length(builder.use("found_list")), library.int_(0)),
                                context_error(
                                    library,
                                    path,
                                    "Field ",
                                    library.call("string_debug", builder.field(payload, "field_id")),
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
            library.equal(builder.field(payload, "table_id"), library.string("")),
            [tokens_push_identifier(library, builder.use("out"), builder.field(payload, "field_id"))],
            qualified(payload),
        ),
        library.return_value(
            built(
                library,
                library.new_list(
                    "binding_type",
                    library.make_record(
                        "binding_type", entry("binding", builder.use("name")), entry("type", builder.use("field_type"))
                    ),
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def field_sql(library, context, payload, has_info):
    """The SQL name of the field `payload` (of the let `real_table`), `has_info` whether its table is known."""
    builder = library.builder
    return builder.let(
        "sql_field",
        library.if_value(
            has_info,
            library.match(
                library.call(
                    "table_info_field",
                    builder.tuple(
                        builder.call_method(library.accessor(context, "tables"), "get", builder.use("real_table")),
                        builder.field(payload, "field_id"),
                    ),
                ),
                "field_info",
                [
                    ("some", builder.field(builder.use("field_info"), "sql_name")),
                    ("none", builder.field(payload, "field_id")),
                ],
            ),
            builder.field(payload, "field_id"),
        ),
    )


def cast_case(library, context, path, scope, open_, separator, type_sql):
    """The SQL `<open_> <e> <separator> <type_sql(payload)> )`."""
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, context, path, scope, "cb", builder.field(payload, "e"), "Cast"),
        builder.let(
            "got_type",
            library.call(
                "assert_scalar",
                builder.tuple(
                    library.accessor(context, "errs"),
                    path_push(library, path, "Cast"),
                    builder.field(builder.use("cb"), "type"),
                ),
            ),
        ),
        tokens_push(library, builder.use("out"), open_),
        tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
        tokens_push(library, builder.use("out"), separator),
        tokens_push(library, builder.use("out"), type_sql(payload)),
        tokens_push(library, builder.use("out"), ")"),
        builder.let("cast_type", builder.field(payload, "type")),
        library.return_value(
            built(
                library,
                one_binding_type(
                    library,
                    library.with_flag(
                        builder.use("cast_type"),
                        "opt",
                        library.or_(
                            builder.field(builder.use("cast_type"), "opt"),
                            library.match(
                                builder.use("got_type"),
                                "got_type_value",
                                [
                                    ("some", builder.field(builder.use("got_type_value"), "opt")),
                                    ("none", library.false()),
                                ],
                            ),
                        ),
                    ),
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def like_case(library, context, path, scope, flag):
    """`flag`: the `expr_like` bool field (and its operator) replacing `like`."""
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, context, path, scope, "like_built", builder.field(payload, "expr"), "Like expr"),
        sub(library, context, path, scope, "pattern_built", builder.field(payload, "pattern"), "Like pattern"),
        check_string(library, context, path, scope, builder.field(builder.use("like_built"), "type"), "Like expr"),
        check_string(
            library, context, path, scope, builder.field(builder.use("pattern_built"), "type"), "Like pattern"
        ),
        library.cell(
            "any_optional_value",
            any_optional(
                library,
                builder.field(builder.use("like_built"), "type"),
                builder.field(builder.use("pattern_built"), "type"),
            ),
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("like_built"), "sql")),
        tokens_push(
            library,
            builder.use("out"),
            library.if_value(builder.field(payload, flag), library.string(flag), library.string("like")),
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("pattern_built"), "sql")),
        builder.match_of(
            builder.field(payload, "escape"),
            "escape",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    builder.let(
                        "escape_built",
                        build(library, context, path_push(library, path, "Like escape"), scope, builder.use("escape")),
                    ),
                    check_string(
                        library, context, path, scope, builder.field(builder.use("escape_built"), "type"), "Like escape"
                    ),
                    library.cell_set(
                        "any_optional_value",
                        library.or_(
                            library.cell_value("any_optional_value"),
                            any_optional(library, builder.field(builder.use("escape_built"), "type")),
                        ),
                    ),
                    tokens_push(library, builder.use("out"), "escape"),
                    tokens_push(library, builder.use("out"), builder.field(builder.use("escape_built"), "sql")),
                ),
            ),
        ),
        library.return_value(
            built(
                library,
                one_binding_type(library, simple(library, "bool", library.cell_value("any_optional_value"))),
                text(library, builder.use("out")),
            )
        ),
    )


def prefix_case(library, context, path, scope, segment_of):
    """`segment_of(payload)`: the operand's path segment."""
    builder = library.builder
    payload = builder.use("payload")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(
            library,
            builder.use("out"),
            library.match(
                builder.field(payload, "op"), "_", [(tag, library.string(token)) for tag, _, token in PREFIX_OPERATORS]
            ),
        ),
        sub(library, context, path, scope, "operand_built", builder.field(payload, "right"), segment_of(payload)),
        library.if_(
            library.is_tag(builder.field(payload, "op"), ["not"]),
            library.call(
                "check_bool", builder.tuple(context, path, builder.field(builder.use("operand_built"), "type"))
            ),
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("operand_built"), "sql")),
        library.return_value(
            built(library, builder.field(builder.use("operand_built"), "type"), text(library, builder.use("out")))
        ),
    )


def in_array_check(library, context, path):
    """`in` over an array: the element types `element_types` of the array operand `right_built` checked against
    `left_built`'s."""
    builder = library.builder
    return [
        builder.let("element_types", library.new_list("binding_type")),
        library.each(
            builder.field(builder.use("right_built"), "type"),
            "binding_type",
            library.push(
                builder.use("element_types"),
                library.make_record(
                    "binding_type",
                    entry("binding", builder.field(builder.use("binding_type"), "binding")),
                    entry(
                        "type",
                        library.with_flag(builder.field(builder.use("binding_type"), "type"), "arr", library.false()),
                    ),
                ),
            ),
        ),
        library.if_(
            library.and_(
                library.less(library.int_(0), library.length(builder.field(builder.use("left_built"), "type"))),
                library.less(library.int_(0), library.length(builder.use("element_types"))),
            ),
            library.drop(
                library.call(
                    "check_general_same",
                    builder.tuple(
                        context, path, builder.field(builder.use("left_built"), "type"), builder.use("element_types")
                    ),
                )
            ),
        ),
    ]


def in_set_check(library, context, path, mismatch):
    """`in` over a list/subquery: `right_built`'s types (`right_types`) checked against `left_built`'s (`left_types`)
    whole or per row; `mismatch()` the error otherwise."""
    builder, module_builder = library.builder, library.module_builder
    return [
        builder.let("left_types", builder.field(builder.use("left_built"), "type")),
        builder.let("right_types", builder.field(builder.use("right_built"), "type")),
        library.if_(
            library.and_(
                library.less(library.int_(0), library.length(builder.use("left_types"))),
                library.less(library.int_(0), library.length(builder.use("right_types"))),
            ),
            library.if_else(
                library.equal(library.length(builder.use("right_types")), library.length(builder.use("left_types"))),
                [
                    library.drop(
                        library.call(
                            "check_general_same",
                            builder.tuple(context, path, builder.use("left_types"), builder.use("right_types")),
                        )
                    )
                ],
                [
                    library.if_else(
                        library.equal(
                            module_builder.operator_mod(
                                library.length(builder.use("right_types")), library.length(builder.use("left_types"))
                            ),
                            library.int_(0),
                        ),
                        [
                            library.range_(
                                module_builder.operator_div(
                                    library.length(builder.use("right_types")),
                                    library.length(builder.use("left_types")),
                                ),
                                "set_index",
                                builder.let("subrow", library.new_list("binding_type")),
                                library.range_(
                                    library.length(builder.use("left_types")),
                                    "subrow_index",
                                    library.push(
                                        builder.use("subrow"),
                                        library.get(
                                            builder.use("right_types"),
                                            library.add(
                                                module_builder.operator_mul(
                                                    builder.use("set_index"), library.length(builder.use("left_types"))
                                                ),
                                                builder.use("subrow_index"),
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
                                                library.to_string(builder.use("set_index")),
                                            ),
                                            builder.use("left_types"),
                                            builder.use("subrow"),
                                        ),
                                    )
                                ),
                            )
                        ],
                        [mismatch()],
                    )
                ],
            ),
        ),
    ]


def chain_body(library, context, path, scope, payload, simple_type, wrap):
    """An and/or chain `payload`'s elements joined by the let `token` (`wrap(x, b)`: the SQL of the element `x` built as
    `b`), typed an optional-if-any bool."""
    builder = library.builder
    return [
        builder.let("out", new_tokens(library)),
        library.cell("any_optional_value", library.false()),
        library.cell("i", library.int_(0)),
        library.each(
            builder.field(payload, "exprs"),
            "element",
            library.if_(
                library.less(library.int_(0), library.cell_value("i")),
                tokens_push(library, builder.use("out"), builder.use("token")),
            ),
            builder.let(
                "element_path", path_push(library, path, "Chain element ", library.to_string(library.cell_value("i")))
            ),
            builder.let(
                "element_built", build(library, context, builder.use("element_path"), scope, builder.use("element"))
            ),
            library.call(
                "check_bool",
                builder.tuple(
                    context, builder.use("element_path"), builder.field(builder.use("element_built"), "type")
                ),
            ),
            tokens_push(library, builder.use("out"), wrap(builder.use("element"), builder.use("element_built"))),
            library.cell_set(
                "any_optional_value",
                library.or_(
                    library.cell_value("any_optional_value"),
                    any_optional(library, builder.field(builder.use("element_built"), "type")),
                ),
            ),
            library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
        ),
        library.return_value(
            built(
                library,
                one_binding_type(library, simple_type(library, "bool", library.cell_value("any_optional_value"))),
                text(library, builder.use("out")),
            )
        ),
    ]


def row_body(library, context, path, scope, payload):
    """The row (list) `payload`: `( <el>, ... )` typed the concatenation of its elements' types."""
    builder = library.builder
    return [
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "("),
        builder.let("types", library.new_list("binding_type")),
        library.cell("i", library.int_(0)),
        library.each(
            payload,
            "element",
            library.if_(
                library.less(library.int_(0), library.cell_value("i")), tokens_push(library, builder.use("out"), ",")
            ),
            library.if_(
                library.is_tag(builder.use("parent"), ["in_list"]),
                library.call_method(context, "set_parent", library.variant("parent", "comparison")),
            ),
            builder.let("element_built", build(library, context, path, scope, builder.use("element"))),
            tokens_push(library, builder.use("out"), builder.field(builder.use("element_built"), "sql")),
            library.each(
                builder.field(builder.use("element_built"), "type"),
                "element_type",
                library.push(builder.use("types"), builder.use("element_type")),
            ),
            library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
        ),
        tokens_push(library, builder.use("out"), ")"),
        library.return_value(built(library, builder.use("types"), text(library, builder.use("out")))),
    ]


def window_spec_body(library, context, path, scope, window_spec, order_into):
    """A window spec `window_spec`'s `partition by`, `order by` (`order_into(tokens, list_, segment)`) and frame SQL
    into `out`, the cell `first` whether nothing was written yet."""
    builder = library.builder
    return [
        library.if_(
            library.less(library.int_(0), library.length(builder.field(window_spec, "partition_by"))),
            tokens_push(library, builder.use("out"), "partition by"),
            library.cell("partition_index", library.int_(0)),
            library.each(
                builder.field(window_spec, "partition_by"),
                "partition_by",
                library.if_(
                    library.less(library.int_(0), library.cell_value("partition_index")),
                    tokens_push(library, builder.use("out"), ","),
                ),
                builder.let(
                    "partition_built",
                    build(
                        library,
                        context,
                        path_push(
                            library, path, "Partition by ", library.to_string(library.cell_value("partition_index"))
                        ),
                        scope,
                        builder.use("partition_by"),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("partition_built"), "sql")),
                library.cell_set(
                    "partition_index", library.add(library.cell_value("partition_index"), library.int_(1))
                ),
            ),
            library.cell_set("first", library.false()),
        ),
        library.if_(
            library.less(library.int_(0), library.length(builder.field(window_spec, "order_by"))),
            library.if_(library.not_(library.cell_value("first")), tokens_push(library, builder.use("out"), " ")),
            tokens_push(library, builder.use("out"), "order by"),
            order_into(builder.use("out"), builder.field(window_spec, "order_by"), "Order by "),
            library.cell_set("first", library.false()),
        ),
        builder.match_of(
            builder.field(window_spec, "frame"),
            "frame",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    library.if_(
                        library.not_(library.cell_value("first")), tokens_push(library, builder.use("out"), " ")
                    ),
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.call(
                            "window_frame_build",
                            builder.tuple(context, path_push(library, path, "Frame"), scope, builder.use("frame")),
                        ),
                    ),
                ),
            ),
        ),
    ]
