"""Shared expression-part builders of the good-ormning ports (sqlite, pg, mariadb): the expression helpers and case
builders the dialects' `expr.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..eco_mb import entry
from .common import text, tokens_push_identifier, new_tokens, tokens_push
from .schema_common import SEPARATOR

PREFIX_OPERATORS = [("bitwise_not", "BitwiseNot", "~"), ("minus", "Minus", "-"), ("not", "Not", "not")]


def binding_key(library, b):
    builder = library.builder
    return library.cat(builder.field(b, "table_id"), SEPARATOR, builder.field(b, "id"))


def err(library, ctx_errs, path, *msg):
    builder = library.builder
    return library.m(ctx_errs, "err", builder.tuple(path, library.cat(*msg)))


def context_error(library, path, *msg):
    return err(library, library.g(library.a(0), "errs"), path, *msg)


def path_push(library, path, *seg):
    builder = library.builder
    return library.call("path_push", builder.tuple(path, library.cat(*seg)))


def primitive(library, t):
    builder = library.builder
    return builder.field(t, "type", "type")


def primitive_debug(library, t):
    return library.call("prim_debug", primitive(library, t))


def option_debug(library, o):
    builder = library.builder
    return library.match(
        o,
        "od",
        [
            ("some", library.cat("Some(", library.call("str_debug", builder.use("od")), ")")),
            ("none", library.s("None")),
        ],
    )


def an(library, flag):
    return library.cond(flag, library.s(""), library.s("not "))


def one_binding_type(library, t):
    return library.new_list("bt", library.mk("bt", entry("binding", empty_binding(library)), entry("type", t)))


def empty_binding(library):
    return library.mk("binding", entry("id", library.s("")), entry("table_id", library.s("")))


def simple(library, tag, opt=None):
    return library.mk(
        "type",
        entry("arr", library.false()),
        entry("opt", opt if opt is not None else library.false()),
        entry(
            "type",
            library.mk(
                "type_simple", entry("custom", library.none("str")), entry("type", library.variant("type_prim", tag))
            ),
        ),
    )


def build(library, ctx, path, scope, x):
    builder = library.builder
    return library.call("expr_build", builder.tuple(ctx, path, scope, x))


def built(library, type_list, sql):
    return library.mk("built", entry("type", type_list), entry("sql", sql))


def empty_built(library):
    return built(library, library.new_list("bt"), library.s(""))


def any_optional(library, *lists):
    """Whether any type in the bt lists is optional."""
    builder = library.builder
    lbl = library.label("ao")
    return builder.module_builder.labeled(
        lbl,
        builder.sequence(
            *[
                library.each(
                    x,
                    "aoe",
                    library.if_(
                        builder.field(builder.use("aoe"), "type", "opt"),
                        builder.module_builder.return_to(lbl, library.true()),
                    ),
                )
                for x in lists
            ],
            builder.module_builder.return_to(lbl, library.false()),
        ),
    )


def literal(library, tag, sql):
    return library.ret(built(library, one_binding_type(library, simple(library, tag)), sql))


def field_ref_debug(library, f):
    builder = library.builder
    return library.cat(
        "FieldRef { field_id: ",
        library.call("str_debug", builder.field(f, "field_id")),
        ", table_id: ",
        library.call("str_debug", builder.field(f, "table_id")),
        " }",
    )


def sub(library, ctx, path, scope, name, x, seg):
    """`let name = build(L, x)` under the path segment `seg` (a string or cat parts tuple)."""
    builder = library.builder
    segs = seg if isinstance(seg, tuple) else (seg,)
    return builder.let(name, build(library, ctx, path_push(library, path, *segs), scope, x))


def order_list(library, ctx, path, scope, t, list_, seg):
    builder = library.builder
    return builder.sequence(
        library.cell("oi", library.int_(0)),
        library.each(
            list_,
            "ob",
            library.if_(library.lt(library.int_(0), library.cv("oi")), tokens_push(library, t, ",")),
            builder.let(
                "obb",
                build(
                    library,
                    ctx,
                    path_push(library, path, seg, library.to_s(library.cv("oi"))),
                    scope,
                    builder.field(builder.use("ob"), "expr"),
                ),
            ),
            tokens_push(library, t, builder.field(builder.use("obb"), "sql")),
            tokens_push(library, t, library.call("order_sql", builder.field(builder.use("ob"), "order"))),
            library.cset("oi", library.add(library.cv("oi"), library.int_(1))),
        ),
    )


def call_case(library, ctx, path, scope):
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), builder.field(v, "func")),
        tokens_push(library, builder.use("out"), "("),
        library.if_(builder.field(v, "distinct"), tokens_push(library, builder.use("out"), "distinct")),
        builder.let("arg_types", library.new_list(("list", "bt"))),
        library.cell("i", library.int_(0)),
        library.each(
            builder.field(v, "args"),
            "ca",
            library.if_(library.lt(library.int_(0), library.cv("i")), tokens_push(library, builder.use("out"), ",")),
            builder.let(
                "cb",
                build(
                    library,
                    ctx,
                    path_push(library, path, "Call arg ", library.to_s(library.cv("i"))),
                    scope,
                    builder.use("ca"),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            library.push(builder.use("arg_types"), builder.field(builder.use("cb"), "type")),
            library.cset("i", library.add(library.cv("i"), library.int_(1))),
        ),
        library.if_(
            library.lt(library.int_(0), library.len_(builder.field(v, "order_by"))),
            tokens_push(library, builder.use("out"), "order by"),
            order_list(library, ctx, path, scope, builder.use("out"), builder.field(v, "order_by"), "Call order by "),
        ),
        tokens_push(library, builder.use("out"), ")"),
        builder.match_of(
            builder.field(v, "filter"),
            "flt",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "filter (where"),
                    builder.let(
                        "fb", build(library, ctx, path_push(library, path, "Filter"), scope, builder.use("flt"))
                    ),
                    library.call(
                        "check_bool",
                        builder.tuple(
                            ctx, path_push(library, path, "Filter"), builder.field(builder.use("fb"), "type")
                        ),
                    ),
                    tokens_push(library, builder.use("out"), builder.field(builder.use("fb"), "sql")),
                    tokens_push(library, builder.use("out"), ")"),
                ),
            ),
        ),
        library.ret(
            built(
                library,
                builder.call(
                    builder.field(library.type_lowered("compute_type"), "compute"),
                    builder.tuple(builder.field(v, "compute_type"), ctx, path, builder.use("arg_types")),
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def window_case(library, ctx, path, scope):
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, ctx, path, scope, "wb", builder.field(v, "expr"), "Window expr"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("wb"), "sql")),
        tokens_push(library, builder.use("out"), "over ("),
        library.cell("first", library.true()),
        *window_spec_body(library, ctx, path, scope, v, partial(order_list, library, ctx, path, scope)),
        tokens_push(library, builder.use("out"), ")"),
        library.ret(built(library, builder.field(builder.use("wb"), "type"), text(library, builder.use("out")))),
    )


def select_case(library, ctx, path, scope):
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "("),
        builder.let("in_set_op", library.is_tag(builder.use("parent"), ["in_list"])),
        library.m(ctx, "push_outer", library.call("scope_clone", scope)),
        builder.let(
            "sb",
            library.call(
                "select_build",
                builder.tuple(v, ctx, path_push(library, path, "Subselect"), library.variant("res_count", "many")),
            ),
        ),
        library.m(ctx, "pop_outer"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("sb"), "sql")),
        tokens_push(library, builder.use("out"), ")"),
        builder.let("t", library.new_list("bt")),
        library.each(
            builder.field(builder.use("sb"), "type"),
            "x",
            library.push(
                builder.use("t"),
                library.cond(
                    builder.use("in_set_op"),
                    builder.use("x"),
                    library.mk(
                        "bt",
                        entry("binding", builder.field(builder.use("x"), "binding")),
                        entry(
                            "type", library.with_flag(builder.field(builder.use("x"), "type"), "opt", library.true())
                        ),
                    ),
                ),
            ),
        ),
        library.ret(built(library, builder.use("t"), text(library, builder.use("out")))),
    )


def exists_case(library, ctx, path, scope):
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "exists ("),
        library.m(ctx, "push_outer", library.call("scope_clone", scope)),
        builder.let(
            "sb",
            library.call(
                "select_build",
                builder.tuple(v, ctx, path_push(library, path, "Exists"), library.variant("res_count", "many")),
            ),
        ),
        library.m(ctx, "pop_outer"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("sb"), "sql")),
        tokens_push(library, builder.use("out"), ")"),
        library.ret(
            built(library, one_binding_type(library, simple(library, "bool")), text(library, builder.use("out")))
        ),
    )


def collate_case(library, ctx, path, scope):
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, ctx, path, scope, "cb", builder.field(v, "e"), "Collate"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
        tokens_push(library, builder.use("out"), "collate"),
        tokens_push(
            library,
            builder.use("out"),
            library.cat(
                '"',
                library.call(
                    "str_replace", builder.tuple(builder.field(v, "collation"), library.s('"'), library.s('""'))
                ),
                '"',
            ),
        ),
        library.ret(built(library, builder.field(builder.use("cb"), "type"), text(library, builder.use("out")))),
    )


def check_string(library, ctx, path, scope, bt_list, seg):
    builder = library.builder
    return builder.match_of(
        library.call("assert_scalar", builder.tuple(library.g(ctx, "errs"), path_push(library, path, seg), bt_list)),
        "gt",
        None,
        (
            "some",
            library.drop(
                library.call(
                    "check_general_same_type",
                    builder.tuple(ctx, path_push(library, path, seg), builder.use("gt"), simple(library, "string")),
                )
            ),
        ),
        ("none", builder.sequence()),
    )


def between_case(library, ctx, path, scope, simple_):
    """`simple_`: the dialect's `simple` (a non-custom type)."""
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, ctx, path, scope, "bx", builder.field(v, "e"), "Between expr"),
        sub(library, ctx, path, scope, "bl", builder.field(v, "low"), "Between low"),
        sub(library, ctx, path, scope, "bh", builder.field(v, "high"), "Between high"),
        library.drop(
            library.call(
                "check_general_same",
                builder.tuple(
                    ctx, path, builder.field(builder.use("bx"), "type"), builder.field(builder.use("bl"), "type")
                ),
            )
        ),
        library.drop(
            library.call(
                "check_general_same",
                builder.tuple(
                    ctx, path, builder.field(builder.use("bx"), "type"), builder.field(builder.use("bh"), "type")
                ),
            )
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("bx"), "sql")),
        library.if_(builder.field(v, "negated"), tokens_push(library, builder.use("out"), "not")),
        tokens_push(library, builder.use("out"), "between"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("bl"), "sql")),
        tokens_push(library, builder.use("out"), "and"),
        tokens_push(library, builder.use("out"), builder.field(builder.use("bh"), "sql")),
        library.ret(
            built(
                library,
                one_binding_type(
                    library,
                    simple_(
                        library,
                        "bool",
                        any_optional(
                            library,
                            builder.field(builder.use("bx"), "type"),
                            builder.field(builder.use("bl"), "type"),
                            builder.field(builder.use("bh"), "type"),
                        ),
                    ),
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def case_case(library, ctx, path, scope):
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "case"),
        builder.let(
            "op_type",
            library.match(
                builder.field(v, "operand"),
                "opnd",
                [
                    (
                        "some",
                        library.block_value(
                            builder.let(
                                "ob",
                                build(
                                    library, ctx, path_push(library, path, "Case operand"), scope, builder.use("opnd")
                                ),
                            ),
                            tokens_push(library, builder.use("out"), builder.field(builder.use("ob"), "sql")),
                            library.some(("list", "bt"), builder.field(builder.use("ob"), "type")),
                        ),
                    ),
                    ("none", library.none(("list", "bt"))),
                ],
            ),
        ),
        library.cell("res_type", library.none(("list", "bt"))),
        library.cell("i", library.int_(0)),
        library.each(
            builder.field(v, "conditions"),
            "br",
            tokens_push(library, builder.use("out"), "when"),
            builder.let("cpath", path_push(library, path, "Case condition ", library.to_s(library.cv("i")))),
            builder.let(
                "cb", build(library, ctx, builder.use("cpath"), scope, builder.field(builder.use("br"), "cond"))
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
                    library.call(
                        "check_bool", builder.tuple(ctx, builder.use("cpath"), builder.field(builder.use("cb"), "type"))
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            tokens_push(library, builder.use("out"), "then"),
            builder.let("rpath", path_push(library, path, "Case result ", library.to_s(library.cv("i")))),
            builder.let(
                "rb", build(library, ctx, builder.use("rpath"), scope, builder.field(builder.use("br"), "res"))
            ),
            library.cset(
                "res_type",
                library.some(
                    ("list", "bt"),
                    library.match(
                        library.cv("res_type"),
                        "prt",
                        [
                            (
                                "some",
                                library.call(
                                    "check_general_same",
                                    builder.tuple(
                                        ctx,
                                        builder.use("rpath"),
                                        builder.use("prt"),
                                        builder.field(builder.use("rb"), "type"),
                                    ),
                                ),
                            ),
                            ("none", builder.field(builder.use("rb"), "type")),
                        ],
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), builder.field(builder.use("rb"), "sql")),
            library.cset("i", library.add(library.cv("i"), library.int_(1))),
        ),
        builder.match_of(
            builder.field(v, "else_"),
            "els",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "else"),
                    builder.let(
                        "eb", build(library, ctx, path_push(library, path, "Case else"), scope, builder.use("els"))
                    ),
                    library.cset(
                        "res_type",
                        library.some(
                            ("list", "bt"),
                            library.match(
                                library.cv("res_type"),
                                "prt",
                                [
                                    (
                                        "some",
                                        library.call(
                                            "check_general_same",
                                            builder.tuple(
                                                ctx,
                                                path_push(library, path, "Case else"),
                                                builder.use("prt"),
                                                builder.field(builder.use("eb"), "type"),
                                            ),
                                        ),
                                    ),
                                    ("none", builder.field(builder.use("eb"), "type")),
                                ],
                            ),
                        ),
                    ),
                    tokens_push(library, builder.use("out"), builder.field(builder.use("eb"), "sql")),
                ),
            ),
        ),
        tokens_push(library, builder.use("out"), "end"),
        builder.match_of(
            library.cv("res_type"),
            "rt",
            None,
            ("some", library.ret(built(library, builder.use("rt"), text(library, builder.use("out"))))),
            (
                "none",
                builder.sequence(
                    context_error(library, path, "Case must have at least one branch"),
                    library.ret(built(library, library.new_list("bt"), text(library, builder.use("out")))),
                ),
            ),
        ),
    )


def parenthesis_case(library, ctx, path, scope):
    builder = library.builder
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, ctx, path, scope, "pb", builder.use("v"), "Paren"),
        tokens_push(library, builder.use("out"), "("),
        tokens_push(library, builder.use("out"), builder.field(builder.use("pb"), "sql")),
        tokens_push(library, builder.use("out"), ")"),
        library.ret(built(library, builder.field(builder.use("pb"), "type"), text(library, builder.use("out")))),
    )


