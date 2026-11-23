"""Shared expression-part builders of the good-ormning ports (sqlite, pg, mariadb): the expression helpers and case
builders the dialects' `expr.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..eco_mb import entry
from .common import text, tid, tok, ts
from .schema_common import SEP

PREFIX_OPS = [("bitwise_not", "BitwiseNot", "~"), ("minus", "Minus", "-"), ("not", "Not", "not")]


def bkey(L, b):
    builder = L.builder
    return L.cat(builder.field(b, "table_id"), SEP, builder.field(b, "id"))


def err(L, ctx_errs, path, *msg):
    builder = L.builder
    return L.m(ctx_errs, "err", builder.tuple(path, L.cat(*msg)))


def cerr(L, path, *msg):
    return err(L, L.g(L.a(0), "errs"), path, *msg)


def pp(L, path, *seg):
    builder = L.builder
    return L.call("path_push", builder.tuple(path, L.cat(*seg)))


def prim(L, t):
    builder = L.builder
    return builder.field(t, "type", "type")


def pdebug(L, t):
    return L.call("prim_debug", prim(L, t))


def opt_debug(L, o):
    builder = L.builder
    return L.match(
        o, "od", [("some", L.cat("Some(", L.call("str_debug", builder.use("od")), ")")), ("none", L.s("None"))]
    )


def an(L, flag):
    return L.cond(flag, L.s(""), L.s("not "))


def one_bt(L, t):
    return L.new_list("bt", L.mk("bt", entry("binding", empty_binding(L)), entry("type", t)))


def empty_binding(L):
    return L.mk("binding", entry("id", L.s("")), entry("table_id", L.s("")))


def simple(L, tag, opt=None):
    return L.mk(
        "type",
        entry("arr", L.false()),
        entry("opt", opt if opt is not None else L.false()),
        entry("type", L.mk("type_simple", entry("custom", L.none("str")), entry("type", L.var("type_prim", tag)))),
    )


def build(L, ctx, path, scope, x):
    builder = L.builder
    return L.call("expr_build", builder.tuple(ctx, path, scope, x))


def built(L, type_list, sql):
    return L.mk("built", entry("type", type_list), entry("sql", sql))


def empty_built(L):
    return built(L, L.new_list("bt"), L.s(""))


def any_opt(L, *lists):
    """Whether any type in the bt lists is optional."""
    builder = L.builder
    lbl = L.label("ao")
    return builder.module_builder.labeled(
        lbl,
        builder.sequence(
            *[
                L.each(
                    x,
                    "aoe",
                    L.if_(
                        builder.field(builder.use("aoe"), "type", "opt"),
                        builder.module_builder.return_to(lbl, L.true()),
                    ),
                )
                for x in lists
            ],
            builder.module_builder.return_to(lbl, L.false()),
        ),
    )


def lit(L, tag, sql):
    return L.ret(built(L, one_bt(L, simple(L, tag)), sql))


def field_ref_debug(L, f):
    builder = L.builder
    return L.cat(
        "FieldRef { field_id: ",
        L.call("str_debug", builder.field(f, "field_id")),
        ", table_id: ",
        L.call("str_debug", builder.field(f, "table_id")),
        " }",
    )


def sub(L, ctx, path, scope, name, x, seg):
    """`let name = build(L, x)` under the path segment `seg` (a string or cat parts tuple)."""
    builder = L.builder
    segs = seg if isinstance(seg, tuple) else (seg,)
    return builder.let(name, build(L, ctx, pp(L, path, *segs), scope, x))


def order_list(L, ctx, path, scope, t, list_, seg):
    builder = L.builder
    return builder.sequence(
        L.cell("oi", L.int_(0)),
        L.each(
            list_,
            "ob",
            L.if_(L.lt(L.int_(0), L.cv("oi")), ts(L, t, ",")),
            builder.let(
                "obb",
                build(L, ctx, pp(L, path, seg, L.to_s(L.cv("oi"))), scope, builder.field(builder.use("ob"), "expr")),
            ),
            ts(L, t, builder.field(builder.use("obb"), "sql")),
            ts(L, t, L.call("order_sql", builder.field(builder.use("ob"), "order"))),
            L.cset("oi", L.add(L.cv("oi"), L.int_(1))),
        ),
    )


def call_case(L, ctx, path, scope):
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        ts(L, builder.use("out"), builder.field(v, "func")),
        ts(L, builder.use("out"), "("),
        L.if_(builder.field(v, "distinct"), ts(L, builder.use("out"), "distinct")),
        builder.let("arg_types", L.new_list(("list", "bt"))),
        L.cell("i", L.int_(0)),
        L.each(
            builder.field(v, "args"),
            "ca",
            L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, builder.use("out"), ",")),
            builder.let("cb", build(L, ctx, pp(L, path, "Call arg ", L.to_s(L.cv("i"))), scope, builder.use("ca"))),
            ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            L.push(builder.use("arg_types"), builder.field(builder.use("cb"), "type")),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        L.if_(
            L.lt(L.int_(0), L.len_(builder.field(v, "order_by"))),
            ts(L, builder.use("out"), "order by"),
            order_list(L, ctx, path, scope, builder.use("out"), builder.field(v, "order_by"), "Call order by "),
        ),
        ts(L, builder.use("out"), ")"),
        builder.match_of(
            builder.field(v, "filter"),
            "flt",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    ts(L, builder.use("out"), "filter (where"),
                    builder.let("fb", build(L, ctx, pp(L, path, "Filter"), scope, builder.use("flt"))),
                    L.call(
                        "check_bool",
                        builder.tuple(ctx, pp(L, path, "Filter"), builder.field(builder.use("fb"), "type")),
                    ),
                    ts(L, builder.use("out"), builder.field(builder.use("fb"), "sql")),
                    ts(L, builder.use("out"), ")"),
                ),
            ),
        ),
        L.ret(
            built(
                L,
                builder.call(
                    builder.field(L.TL("compute_type"), "compute"),
                    builder.tuple(builder.field(v, "compute_type"), ctx, path, builder.use("arg_types")),
                ),
                text(L, builder.use("out")),
            )
        ),
    )


def window_case(L, ctx, path, scope):
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        sub(L, ctx, path, scope, "wb", builder.field(v, "expr"), "Window expr"),
        ts(L, builder.use("out"), builder.field(builder.use("wb"), "sql")),
        ts(L, builder.use("out"), "over ("),
        L.cell("first", L.true()),
        *window_spec_body(L, ctx, path, scope, v, partial(order_list, L, ctx, path, scope)),
        ts(L, builder.use("out"), ")"),
        L.ret(built(L, builder.field(builder.use("wb"), "type"), text(L, builder.use("out")))),
    )


def select_case(L, ctx, path, scope):
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        ts(L, builder.use("out"), "("),
        builder.let("in_set_op", L.is_tag(builder.use("parent"), ["in_list"])),
        L.m(ctx, "push_outer", L.call("scope_clone", scope)),
        builder.let(
            "sb", L.call("select_build", builder.tuple(v, ctx, pp(L, path, "Subselect"), L.var("res_count", "many")))
        ),
        L.m(ctx, "pop_outer"),
        ts(L, builder.use("out"), builder.field(builder.use("sb"), "sql")),
        ts(L, builder.use("out"), ")"),
        builder.let("t", L.new_list("bt")),
        L.each(
            builder.field(builder.use("sb"), "type"),
            "x",
            L.push(
                builder.use("t"),
                L.cond(
                    builder.use("in_set_op"),
                    builder.use("x"),
                    L.mk(
                        "bt",
                        entry("binding", builder.field(builder.use("x"), "binding")),
                        entry("type", L.with_flag(builder.field(builder.use("x"), "type"), "opt", L.true())),
                    ),
                ),
            ),
        ),
        L.ret(built(L, builder.use("t"), text(L, builder.use("out")))),
    )


def exists_case(L, ctx, path, scope):
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        ts(L, builder.use("out"), "exists ("),
        L.m(ctx, "push_outer", L.call("scope_clone", scope)),
        builder.let(
            "sb", L.call("select_build", builder.tuple(v, ctx, pp(L, path, "Exists"), L.var("res_count", "many")))
        ),
        L.m(ctx, "pop_outer"),
        ts(L, builder.use("out"), builder.field(builder.use("sb"), "sql")),
        ts(L, builder.use("out"), ")"),
        L.ret(built(L, one_bt(L, simple(L, "bool")), text(L, builder.use("out")))),
    )


def collate_case(L, ctx, path, scope):
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        sub(L, ctx, path, scope, "cb", builder.field(v, "e"), "Collate"),
        ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
        ts(L, builder.use("out"), "collate"),
        ts(
            L,
            builder.use("out"),
            L.cat('"', L.call("str_replace", builder.tuple(builder.field(v, "collation"), L.s('"'), L.s('""'))), '"'),
        ),
        L.ret(built(L, builder.field(builder.use("cb"), "type"), text(L, builder.use("out")))),
    )


def check_str(L, ctx, path, scope, bt_list, seg):
    builder = L.builder
    return builder.match_of(
        L.call("assert_scalar", builder.tuple(L.g(ctx, "errs"), pp(L, path, seg), bt_list)),
        "gt",
        None,
        (
            "some",
            L.drop(
                L.call(
                    "check_general_same_type",
                    builder.tuple(ctx, pp(L, path, seg), builder.use("gt"), simple(L, "string")),
                )
            ),
        ),
        ("none", builder.sequence()),
    )


def between_case(L, ctx, path, scope, simple_):
    """`simple_`: the dialect's `simple` (a non-custom type)."""
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        sub(L, ctx, path, scope, "bx", builder.field(v, "e"), "Between expr"),
        sub(L, ctx, path, scope, "bl", builder.field(v, "low"), "Between low"),
        sub(L, ctx, path, scope, "bh", builder.field(v, "high"), "Between high"),
        L.drop(
            L.call(
                "check_general_same",
                builder.tuple(
                    ctx, path, builder.field(builder.use("bx"), "type"), builder.field(builder.use("bl"), "type")
                ),
            )
        ),
        L.drop(
            L.call(
                "check_general_same",
                builder.tuple(
                    ctx, path, builder.field(builder.use("bx"), "type"), builder.field(builder.use("bh"), "type")
                ),
            )
        ),
        ts(L, builder.use("out"), builder.field(builder.use("bx"), "sql")),
        L.if_(builder.field(v, "negated"), ts(L, builder.use("out"), "not")),
        ts(L, builder.use("out"), "between"),
        ts(L, builder.use("out"), builder.field(builder.use("bl"), "sql")),
        ts(L, builder.use("out"), "and"),
        ts(L, builder.use("out"), builder.field(builder.use("bh"), "sql")),
        L.ret(
            built(
                L,
                one_bt(
                    L,
                    simple_(
                        L,
                        "bool",
                        any_opt(
                            L,
                            builder.field(builder.use("bx"), "type"),
                            builder.field(builder.use("bl"), "type"),
                            builder.field(builder.use("bh"), "type"),
                        ),
                    ),
                ),
                text(L, builder.use("out")),
            )
        ),
    )


def case_case(L, ctx, path, scope):
    builder = L.builder
    v = builder.use("v")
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
                            builder.let("ob", build(L, ctx, pp(L, path, "Case operand"), scope, builder.use("opnd"))),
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
            builder.let("cb", build(L, ctx, builder.use("cpath"), scope, builder.field(builder.use("br"), "cond"))),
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
                        "check_bool", builder.tuple(ctx, builder.use("cpath"), builder.field(builder.use("cb"), "type"))
                    ),
                ),
            ),
            ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
            ts(L, builder.use("out"), "then"),
            builder.let("rpath", pp(L, path, "Case result ", L.to_s(L.cv("i")))),
            builder.let("rb", build(L, ctx, builder.use("rpath"), scope, builder.field(builder.use("br"), "res"))),
            L.cset(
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
            ts(L, builder.use("out"), builder.field(builder.use("rb"), "sql")),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        builder.match_of(
            builder.field(v, "else_"),
            "els",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    ts(L, builder.use("out"), "else"),
                    builder.let("eb", build(L, ctx, pp(L, path, "Case else"), scope, builder.use("els"))),
                    L.cset(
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
                                            builder.tuple(
                                                ctx,
                                                pp(L, path, "Case else"),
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
                    ts(L, builder.use("out"), builder.field(builder.use("eb"), "sql")),
                ),
            ),
        ),
        ts(L, builder.use("out"), "end"),
        builder.match_of(
            L.cv("res_type"),
            "rt",
            None,
            ("some", L.ret(built(L, builder.use("rt"), text(L, builder.use("out"))))),
            (
                "none",
                builder.sequence(
                    cerr(L, path, "Case must have at least one branch"),
                    L.ret(built(L, L.new_list("bt"), text(L, builder.use("out")))),
                ),
            ),
        ),
    )