def quote_string(library, x):
    builder = library.builder
    return library.cat("'", library.call("str_replace", builder.tuple(x, library.s("'"), library.s("''"))), "'")


def frame_bound_build(library):
    builder = library.builder
    return [
        library.ret(
            library.match(
                library.a(3),
                "fb",
                [
                    ("unbounded_preceding", library.s("unbounded preceding")),
                    (
                        "preceding",
                        library.cat(
                            builder.field(
                                build(library, library.a(0), library.a(1), library.a(2), builder.use("fb")), "sql"
                            ),
                            " preceding",
                        ),
                    ),
                    ("current_row", library.s("current row")),
                    (
                        "following",
                        library.cat(
                            builder.field(
                                build(library, library.a(0), library.a(1), library.a(2), builder.use("fb")), "sql"
                            ),
                            " following",
                        ),
                    ),
                    ("unbounded_following", library.s("unbounded following")),
                ],
            )
        )
    ]


def window_frame_build(library, ctx, path, scope):
    builder = library.builder
    fr = library.a(3)
    return [
        builder.let("out", new_tokens(library)),
        tokens_push(
            library,
            builder.use("out"),
            library.match(
                builder.field(fr, "type"),
                "_",
                [("rows", library.s("rows")), ("range", library.s("range")), ("groups", library.s("groups"))],
            ),
        ),
        builder.let(
            "start",
            library.call(
                "frame_bound_build",
                builder.tuple(ctx, path_push(library, path, "Start"), scope, builder.field(fr, "start")),
            ),
        ),
        builder.match_of(
            builder.field(fr, "end"),
            "fe",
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
                            builder.tuple(ctx, path_push(library, path, "End"), scope, builder.use("fe")),
                        ),
                    ),
                ),
            ),
            ("none", tokens_push(library, builder.use("out"), builder.use("start"))),
        ),
        builder.match_of(
            builder.field(fr, "exclude"),
            "fx",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "exclude"),
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.match(
                            builder.use("fx"),
                            "_",
                            [
                                ("current_row", library.s("current row")),
                                ("group", library.s("group")),
                                ("ties", library.s("ties")),
                                ("no_others", library.s("no others")),
                            ],
                        ),
                    ),
                ),
            ),
        ),
        library.ret(text(library, builder.use("out"))),
    ]