def paren_case(L, ctx, path, scope):
    builder = L.builder
    return builder.sequence(
        builder.let("out", tok(L)),
        sub(L, ctx, path, scope, "pb", builder.use("v"), "Paren"),
        ts(L, builder.use("out"), "("),
        ts(L, builder.use("out"), builder.field(builder.use("pb"), "sql")),
        ts(L, builder.use("out"), ")"),
        L.ret(built(L, builder.field(builder.use("pb"), "type"), text(L, builder.use("out")))),
    )


def quote_str(L, x):
    builder = L.builder
    return L.cat("'", L.call("str_replace", builder.tuple(x, L.s("'"), L.s("''"))), "'")


def frame_bound_build(L):
    builder = L.builder
    return [
        L.ret(
            L.match(
                L.a(3),
                "fb",
                [
                    ("unbounded_preceding", L.s("unbounded preceding")),
                    (
                        "preceding",
                        L.cat(builder.field(build(L, L.a(0), L.a(1), L.a(2), builder.use("fb")), "sql"), " preceding"),
                    ),
                    ("current_row", L.s("current row")),
                    (
                        "following",
                        L.cat(builder.field(build(L, L.a(0), L.a(1), L.a(2), builder.use("fb")), "sql"), " following"),
                    ),
                    ("unbounded_following", L.s("unbounded following")),
                ],
            )
        )
    ]


def window_frame_build(L, ctx, path, scope):
    builder = L.builder
    fr = L.a(3)
    return [
        builder.let("out", tok(L)),
        ts(
            L,
            builder.use("out"),
            L.match(
                builder.field(fr, "type"),
                "_",
                [("rows", L.s("rows")), ("range", L.s("range")), ("groups", L.s("groups"))],
            ),
        ),
        builder.let(
            "start",
            L.call("frame_bound_build", builder.tuple(ctx, pp(L, path, "Start"), scope, builder.field(fr, "start"))),
        ),
        builder.match_of(
            builder.field(fr, "end"),
            "fe",
            None,
            (
                "some",
                builder.sequence(
                    ts(L, builder.use("out"), "between"),
                    ts(L, builder.use("out"), builder.use("start")),
                    ts(L, builder.use("out"), "and"),
                    ts(
                        L,
                        builder.use("out"),
                        L.call("frame_bound_build", builder.tuple(ctx, pp(L, path, "End"), scope, builder.use("fe"))),
                    ),
                ),
            ),
            ("none", ts(L, builder.use("out"), builder.use("start"))),
        ),
        builder.match_of(
            builder.field(fr, "exclude"),
            "fx",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    ts(L, builder.use("out"), "exclude"),
                    ts(
                        L,
                        builder.use("out"),
                        L.match(
                            builder.use("fx"),
                            "_",
                            [
                                ("current_row", L.s("current row")),
                                ("group", L.s("group")),
                                ("ties", L.s("ties")),
                                ("no_others", L.s("no others")),
                            ],
                        ),
                    ),
                ),
            ),
        ),
        L.ret(text(L, builder.use("out"))),
    ]


def mkexpr(L, tag, payload=None):
    return L.new("expr", entry("view", L.var("expr_view", tag, payload)))


def call_of(L, name, args, compute, distinct=None):
    return mkexpr(
        L,
        "call",
        L.mk(
            "e_call",
            entry("func", name),
            entry("args", args),
            entry("compute_type", L.up(compute, "compute_type")),
            entry("filter", L.none("expr")),
            entry("distinct", distinct if distinct is not None else L.false()),
            entry("order_by", L.new_list("order_by")),
        ),
    )


def first_type(L, cargs):
    """`args.first().and_then(|a| a.0.first())`'s type, or return the empty type."""
    builder = L.builder
    return [
        L.if_(L.eq(L.len_(cargs), L.int_(0)), L.ret(L.new_list("bt"))),
        L.if_(L.eq(L.len_(L.get(cargs, L.int_(0))), L.int_(0)), L.ret(L.new_list("bt"))),
        builder.let("t", builder.field(L.get(L.get(cargs, L.int_(0)), L.int_(0)), "type")),
    ]


def ct(L, name, fields, body):
    L.obj("ct_" + name, fields, getters=False)
    L.impl_iface("ct_" + name, "compute_type", [("compute", body)])