def make_expr(library, tag, payload=None):
    return library.new("expr", entry("view", library.variant("expr_view", tag, payload)))


def call_of(library, name, args, compute, distinct=None):
    return make_expr(
        library,
        "call",
        library.mk(
            "e_call",
            entry("func", name),
            entry("args", args),
            entry("compute_type", library.as_type(compute, "compute_type")),
            entry("filter", library.none("expr")),
            entry("distinct", distinct if distinct is not None else library.false()),
            entry("order_by", library.new_list("order_by")),
        ),
    )


def first_type(library, cargs):
    """`args.first().and_then(|a| a.0.first())`'s type, or return the empty type."""
    builder = library.builder
    return [
        library.if_(library.eq(library.len_(cargs), library.int_(0)), library.ret(library.new_list("bt"))),
        library.if_(
            library.eq(library.len_(library.get(cargs, library.int_(0))), library.int_(0)),
            library.ret(library.new_list("bt")),
        ),
        builder.let("t", builder.field(library.get(library.get(cargs, library.int_(0)), library.int_(0)), "type")),
    ]


def compute_type(library, name, fields, body):
    library.obj("ct_" + name, fields, getters=False)
    library.implement_interface("ct_" + name, "compute_type", [("compute", body)])


def scalar_argument(library, cargs, then):
    """The first argument's scalar type as `t`, or return the empty type."""
    builder = library.builder
    return [
        library.if_(library.eq(library.len_(cargs), library.int_(0)), library.ret(library.new_list("bt"))),
        builder.match_of(
            library.call(
                "assert_scalar",
                builder.tuple(library.g(library.a(0), "errs"), library.a(1), library.get(cargs, library.int_(0))),
            ),
            "t",
            None,
            ("none", library.ret(library.new_list("bt"))),
            ("some", builder.sequence(*then())),
        ),
    ]