def scalar_arg(L, cargs, then):
    """The first argument's scalar type as `t`, or return the empty type."""
    builder = L.builder
    return [
        L.if_(L.eq(L.len_(cargs), L.int_(0)), L.ret(L.new_list("bt"))),
        builder.match_of(
            L.call("assert_scalar", builder.tuple(L.g(L.a(0), "errs"), L.a(1), L.get(cargs, L.int_(0)))),
            "t",
            None,
            ("none", L.ret(L.new_list("bt"))),
            ("some", builder.sequence(*then())),
        ),
    ]


def ct_new(L, name, *pairs):
    builder = L.builder
    return L.new("ct_" + name, *(pairs or [entry("x", builder.tuple())]))


def param_case(L, ctx, path, scope, marker):
    """`marker()`: the SQL of the parameter (over the lets `t`, its type, and `n`, its 1-based number)."""
    builder, mb = L.builder, L.module_builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("ppath", pp(L, path, "Param (", builder.field(v, "name"), ")")),
        builder.let("t", builder.field(v, "type")),
        builder.let("ai", L.g(ctx, "arg_index")),
        L.cell("i", L.int_(0)),
        L.ifel(
            builder.call_method(builder.use("ai"), "has", builder.field(v, "name")),
            [
                L.cset(
                    "i", mb.as_(builder.call_method(builder.use("ai"), "get", builder.field(v, "name")), mb.types_int())
                ),
                builder.let("prev_t", builder.field(L.get(L.g(ctx, "args"), L.cv("i")), "type")),
                L.if_(
                    L.not_(L.call("type_eq", builder.tuple(builder.use("t"), builder.use("prev_t")))),
                    cerr(
                        L,
                        builder.use("ppath"),
                        "Parameter ",
                        builder.field(v, "name"),
                        " specified with multiple types: ",
                        L.call("type_debug", builder.use("t")),
                        ", ",
                        L.call("type_debug", builder.use("prev_t")),
                    ),
                ),
            ],
            [
                L.cset("i", L.len_(L.g(ctx, "args"))),
                builder.call_method(
                    builder.use("ai"),
                    "put",
                    builder.tuple(builder.field(v, "name"), mb.as_(L.cv("i"), L.TL("int_box"))),
                ),
                L.push(L.g(ctx, "args"), v),
            ],
        ),
        builder.let("n", L.to_s(L.add(L.cv("i"), L.int_(1)))),
        L.ret(
            built(
                L,
                L.new_list(
                    "bt",
                    L.mk(
                        "bt",
                        entry(
                            "binding",
                            L.mk("binding", entry("id", builder.field(v, "name")), entry("table_id", L.s(""))),
                        ),
                        entry("type", builder.use("t")),
                    ),
                ),
                marker(),
            )
        ),
    )


def outer_rev(L, ctx, name, *stmts):
    """A loop over the context's outer scopes, innermost first, each bound as `name`, running `stmts`."""
    builder = L.builder
    return L.range_(
        L.g(ctx, "outer_len"),
        name + "j",
        builder.let(
            name, L.get(L.g(ctx, "outer"), L.sub(L.sub(L.g(ctx, "outer_len"), L.int_(1)), builder.use(name + "j")))
        ),
        *stmts,
    )


def field_case(L, ctx, path, scope, qualified):
    """`qualified(v)`: the statements writing the table-qualified field `v` to `out`."""
    builder = L.builder
    v = builder.use("v")
    b = L.mk("binding", entry("id", builder.field(v, "field_id")), entry("table_id", builder.field(v, "table_id")))

    return builder.sequence(
        builder.let("name", b),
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
                                L.not_(L.eq(builder.field(v, "table_id"), L.s(""))),
                                builder.let("avail", L.new_list("str")),
                                L.each(
                                    L.g(scope, "entries"),
                                    "se",
                                    L.push(
                                        builder.use("avail"),
                                        L.cond(
                                            L.eq(builder.field(builder.use("se"), "binding", "table_id"), L.s("")),
                                            builder.field(builder.use("se"), "binding", "id"),
                                            L.cat(
                                                builder.field(builder.use("se"), "binding", "table_id"),
                                                ".",
                                                builder.field(builder.use("se"), "binding", "id"),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.let("sorted", L.call("strs_sorted", builder.use("avail"))),
                                builder.let("quoted", L.new_list("str")),
                                L.each(
                                    builder.use("sorted"),
                                    "sx",
                                    L.push(builder.use("quoted"), L.call("str_debug", builder.use("sx"))),
                                ),
                                cerr(
                                    L,
                                    path,
                                    "Expression references ",
                                    field_ref_debug(L, v),
                                    " but this field isn't available here (available fields: [",
                                    L.join(builder.use("quoted"), ", "),
                                    "])",
                                ),
                                L.ret(empty_built(L)),
                            ),
                            builder.let("found_list", L.new_list("type")),
                            L.each(
                                L.g(scope, "entries"),
                                "se",
                                L.if_(
                                    L.eq(
                                        builder.field(builder.use("se"), "binding", "id"), builder.field(v, "field_id")
                                    ),
                                    L.push(builder.use("found_list"), builder.field(builder.use("se"), "type")),
                                ),
                            ),
                            L.if_(
                                L.eq(L.len_(builder.use("found_list")), L.int_(0)),
                                builder.module_builder.labeled(
                                    "os2",
                                    outer_rev(
                                        L,
                                        ctx,
                                        "osc2",
                                        L.each(
                                            L.g(builder.use("osc2"), "entries"),
                                            "se",
                                            L.if_(
                                                L.eq(
                                                    builder.field(builder.use("se"), "binding", "id"),
                                                    builder.field(v, "field_id"),
                                                ),
                                                L.push(
                                                    builder.use("found_list"), builder.field(builder.use("se"), "type")
                                                ),
                                            ),
                                        ),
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
                                    path,
                                    "Field ",
                                    L.call("str_debug", builder.field(v, "field_id")),
                                    " is ambiguous (found in multiple tables)",
                                ),
                                L.ret(empty_built(L)),
                            ),
                            L.if_(
                                L.eq(L.len_(builder.use("found_list")), L.int_(0)),
                                cerr(
                                    L,
                                    path,
                                    "Field ",
                                    L.call("str_debug", builder.field(v, "field_id")),
                                    " not found in any table",
                                ),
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
            L.eq(builder.field(v, "table_id"), L.s("")),
            [tid(L, builder.use("out"), builder.field(v, "field_id"))],
            qualified(v),
        ),
        L.ret(
            built(
                L,
                L.new_list("bt", L.mk("bt", entry("binding", builder.use("name")), entry("type", builder.use("t")))),
                text(L, builder.use("out")),
            )
        ),
    )


def field_sql(L, ctx, v, has_info):
    """The SQL name of the field `v` (of the let `real_table`), `has_info` whether its table is known."""
    builder = L.builder
    return builder.let(
        "sql_field",
        L.cond(
            has_info,
            L.match(
                L.call(
                    "table_info_field",
                    builder.tuple(
                        builder.call_method(L.g(ctx, "tables"), "get", builder.use("real_table")),
                        builder.field(v, "field_id"),
                    ),
                ),
                "fi",
                [("some", builder.field(builder.use("fi"), "sql_name")), ("none", builder.field(v, "field_id"))],
            ),
            builder.field(v, "field_id"),
        ),
    )


def cast_case(L, ctx, path, scope, open_, sep, type_sql):
    """The SQL `<open_> <e> <sep> <type_sql(v)> )`."""
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        sub(L, ctx, path, scope, "cb", builder.field(v, "e"), "Cast"),
        builder.let(
            "got",
            L.call(
                "assert_scalar",
                builder.tuple(L.g(ctx, "errs"), pp(L, path, "Cast"), builder.field(builder.use("cb"), "type")),
            ),
        ),
        ts(L, builder.use("out"), open_),
        ts(L, builder.use("out"), builder.field(builder.use("cb"), "sql")),
        ts(L, builder.use("out"), sep),
        ts(L, builder.use("out"), type_sql(v)),
        ts(L, builder.use("out"), ")"),
        builder.let("ct", builder.field(v, "type")),
        L.ret(
            built(
                L,
                one_bt(
                    L,
                    L.with_flag(
                        builder.use("ct"),
                        "opt",
                        L.or_(
                            builder.field(builder.use("ct"), "opt"),
                            L.match(
                                builder.use("got"),
                                "g",
                                [("some", builder.field(builder.use("g"), "opt")), ("none", L.false())],
                            ),
                        ),
                    ),
                ),
                text(L, builder.use("out")),
            )
        ),
    )


def like_case(L, ctx, path, scope, flag):
    """`flag`: the `e_like` bool field (and its operator) replacing `like`."""
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        sub(L, ctx, path, scope, "lx", builder.field(v, "expr"), "Like expr"),
        sub(L, ctx, path, scope, "lp", builder.field(v, "pattern"), "Like pattern"),
        check_str(L, ctx, path, scope, builder.field(builder.use("lx"), "type"), "Like expr"),
        check_str(L, ctx, path, scope, builder.field(builder.use("lp"), "type"), "Like pattern"),
        L.cell("aopt", any_opt(L, builder.field(builder.use("lx"), "type"), builder.field(builder.use("lp"), "type"))),
        ts(L, builder.use("out"), builder.field(builder.use("lx"), "sql")),
        ts(L, builder.use("out"), L.cond(builder.field(v, flag), L.s(flag), L.s("like"))),
        ts(L, builder.use("out"), builder.field(builder.use("lp"), "sql")),
        builder.match_of(
            builder.field(v, "escape"),
            "esc",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    builder.let("le", build(L, ctx, pp(L, path, "Like escape"), scope, builder.use("esc"))),
                    check_str(L, ctx, path, scope, builder.field(builder.use("le"), "type"), "Like escape"),
                    L.cset("aopt", L.or_(L.cv("aopt"), any_opt(L, builder.field(builder.use("le"), "type")))),
                    ts(L, builder.use("out"), "escape"),
                    ts(L, builder.use("out"), builder.field(builder.use("le"), "sql")),
                ),
            ),
        ),
        L.ret(built(L, one_bt(L, simple(L, "bool", L.cv("aopt"))), text(L, builder.use("out")))),
    )