def compute_type_new(library, name, *pairs):
    builder = library.builder
    return library.new("ct_" + name, *(pairs or [entry("x", builder.tuple())]))


def parameter_case(library, ctx, path, scope, marker):
    """`marker()`: the SQL of the parameter (over the lets `t`, its type, and `n`, its 1-based number)."""
    builder, module_builder = library.builder, library.module_builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("ppath", path_push(library, path, "Param (", builder.field(v, "name"), ")")),
        builder.let("t", builder.field(v, "type")),
        builder.let("ai", library.g(ctx, "arg_index")),
        library.cell("i", library.int_(0)),
        library.ifel(
            builder.call_method(builder.use("ai"), "has", builder.field(v, "name")),
            [
                library.cset(
                    "i",
                    module_builder.as_(
                        builder.call_method(builder.use("ai"), "get", builder.field(v, "name")),
                        module_builder.types_int(),
                    ),
                ),
                builder.let("prev_t", builder.field(library.get(library.g(ctx, "args"), library.cv("i")), "type")),
                library.if_(
                    library.not_(library.call("type_eq", builder.tuple(builder.use("t"), builder.use("prev_t")))),
                    context_error(
                        library,
                        builder.use("ppath"),
                        "Parameter ",
                        builder.field(v, "name"),
                        " specified with multiple types: ",
                        library.call("type_debug", builder.use("t")),
                        ", ",
                        library.call("type_debug", builder.use("prev_t")),
                    ),
                ),
            ],
            [
                library.cset("i", library.len_(library.g(ctx, "args"))),
                builder.call_method(
                    builder.use("ai"),
                    "put",
                    builder.tuple(
                        builder.field(v, "name"), module_builder.as_(library.cv("i"), library.type_lowered("int_box"))
                    ),
                ),
                library.push(library.g(ctx, "args"), v),
            ],
        ),
        builder.let("n", library.to_s(library.add(library.cv("i"), library.int_(1)))),
        library.ret(
            built(
                library,
                library.new_list(
                    "bt",
                    library.mk(
                        "bt",
                        entry(
                            "binding",
                            library.mk(
                                "binding", entry("id", builder.field(v, "name")), entry("table_id", library.s(""))
                            ),
                        ),
                        entry("type", builder.use("t")),
                    ),
                ),
                marker(),
            )
        ),
    )


def outer_scopes_reversed(library, ctx, name, *stmts):
    """A loop over the context's outer scopes, innermost first, each bound as `name`, running `stmts`."""
    builder = library.builder
    return library.range_(
        library.g(ctx, "outer_len"),
        name + "j",
        builder.let(
            name,
            library.get(
                library.g(ctx, "outer"),
                library.sub(library.sub(library.g(ctx, "outer_len"), library.int_(1)), builder.use(name + "j")),
            ),
        ),
        *stmts,
    )


def field_case(library, ctx, path, scope, qualified):
    """`qualified(v)`: the statements writing the table-qualified field `v` to `out`."""
    builder = library.builder
    v = builder.use("v")
    b = library.mk(
        "binding", entry("id", builder.field(v, "field_id")), entry("table_id", builder.field(v, "table_id"))
    )

    return builder.sequence(
        builder.let("name", b),
        library.cell("found", library.call("scope_get", builder.tuple(scope, builder.use("name")))),
        library.if_(
            library.not_(library.is_some(library.cv("found"))),
            builder.module_builder.labeled(
                "os",
                outer_scopes_reversed(
                    library,
                    ctx,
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
                                library.not_(library.eq(builder.field(v, "table_id"), library.s(""))),
                                builder.let("avail", library.new_list("str")),
                                library.each(
                                    library.g(scope, "entries"),
                                    "se",
                                    library.push(
                                        builder.use("avail"),
                                        library.cond(
                                            library.eq(
                                                builder.field(builder.use("se"), "binding", "table_id"), library.s("")
                                            ),
                                            builder.field(builder.use("se"), "binding", "id"),
                                            library.cat(
                                                builder.field(builder.use("se"), "binding", "table_id"),
                                                ".",
                                                builder.field(builder.use("se"), "binding", "id"),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let("sorted", library.call("strs_sorted", builder.use("avail"))),
                                builder.let("quoted", library.new_list("str")),
                                library.each(
                                    builder.use("sorted"),
                                    "sx",
                                    library.push(builder.use("quoted"), library.call("str_debug", builder.use("sx"))),
                                ),
                                context_error(
                                    library,
                                    path,
                                    "Expression references ",
                                    field_ref_debug(library, v),
                                    " but this field isn't available here (available fields: [",
                                    library.join(builder.use("quoted"), ", "),
                                    "])",
                                ),
                                library.ret(empty_built(library)),
                            ),
                            builder.let("found_list", library.new_list("type")),
                            library.each(
                                library.g(scope, "entries"),
                                "se",
                                library.if_(
                                    library.eq(
                                        builder.field(builder.use("se"), "binding", "id"), builder.field(v, "field_id")
                                    ),
                                    library.push(builder.use("found_list"), builder.field(builder.use("se"), "type")),
                                ),
                            ),
                            library.if_(
                                library.eq(library.len_(builder.use("found_list")), library.int_(0)),
                                builder.module_builder.labeled(
                                    "os2",
                                    outer_scopes_reversed(
                                        library,
                                        ctx,
                                        "osc2",
                                        library.each(
                                            library.g(builder.use("osc2"), "entries"),
                                            "se",
                                            library.if_(
                                                library.eq(
                                                    builder.field(builder.use("se"), "binding", "id"),
                                                    builder.field(v, "field_id"),
                                                ),
                                                library.push(
                                                    builder.use("found_list"), builder.field(builder.use("se"), "type")
                                                ),
                                            ),
                                        ),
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
                                    path,
                                    "Field ",
                                    library.call("str_debug", builder.field(v, "field_id")),
                                    " is ambiguous (found in multiple tables)",
                                ),
                                library.ret(empty_built(library)),
                            ),
                            library.if_(
                                library.eq(library.len_(builder.use("found_list")), library.int_(0)),
                                context_error(
                                    library,
                                    path,
                                    "Field ",
                                    library.call("str_debug", builder.field(v, "field_id")),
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
            library.eq(builder.field(v, "table_id"), library.s("")),
            [tokens_push_identifier(library, builder.use("out"), builder.field(v, "field_id"))],
            qualified(v),
        ),
        library.ret(
            built(
                library,
                library.new_list(
                    "bt", library.mk("bt", entry("binding", builder.use("name")), entry("type", builder.use("t")))
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def field_sql(library, ctx, v, has_info):
    """The SQL name of the field `v` (of the let `real_table`), `has_info` whether its table is known."""
    builder = library.builder
    return builder.let(
        "sql_field",
        library.cond(
            has_info,
            library.match(
                library.call(
                    "table_info_field",
                    builder.tuple(
                        builder.call_method(library.g(ctx, "tables"), "get", builder.use("real_table")),
                        builder.field(v, "field_id"),
                    ),
                ),
                "fi",
                [("some", builder.field(builder.use("fi"), "sql_name")), ("none", builder.field(v, "field_id"))],
            ),
            builder.field(v, "field_id"),
        ),
    )


def cast_case(library, ctx, path, scope, open_, sep, type_sql):
    """The SQL `<open_> <e> <sep> <type_sql(v)> )`."""
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, ctx, path, scope, "cb", builder.field(v, "e"), "Cast"),
        builder.let(
            "got",
            library.call(
                "assert_scalar",
                builder.tuple(
                    library.g(ctx, "errs"), path_push(library, path, "Cast"), builder.field(builder.use("cb"), "type")
                ),
            ),
        ),
        tokens_push(library, builder.use("out"), open_),
        tokens_push(library, builder.use("out"), builder.field(builder.use("cb"), "sql")),
        tokens_push(library, builder.use("out"), sep),
        tokens_push(library, builder.use("out"), type_sql(v)),
        tokens_push(library, builder.use("out"), ")"),
        builder.let("ct", builder.field(v, "type")),
        library.ret(
            built(
                library,
                one_binding_type(
                    library,
                    library.with_flag(
                        builder.use("ct"),
                        "opt",
                        library.or_(
                            builder.field(builder.use("ct"), "opt"),
                            library.match(
                                builder.use("got"),
                                "g",
                                [("some", builder.field(builder.use("g"), "opt")), ("none", library.false())],
                            ),
                        ),
                    ),
                ),
                text(library, builder.use("out")),
            )
        ),
    )


def like_case(library, ctx, path, scope, flag):
    """`flag`: the `e_like` bool field (and its operator) replacing `like`."""
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        sub(library, ctx, path, scope, "lx", builder.field(v, "expr"), "Like expr"),
        sub(library, ctx, path, scope, "lp", builder.field(v, "pattern"), "Like pattern"),
        check_string(library, ctx, path, scope, builder.field(builder.use("lx"), "type"), "Like expr"),
        check_string(library, ctx, path, scope, builder.field(builder.use("lp"), "type"), "Like pattern"),
        library.cell(
            "aopt",
            any_optional(library, builder.field(builder.use("lx"), "type"), builder.field(builder.use("lp"), "type")),
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("lx"), "sql")),
        tokens_push(
            library, builder.use("out"), library.cond(builder.field(v, flag), library.s(flag), library.s("like"))
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("lp"), "sql")),
        builder.match_of(
            builder.field(v, "escape"),
            "esc",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    builder.let(
                        "le", build(library, ctx, path_push(library, path, "Like escape"), scope, builder.use("esc"))
                    ),
                    check_string(library, ctx, path, scope, builder.field(builder.use("le"), "type"), "Like escape"),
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
        library.ret(
            built(
                library,
                one_binding_type(library, simple(library, "bool", library.cv("aopt"))),
                text(library, builder.use("out")),
            )
        ),
    )


def prefix_case(library, ctx, path, scope, seg):
    """`seg(v)`: the operand's path segment."""
    builder = library.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", new_tokens(library)),
        tokens_push(
            library,
            builder.use("out"),
            library.match(builder.field(v, "op"), "_", [(t, library.s(tk)) for t, _, tk in PREFIX_OPERATORS]),
        ),
        sub(library, ctx, path, scope, "rb", builder.field(v, "right"), seg(v)),
        library.if_(
            library.is_tag(builder.field(v, "op"), ["not"]),
            library.call("check_bool", builder.tuple(ctx, path, builder.field(builder.use("rb"), "type"))),
        ),
        tokens_push(library, builder.use("out"), builder.field(builder.use("rb"), "sql")),
        library.ret(built(library, builder.field(builder.use("rb"), "type"), text(library, builder.use("out")))),
    )


def in_array_check(library, ctx, path):
    """`in` over an array: the element types `rt` of the array operand `rb` checked against `lb`'s."""
    builder = library.builder
    return [
        builder.let("rt", library.new_list("bt")),
        library.each(
            builder.field(builder.use("rb"), "type"),
            "x",
            library.push(
                builder.use("rt"),
                library.mk(
                    "bt",
                    entry("binding", builder.field(builder.use("x"), "binding")),
                    entry("type", library.with_flag(builder.field(builder.use("x"), "type"), "arr", library.false())),
                ),
            ),
        ),
        library.if_(
            library.and_(
                library.lt(library.int_(0), library.len_(builder.field(builder.use("lb"), "type"))),
                library.lt(library.int_(0), library.len_(builder.use("rt"))),
            ),
            library.drop(
                library.call(
                    "check_general_same",
                    builder.tuple(ctx, path, builder.field(builder.use("lb"), "type"), builder.use("rt")),
                )
            ),
        ),
    ]


def in_set_check(library, ctx, path, mismatch):
    """`in` over a list/subquery: `rb`'s types (`rt_`) checked against `lb`'s (`lt_`) whole or per row; `mismatch()` the
    error otherwise."""
    builder, module_builder = library.builder, library.module_builder
    return [
        builder.let("lt_", builder.field(builder.use("lb"), "type")),
        builder.let("rt_", builder.field(builder.use("rb"), "type")),
        library.if_(
            library.and_(
                library.lt(library.int_(0), library.len_(builder.use("lt_"))),
                library.lt(library.int_(0), library.len_(builder.use("rt_"))),
            ),
            library.ifel(
                library.eq(library.len_(builder.use("rt_")), library.len_(builder.use("lt_"))),
                [
                    library.drop(
                        library.call(
                            "check_general_same", builder.tuple(ctx, path, builder.use("lt_"), builder.use("rt_"))
                        )
                    )
                ],
                [
                    library.ifel(
                        library.eq(
                            module_builder.operator_mod(
                                library.len_(builder.use("rt_")), library.len_(builder.use("lt_"))
                            ),
                            library.int_(0),
                        ),
                        [
                            library.range_(
                                module_builder.operator_div(
                                    library.len_(builder.use("rt_")), library.len_(builder.use("lt_"))
                                ),
                                "si",
                                builder.let("subr", library.new_list("bt")),
                                library.range_(
                                    library.len_(builder.use("lt_")),
                                    "sj",
                                    library.push(
                                        builder.use("subr"),
                                        library.get(
                                            builder.use("rt_"),
                                            library.add(
                                                module_builder.operator_mul(
                                                    builder.use("si"), library.len_(builder.use("lt_"))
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
                                            ctx,
                                            path_push(
                                                library, path, "Right set element ", library.to_s(builder.use("si"))
                                            ),
                                            builder.use("lt_"),
                                            builder.use("subr"),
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


def chain_body(library, ctx, path, scope, v, simple_, wrap):
    """An and/or chain `v`'s elements joined by the let `token` (`wrap(x, b)`: the SQL of the element `x` built as
    `b`), typed an optional-if-any bool."""
    builder = library.builder
    return [
        builder.let("out", new_tokens(library)),
        library.cell("aopt", library.false()),
        library.cell("i", library.int_(0)),
        library.each(
            builder.field(v, "exprs"),
            "cx",
            library.if_(
                library.lt(library.int_(0), library.cv("i")),
                tokens_push(library, builder.use("out"), builder.use("token")),
            ),
            builder.let("cpath", path_push(library, path, "Chain element ", library.to_s(library.cv("i")))),
            builder.let("cb", build(library, ctx, builder.use("cpath"), scope, builder.use("cx"))),
            library.call(
                "check_bool", builder.tuple(ctx, builder.use("cpath"), builder.field(builder.use("cb"), "type"))
            ),
            tokens_push(library, builder.use("out"), wrap(builder.use("cx"), builder.use("cb"))),
            library.cset(
                "aopt", library.or_(library.cv("aopt"), any_optional(library, builder.field(builder.use("cb"), "type")))
            ),
            library.cset("i", library.add(library.cv("i"), library.int_(1))),
        ),
        library.ret(
            built(
                library,
                one_binding_type(library, simple_(library, "bool", library.cv("aopt"))),
                text(library, builder.use("out")),
            )
        ),
    ]


def row_body(library, ctx, path, scope, v):
    """The row (list) `v`: `( <el>, ... )` typed the concatenation of its elements' types."""
    builder = library.builder
    return [
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "("),
        builder.let("types", library.new_list("bt")),
        library.cell("i", library.int_(0)),
        library.each(
            v,
            "el",
            library.if_(library.lt(library.int_(0), library.cv("i")), tokens_push(library, builder.use("out"), ",")),
            library.if_(
                library.is_tag(builder.use("parent"), ["in_list"]),
                library.m(ctx, "set_parent", library.variant("parent", "comparison")),
            ),
            builder.let("b", build(library, ctx, path, scope, builder.use("el"))),
            tokens_push(library, builder.use("out"), builder.field(builder.use("b"), "sql")),
            library.each(
                builder.field(builder.use("b"), "type"), "x", library.push(builder.use("types"), builder.use("x"))
            ),
            library.cset("i", library.add(library.cv("i"), library.int_(1))),
        ),
        tokens_push(library, builder.use("out"), ")"),
        library.ret(built(library, builder.use("types"), text(library, builder.use("out")))),
    ]


def window_spec_body(library, ctx, path, scope, sp, order_into):
    """A window spec `sp`'s `partition by`, `order by` (`order_into(t, list_, seg)`) and frame SQL into `out`, the cell
    `first` whether nothing was written yet."""
    builder = library.builder
    return [
        library.if_(
            library.lt(library.int_(0), library.len_(builder.field(sp, "partition_by"))),
            tokens_push(library, builder.use("out"), "partition by"),
            library.cell("pi", library.int_(0)),
            library.each(
                builder.field(sp, "partition_by"),
                "pb",
                library.if_(
                    library.lt(library.int_(0), library.cv("pi")), tokens_push(library, builder.use("out"), ",")
                ),
                builder.let(
                    "pbb",
                    build(
                        library,
                        ctx,
                        path_push(library, path, "Partition by ", library.to_s(library.cv("pi"))),
                        scope,
                        builder.use("pb"),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("pbb"), "sql")),
                library.cset("pi", library.add(library.cv("pi"), library.int_(1))),
            ),
            library.cset("first", library.false()),
        ),
        library.if_(
            library.lt(library.int_(0), library.len_(builder.field(sp, "order_by"))),
            library.if_(library.not_(library.cv("first")), tokens_push(library, builder.use("out"), " ")),
            tokens_push(library, builder.use("out"), "order by"),
            order_into(builder.use("out"), builder.field(sp, "order_by"), "Order by "),
            library.cset("first", library.false()),
        ),
        builder.match_of(
            builder.field(sp, "frame"),
            "fr",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    library.if_(library.not_(library.cv("first")), tokens_push(library, builder.use("out"), " ")),
                    tokens_push(
                        library,
                        builder.use("out"),
                        library.call(
                            "window_frame_build",
                            builder.tuple(ctx, path_push(library, path, "Frame"), scope, builder.use("fr")),
                        ),
                    ),
                ),
            ),
        ),
    ]