def prefix_case(L, ctx, path, scope, seg):
    """`seg(v)`: the operand's path segment."""
    builder = L.builder
    v = builder.use("v")
    return builder.sequence(
        builder.let("out", tok(L)),
        ts(L, builder.use("out"), L.match(builder.field(v, "op"), "_", [(t, L.s(tk)) for t, _, tk in PREFIX_OPS])),
        sub(L, ctx, path, scope, "rb", builder.field(v, "right"), seg(v)),
        L.if_(
            L.is_tag(builder.field(v, "op"), ["not"]),
            L.call("check_bool", builder.tuple(ctx, path, builder.field(builder.use("rb"), "type"))),
        ),
        ts(L, builder.use("out"), builder.field(builder.use("rb"), "sql")),
        L.ret(built(L, builder.field(builder.use("rb"), "type"), text(L, builder.use("out")))),
    )


def in_array_check(L, ctx, path):
    """`in` over an array: the element types `rt` of the array operand `rb` checked against `lb`'s."""
    builder = L.builder
    return [
        builder.let("rt", L.new_list("bt")),
        L.each(
            builder.field(builder.use("rb"), "type"),
            "x",
            L.push(
                builder.use("rt"),
                L.mk(
                    "bt",
                    entry("binding", builder.field(builder.use("x"), "binding")),
                    entry("type", L.with_flag(builder.field(builder.use("x"), "type"), "arr", L.false())),
                ),
            ),
        ),
        L.if_(
            L.and_(
                L.lt(L.int_(0), L.len_(builder.field(builder.use("lb"), "type"))),
                L.lt(L.int_(0), L.len_(builder.use("rt"))),
            ),
            L.drop(
                L.call(
                    "check_general_same",
                    builder.tuple(ctx, path, builder.field(builder.use("lb"), "type"), builder.use("rt")),
                )
            ),
        ),
    ]


def in_set_check(L, ctx, path, mismatch):
    """`in` over a list/subquery: `rb`'s types (`rt_`) checked against `lb`'s (`lt_`) whole or per row; `mismatch()` the
    error otherwise."""
    builder, mb = L.builder, L.module_builder
    return [
        builder.let("lt_", builder.field(builder.use("lb"), "type")),
        builder.let("rt_", builder.field(builder.use("rb"), "type")),
        L.if_(
            L.and_(L.lt(L.int_(0), L.len_(builder.use("lt_"))), L.lt(L.int_(0), L.len_(builder.use("rt_")))),
            L.ifel(
                L.eq(L.len_(builder.use("rt_")), L.len_(builder.use("lt_"))),
                [
                    L.drop(
                        L.call("check_general_same", builder.tuple(ctx, path, builder.use("lt_"), builder.use("rt_")))
                    )
                ],
                [
                    L.ifel(
                        L.eq(mb.operator_mod(L.len_(builder.use("rt_")), L.len_(builder.use("lt_"))), L.int_(0)),
                        [
                            L.range_(
                                mb.operator_div(L.len_(builder.use("rt_")), L.len_(builder.use("lt_"))),
                                "si",
                                builder.let("subr", L.new_list("bt")),
                                L.range_(
                                    L.len_(builder.use("lt_")),
                                    "sj",
                                    L.push(
                                        builder.use("subr"),
                                        L.get(
                                            builder.use("rt_"),
                                            L.add(
                                                mb.operator_mul(builder.use("si"), L.len_(builder.use("lt_"))),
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


def chain_body(L, ctx, path, scope, v, simple_, wrap):
    """An and/or chain `v`'s elements joined by the let `token` (`wrap(x, b)`: the SQL of the element `x` built as
    `b`), typed an optional-if-any bool."""
    builder = L.builder
    return [
        builder.let("out", tok(L)),
        L.cell("aopt", L.false()),
        L.cell("i", L.int_(0)),
        L.each(
            builder.field(v, "exprs"),
            "cx",
            L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, builder.use("out"), builder.use("token"))),
            builder.let("cpath", pp(L, path, "Chain element ", L.to_s(L.cv("i")))),
            builder.let("cb", build(L, ctx, builder.use("cpath"), scope, builder.use("cx"))),
            L.call("check_bool", builder.tuple(ctx, builder.use("cpath"), builder.field(builder.use("cb"), "type"))),
            ts(L, builder.use("out"), wrap(builder.use("cx"), builder.use("cb"))),
            L.cset("aopt", L.or_(L.cv("aopt"), any_opt(L, builder.field(builder.use("cb"), "type")))),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        L.ret(built(L, one_bt(L, simple_(L, "bool", L.cv("aopt"))), text(L, builder.use("out")))),
    ]


def row_body(L, ctx, path, scope, v):
    """The row (list) `v`: `( <el>, ... )` typed the concatenation of its elements' types."""
    builder = L.builder
    return [
        builder.let("out", tok(L)),
        ts(L, builder.use("out"), "("),
        builder.let("types", L.new_list("bt")),
        L.cell("i", L.int_(0)),
        L.each(
            v,
            "el",
            L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, builder.use("out"), ",")),
            L.if_(L.is_tag(builder.use("parent"), ["in_list"]), L.m(ctx, "set_parent", L.var("parent", "comparison"))),
            builder.let("b", build(L, ctx, path, scope, builder.use("el"))),
            ts(L, builder.use("out"), builder.field(builder.use("b"), "sql")),
            L.each(builder.field(builder.use("b"), "type"), "x", L.push(builder.use("types"), builder.use("x"))),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        ts(L, builder.use("out"), ")"),
        L.ret(built(L, builder.use("types"), text(L, builder.use("out")))),
    ]


def window_spec_body(L, ctx, path, scope, sp, order_into):
    """A window spec `sp`'s `partition by`, `order by` (`order_into(t, list_, seg)`) and frame SQL into `out`, the cell
    `first` whether nothing was written yet."""
    builder = L.builder
    return [
        L.if_(
            L.lt(L.int_(0), L.len_(builder.field(sp, "partition_by"))),
            ts(L, builder.use("out"), "partition by"),
            L.cell("pi", L.int_(0)),
            L.each(
                builder.field(sp, "partition_by"),
                "pb",
                L.if_(L.lt(L.int_(0), L.cv("pi")), ts(L, builder.use("out"), ",")),
                builder.let(
                    "pbb", build(L, ctx, pp(L, path, "Partition by ", L.to_s(L.cv("pi"))), scope, builder.use("pb"))
                ),
                ts(L, builder.use("out"), builder.field(builder.use("pbb"), "sql")),
                L.cset("pi", L.add(L.cv("pi"), L.int_(1))),
            ),
            L.cset("first", L.false()),
        ),
        L.if_(
            L.lt(L.int_(0), L.len_(builder.field(sp, "order_by"))),
            L.if_(L.not_(L.cv("first")), ts(L, builder.use("out"), " ")),
            ts(L, builder.use("out"), "order by"),
            order_into(builder.use("out"), builder.field(sp, "order_by"), "Order by "),
            L.cset("first", L.false()),
        ),
        builder.match_of(
            builder.field(sp, "frame"),
            "fr",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    L.if_(L.not_(L.cv("first")), ts(L, builder.use("out"), " ")),
                    ts(
                        L,
                        builder.use("out"),
                        L.call(
                            "window_frame_build", builder.tuple(ctx, pp(L, path, "Frame"), scope, builder.use("fr"))
                        ),
                    ),
                ),
            ),
        ),
    ]
