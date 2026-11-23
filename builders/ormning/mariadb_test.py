"""good-ormning-mariadb-test.atz: the mariadb_spec.py cases on good-ormning-mariadb.atz at compile time, logged in the
oracle's format; tests/ormning/good-ormning-mariadb-test.att compares the log with the crate's output."""

from . import mariadb
from . import mariadb_spec as spec
from . import test_common


class Case:
    lib = test_common.lib
    log = test_common.log
    fv = test_common.fv
    exprs = test_common.exprs
    opt_expr = test_common.opt_expr
    fields = test_common.fields
    fresh = test_common.fresh
    type_ = test_common.type_
    set_values = test_common.set_values
    returns = test_common.returns
    bound = test_common.bound
    select_body_value = test_common.select_body_value
    body = test_common.body
    with_value = test_common.with_value
    version = test_common.version
    op_table = test_common.op_table
    op_field = test_common.op_field
    op_index = test_common.op_index
    migration = test_common.migration

    def __init__(self, builder):
        self.builder = builder
        self.module_builder = builder.module_builder

    def expr(self, x):
        builder, module_builder = self.builder, self.module_builder
        kind = x[0]

        def ex(name, arg):
            return builder.call(self.lib("expr", name), arg)

        nums = {
            "i16": module_builder.builtin("types", "short"),
            "i32": module_builder.types_int(),
            "i64": module_builder.types_long(),
            "u32": module_builder.builtin("types", "uint"),
            "anyint": module_builder.types_long(),
            "f32": builder.types_float(),
            "f64": builder.types_double(),
        }
        if kind in nums:
            return ex(
                {"anyint": "lit_any_int"}.get(kind, "lit_" + kind), module_builder.as_(builder.number(x[1]), nums[kind])
            )
        if kind == "str":
            return ex("lit_string", builder.string_constant(x[1]))
        if kind in ("date", "time", "timestamp"):
            return ex("lit_" + kind, builder.string_constant(x[1]))
        if kind == "decimal":
            return ex("lit_any_decimal", builder.string_constant(x[1]))
        if kind == "bool":
            return ex("lit_bool", module_builder.as_(builder.boolean(x[1]), module_builder.types_bool()))
        if kind == "bytes":
            ub = module_builder.builtin("types", "ubyte")
            return ex("lit_bytes", builder.list_new(ub, *[module_builder.as_(builder.number(b), ub) for b in x[1]]))
        if kind == "null":
            return ex(
                "lit_null",
                builder.call(self.lib("types", "simple"), builder.call(self.lib("prims", x[1]), builder.tuple())),
            )
        return self.query_expr(x)

    def op_custom(self, op, bind):
        """`("custom", id, rust name, (base type, type mods...))`."""
        builder = self.builder
        _, cid, rust, base = op
        t = builder.call(self.lib("types", base[0]), builder.tuple())
        for mod in base[1:]:
            t = builder.call(self.lib("types", mod), t)
        return [
            builder.let(
                "c_" + cid,
                builder.call(
                    self.lib("version", "custom_type"),
                    builder.tuple(builder.use(bind), builder.string_constant(cid), builder.string_constant(rust), t),
                ),
            )
        ]

    def field_mod(self, ft, mod):
        builder, module_builder = self.builder, self.module_builder
        if mod == "opt":
            return builder.call(self.lib("fields", "opt"), ft)
        if mod == "auto":
            return builder.call(self.lib("fields", "auto_increment"), ft)
        if mod[0] == "default":
            return builder.call(self.lib("fields", "default"), builder.tuple(ft, self.expr(mod[1])))
        if mod[0] == "max_len":
            return builder.call(
                self.lib("fields", "max_len"),
                builder.tuple(ft, module_builder.as_(builder.number(mod[1]), module_builder.builtin("types", "uint"))),
            )
        if mod[0] in ("precision", "scale"):
            return builder.call(
                self.lib("fields", mod[0]),
                builder.tuple(ft, module_builder.as_(builder.number(mod[1]), module_builder.builtin("types", "ubyte"))),
            )
        raise ValueError(mod)

    def op_pk(self, op, bind):
        """`("pk", table, fields, renamed from)`: MariaDB's primary key is always `PRIMARY`."""
        builder = self.builder
        _, t, fields, rf = op
        fl = test_common.field_vars(self, t, fields)
        out = [
            builder.let(
                "c", builder.call(self.lib("table", "primary_key"), builder.tuple(builder.use(test_common.tvar(t)), fl))
            )
        ]
        return out + test_common.renamed(self, "constraint", "c", rf)

    def op_fk(self, op, bind):
        """`("fk", table, name, remote table, field pairs, renamed from, on delete, on update)`."""
        builder = self.builder
        _, t, name, remote, pairs, rf, on_delete, on_update = op
        out = [test_common.fk_let(self, t, name, remote, pairs)]
        for which, action in [("on_delete", on_delete), ("on_update", on_update)]:
            if action:
                out.append(
                    builder.call(
                        self.lib("constraint", which),
                        builder.tuple(builder.use("c"), builder.call(self.lib("fk_action", action), builder.tuple())),
                    )
                )
        return out + test_common.renamed(self, "constraint", "c", rf)

    def migration_version_log(self, mv):
        """The statements and the migration hash of the migrated version `mv`."""
        builder = self.builder
        return builder.sequence(
            test_common.migration_statement_logs(self, mv),
            self.log(
                builder.concatenate(
                    builder.string_constant("v"),
                    builder.to_string(builder.field(mv(), "version")),
                    builder.string_constant(" hash: "),
                    builder.field(mv(), "hash"),
                )
            ),
        )

    def frame_bound(self, kind):
        return self.lib("expr", "frame_bound_" + kind)

    # ---- query expressions

    def long_(self, n):
        builder, module_builder = self.builder, self.module_builder

        def lg(v):
            return module_builder.as_(builder.number(v), module_builder.types_long())

        if -(1 << 53) <= n <= (1 << 53):
            return lg(n)
        return module_builder.operator_add(module_builder.operator_mul(lg(n >> 32), lg(1 << 32)), lg(n & 0xFFFFFFFF))

    def bool_(self, b):
        return self.module_builder.as_(self.builder.boolean(b), self.module_builder.types_bool())

    def strs(self, xs):
        return self.builder.list_new(self.module_builder.types_string(), *[self.builder.string_constant(x) for x in xs])

    def opt_str(self, x):
        st = self.module_builder.types_string()
        return (
            self.builder.option_none(st) if x is None else self.builder.option_some(st, self.builder.string_constant(x))
        )

    def types(self, specs):
        return self.builder.list_new(self.lib("types", "type"), *[self.type_(t) for t in specs])

    def enum(self, group, tag):
        return self.builder.call(self.lib("expr", group + "_" + tag), self.builder.tuple())

    def order_pairs(self, os):
        builder = self.builder
        return builder.list_new(
            builder.tuple(self.lib("expr", "type"), self.lib("order_type")),
            *[builder.tuple(self.expr(o), self.enum("order", od)) for o, od in os],
        )

    def fn(self, name, args):
        builder = self.builder

        def f():
            return self.lib("expr", "fn_" + name)

        if name in ("avg", "sum", "max", "min", "count", "count_distinct", "length", "abs", "values"):
            return builder.call(f(), self.expr(args[0]))
        if name in ("row_number", "rank", "dense_rank"):
            return builder.call(f(), builder.tuple())
        if name in ("and", "or"):
            return builder.call(self.lib("expr", "expr_" + name), self.exprs(args[0]))
        if name in ("coalesce", "mod"):
            return builder.call(f(), self.exprs(args[0]))
        if name == "nullif":
            return builder.call(f(), builder.tuple(self.expr(args[0]), self.expr(args[1])))
        if name == "if":
            return builder.call(f(), builder.tuple(self.expr(args[0]), self.expr(args[1]), self.expr(args[2])))
        if name == "str_to_str":
            return builder.call(f(), builder.tuple(builder.string_constant(args[0]), self.expr(args[1])))
        if name == "fixed":
            return builder.call(
                f(),
                builder.tuple(
                    builder.string_constant(args[0]),
                    self.exprs(args[1]),
                    builder.call(self.lib("prims", args[2]), builder.tuple()),
                    self.enum("fn_opt", args[3]),
                ),
            )
        if name == "string":
            return builder.call(
                f(), builder.tuple(builder.string_constant(args[0]), self.exprs(args[1]), self.enum("fn_opt", args[2]))
            )
        if name in ("same_as_first", "greatest_least", "window_value", "date_add"):
            return builder.call(f(), builder.tuple(builder.string_constant(args[0]), self.exprs(args[1])))
        if name in ("eq_field", "gt_field", "gte_field", "lt_field", "lte_field", "in_field", "field_param"):
            return builder.call(
                self.lib("expr", name), builder.tuple(builder.string_constant(args[0]), self.fv(args[1], args[2]))
            )
        raise ValueError(name)

    def frame(self, fr):
        builder = self.builder
        if fr is None:
            return builder.option_none(self.lib("expr", "window_frame_type"))
        ftype, start, end = fr
        bt = self.lib("expr", "frame_bound_type")
        return builder.option_some(
            self.lib("expr", "window_frame_type"),
            builder.call(
                self.lib("expr", "window_frame"),
                builder.tuple(
                    self.enum("frame_type", ftype),
                    self.bound(start),
                    builder.option_none(bt) if end is None else builder.option_some(bt, self.bound(end)),
                ),
            ),
        )

    def window_spec_args(self, base, part, order, fr):
        return self.builder.tuple(self.opt_str(base), self.exprs(part), self.order_pairs(order), self.frame(fr))

    def query_expr(self, x):
        builder, module_builder = self.builder, self.module_builder
        kind = x[0]

        def ex(name, arg):
            return builder.call(self.lib("expr", name), arg)

        if kind == "anyfloat":
            return ex("lit_any_float", module_builder.as_(builder.number(x[1]), builder.types_double()))
        if kind == "u64":
            return ex("lit_u64", self.long_(x[1] - (1 << 64) if x[1] >= 1 << 63 else x[1]))
        if kind == "datetime":
            return ex("lit_datetime", self.long_(x[1]))
        if kind == "field":
            return ex("e_field", self.fv(x[1], x[2]))
        if kind == "fref":
            return ex("e_field_ref", builder.tuple(builder.string_constant(x[1]), builder.string_constant(x[2])))
        if kind == "param":
            return ex("e_param", builder.tuple(builder.string_constant(x[1]), self.type_(x[2])))
        if kind == "plist":
            return ex("e_param_list", builder.tuple(builder.string_constant(x[1]), self.types(x[2])))
        if kind == "bin":
            return ex("e_bin_op", builder.tuple(self.expr(x[2]), self.enum("binop", x[1]), self.expr(x[3])))
        if kind == "chain":
            return ex("e_bin_op_chain", builder.tuple(self.enum("binop", x[1]), self.exprs(x[2])))
        if kind == "prefix":
            return ex("e_prefix_op", builder.tuple(self.enum("prefix_op", x[1]), self.expr(x[2])))
        if kind == "array":
            return ex("lit_array", self.exprs(x[1]))
        if kind == "paren":
            return ex("e_paren", self.expr(x[1]))
        if kind == "star":
            return ex("e_star", builder.tuple())
        if kind == "between":
            return ex("e_between", builder.tuple(self.expr(x[1]), self.bool_(x[2]), self.expr(x[3]), self.expr(x[4])))
        if kind == "like":
            return ex("e_like", builder.tuple(self.expr(x[1]), self.bool_(x[2]), self.expr(x[3]), self.opt_expr(x[4])))
        if kind == "case":
            et = self.lib("expr", "type")
            conds = builder.list_new(
                builder.tuple(et, et), *[builder.tuple(self.expr(c), self.expr(r)) for c, r in x[2]]
            )
            return ex("e_case", builder.tuple(self.opt_expr(x[1]), conds, self.opt_expr(x[3])))
        if kind == "cast":
            ut = module_builder.builtin("types", "uint")
            return ex(
                "e_cast",
                builder.tuple(
                    self.expr(x[1]),
                    self.type_(x[2]),
                    builder.list_new(ut, *[module_builder.as_(builder.number(a), ut) for a in x[3]]),
                ),
            )
        if kind == "collate":
            return ex("e_collate", builder.tuple(self.expr(x[1]), builder.string_constant(x[2])))
        if kind in ("exists", "subsel"):
            return ex("e_exists" if kind == "exists" else "e_select", self.select_value(x[1]))
        if kind == "extract":
            return ex("e_extract", builder.tuple(builder.string_constant(x[1]), self.expr(x[2])))
        if kind == "interval":
            return ex("e_interval", builder.tuple(self.expr(x[1]), builder.string_constant(x[2])))
        if kind == "group_concat":
            _, distinct, args, orders, sep, limit = x
            return ex(
                "e_group_concat",
                builder.tuple(
                    self.bool_(distinct),
                    self.exprs(args),
                    self.order_pairs(orders),
                    self.opt_str(sep),
                    self.opt_expr(limit),
                ),
            )
        if kind == "trim":
            tt = self.lib("expr", "trim_where_type")
            w = builder.option_none(tt) if x[1] is None else builder.option_some(tt, self.enum("trim_where", x[1]))
            return ex("e_trim", builder.tuple(w, self.opt_expr(x[2]), self.expr(x[3])))
        if kind == "window":
            over = x[2]
            if over[0] == "named":
                ov = ex("window_over_named", builder.string_constant(over[1]))
            else:
                ov = ex("window_over_spec", self.window_spec_args(*over[1:]))
            return ex("e_window", builder.tuple(self.expr(x[1]), ov))
        if kind == "call":
            _, func, args, rt, distinct = x
            return ex(
                "e_call",
                builder.tuple(
                    builder.string_constant(func),
                    self.exprs(args),
                    ex("compute_type_const", self.type_(rt)),
                    self.bool_(distinct),
                ),
            )
        if kind == "fn":
            return self.fn(x[1], x[2:])
        raise ValueError(x)

    # ---- statements

    def source(self, src, alias):
        builder = self.builder
        kind = src[0]
        if kind == "table":
            js = builder.call(self.lib("source", "table"), builder.use("t_" + src[1]))
        elif kind == "table_id":
            js = builder.call(self.lib("source", "table_id"), builder.string_constant(src[1]))
        elif kind == "empty":
            js = builder.call(self.lib("source", "empty"), builder.tuple())
        elif kind == "subsel":
            js = builder.call(self.lib("source", "subsel"), self.select_value(src[1]))
        elif kind == "unnest":
            _, name, types, ordinality, cols = src
            js = builder.call(
                self.lib("source", "unnest"),
                builder.tuple(
                    builder.string_constant(name), self.types(types), self.bool_(ordinality), self.strs(cols)
                ),
            )
        else:
            raise ValueError(src)
        return builder.call(self.lib("source", "named"), builder.tuple(js, self.opt_str(alias)))

    def join_value(self, j):
        builder = self.builder
        jt, jsrc, jalias, cond = j
        ct = self.lib("join_condition", "type")
        if cond is None:
            c = builder.option_none(ct)
        elif cond[0] == "on":
            c = builder.option_some(ct, builder.call(self.lib("join_condition", "on"), self.expr(cond[1])))
        elif cond[0] == "using":
            c = builder.option_some(ct, builder.call(self.lib("join_condition", "using"), self.strs(cond[1])))
        else:
            c = builder.option_some(ct, builder.call(self.lib("join_condition", "natural"), builder.tuple()))
        return builder.call(
            self.lib("source", "join"),
            builder.tuple(builder.call(self.lib("join_type", jt), builder.tuple()), self.source(jsrc, jalias), c),
        )

    def common_clauses(self, qv, cl):
        """returns, where, joins, group, having, order, limit, offset, distinct, junctions (select and select body)"""
        builder = self.builder
        stmts = self.returns(qv, cl.get("returns", []))
        if "where" in cl:
            stmts.append(builder.call_method(qv, "where_", self.expr(cl["where"])))
        for j in cl.get("joins", []):
            stmts.append(builder.call_method(qv, "join", self.join_value(j)))
        if "group" in cl:
            stmts.append(builder.call_method(qv, "group", self.exprs(cl["group"])))
        if "having" in cl:
            stmts.append(builder.call_method(qv, "having", self.expr(cl["having"])))
        for o, od in cl.get("order", []):
            stmts.append(builder.call_method(qv, "order", builder.tuple(self.expr(o), self.enum("order", od))))
        if "limit" in cl:
            stmts.append(builder.call_method(qv, "limit", self.expr(cl["limit"])))
        if "offset" in cl:
            stmts.append(builder.call_method(qv, "offset", self.expr(cl["offset"])))
        if cl.get("distinct"):
            stmts.append(builder.call_method(qv, "distinct", self.bool_(True)))
        for op, js in cl.get("junctions", []):
            stmts.append(
                builder.call_method(
                    qv,
                    "junction",
                    builder.call(
                        self.lib("junction", "new"),
                        builder.tuple(builder.call(self.lib("junction", op), builder.tuple()), self.body(js)),
                    ),
                )
            )
        return stmts

    def select_value(self, spec):
        """A select object (a labeled block making it)."""
        builder, module_builder = self.builder, self.module_builder
        _, src, cl = spec
        q = self.fresh("q")
        if cl.get("new"):
            made = builder.call(self.lib("select", "new"), builder.use("t_" + src[1]))
        else:
            made = builder.call(self.lib("select", "new_from"), self.source(src, cl.get("alias")))
        stmts = [builder.let(q, made)]
        qv = builder.use(q)
        stmts += self.common_clauses(qv, cl)
        if "fetch" in cl:
            qty, ties = cl["fetch"]
            stmts.append(
                builder.call_method(
                    qv,
                    "fetch",
                    builder.call(self.lib("select", "fetch"), builder.tuple(self.opt_expr(qty), self.bool_(ties))),
                )
            )
        if "lock" in cl:
            stmts.append(
                builder.call_method(qv, "lock", builder.call(self.lib("select", "lock", cl["lock"]), builder.tuple()))
            )
        if "first" in cl:
            stmts.append(builder.call_method(qv, "first", self.select_value(cl["first"])))
        for name, base, part, order, fr in cl.get("windows", []):
            stmts.append(
                builder.call_method(
                    qv,
                    "window",
                    builder.tuple(
                        builder.string_constant(name),
                        builder.call(self.lib("expr", "window_spec"), self.window_spec_args(base, part, order, fr)),
                    ),
                )
            )
        if "with_" in cl:
            ws, w = self.with_value(cl["with_"])
            stmts += ws
            stmts.append(builder.call_method(qv, "with", w))
        lbl = self.fresh("sel")
        return module_builder.labeled(lbl, builder.sequence(*stmts, module_builder.return_to(lbl, qv)))

    def query(self, spec):
        """A query record."""
        builder = self.builder
        kind = spec[0]
        name = builder.string_constant("q")
        if kind == "update":
            return builder.call(self.lib("update", "build_query"), builder.tuple(self.write_value(spec), name))
        rc = builder.call(self.lib("res_count", spec[-1]), builder.tuple())
        cl = spec[2] if kind == "select" else spec[-2]
        v = self.select_value(spec[:3]) if kind == "select" else self.write_value(spec)
        if "res_name" in cl:
            return builder.call(
                self.lib(kind, "build_query_named_res"),
                builder.tuple(v, name, rc, builder.string_constant(cl["res_name"])),
            )
        return builder.call(self.lib(kind, "build_query"), builder.tuple(v, name, rc))

    def write_value(self, spec):
        """An insert/update/delete object (a labeled block making it)."""
        builder = self.builder
        kind = spec[0]
        q = self.fresh("w")
        qv = builder.use(q)
        stmts = []
        if kind in ("insert", "update"):
            _, t, values, cl = spec[:4]
            stmts.append(
                builder.let(
                    q,
                    builder.call(
                        self.lib(kind, "new"), builder.tuple(builder.use("t_" + t), self.set_values(t, values))
                    ),
                )
            )
        elif kind == "delete":
            _, t, cl = spec[:3]
            stmts.append(builder.let(q, builder.call(self.lib("delete", "new"), builder.use("t_" + t))))
        else:
            raise ValueError(spec)
        stmts += test_common.insert_sources(self, qv, t, cl)
        if cl.get("ignore"):
            stmts.append(builder.call_method(qv, "ignore", builder.tuple()))
        if cl.get("replace"):
            stmts.append(builder.call_method(qv, "replace", builder.tuple()))
        if "dku" in cl:
            stmts.append(builder.call_method(qv, "on_duplicate_key_update", self.set_values(t, cl["dku"])))
        if "alias" in cl:
            stmts.append(builder.call_method(qv, "alias", builder.string_constant(cl["alias"])))
        for j in cl.get("joins", []):
            stmts.append(builder.call_method(qv, "join", self.join_value(j)))
        for tg in cl.get("targets", []):
            stmts.append(builder.call_method(qv, "target", builder.string_constant(tg)))
        if "where" in cl:
            stmts.append(builder.call_method(qv, "where_", self.expr(cl["where"])))
        for o, od in cl.get("order", []):
            stmts.append(builder.call_method(qv, "order", builder.tuple(self.expr(o), self.enum("order", od))))
        if "limit" in cl:
            stmts.append(builder.call_method(qv, "limit", self.expr(cl["limit"])))
        stmts += self.returns(qv, cl.get("returns", []))
        lbl = self.fresh("qry")
        return self.module_builder.labeled(lbl, builder.sequence(*stmts, self.module_builder.return_to(lbl, qv)))

    def query_case(self, name, ops, spec):
        builder = self.builder
        out = [self.log(builder.string_constant("== " + name))]
        out += self.version(ops, "v")
        out.append(
            builder.let("qr", builder.call(self.lib("build_query"), builder.tuple(builder.use("v"), self.query(spec))))
        )

        def line(*xs):
            return self.log(builder.concatenate(*xs))

        def td(t):
            return builder.call(self.lib("type_debug"), t)

        part = builder.match_of(
            builder.use("pt"),
            "px",
            None,
            ("text", line(builder.string_constant("sql: "), builder.use("px"))),
            (
                "arg",
                builder.match_of(
                    builder.use("px"),
                    "qa",
                    None,
                    ("single", line(builder.string_constant("sql arg: "), builder.use("qa"))),
                    (
                        "list",
                        line(
                            builder.string_constant("sql list: "),
                            builder.field(builder.use("qa"), "name"),
                            builder.string_constant(" "),
                            builder.field(builder.use("qa"), "template"),
                            builder.string_constant(" "),
                            builder.to_string(builder.field(builder.use("qa"), "width")),
                        ),
                    ),
                    (
                        "table",
                        builder.sequence(
                            line(
                                builder.string_constant("sql table: "),
                                builder.field(builder.use("qa"), "name"),
                                builder.string_constant(" "),
                                builder.if_else(
                                    builder.field(builder.use("qa"), "with_ordinality"),
                                    builder.string_constant("true"),
                                    builder.string_constant("false"),
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("qa"), "templates"),
                                "tq",
                                line(builder.string_constant("sql table template: "), builder.use("tq")),
                            ),
                            builder.foreach(
                                builder.field(builder.use("qa"), "names"),
                                "tn",
                                line(builder.string_constant("sql table name: "), builder.use("tn")),
                            ),
                        ),
                    ),
                ),
            ),
        )
        arg = builder.if_else(
            builder.field(builder.use("a"), "list"),
            builder.sequence(
                line(builder.string_constant("arg list: "), builder.field(builder.use("a"), "name")),
                builder.foreach(
                    builder.field(builder.use("a"), "types"),
                    "at",
                    line(builder.string_constant("arg list type: "), td(builder.use("at"))),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("a"), "types"),
                "at",
                line(
                    builder.string_constant("arg: "),
                    builder.field(builder.use("a"), "name"),
                    builder.string_constant(": "),
                    td(builder.use("at")),
                ),
            ),
        )
        out.append(
            builder.match_of(
                builder.use("qr"),
                "r",
                None,
                (
                    "ok",
                    builder.sequence(
                        builder.foreach(builder.field(builder.use("r"), "parts"), "pt", part),
                        builder.foreach(builder.field(builder.use("r"), "args"), "a", arg),
                        builder.foreach(
                            builder.field(builder.use("r"), "returns"),
                            "c",
                            line(
                                builder.string_constant("ret: "),
                                builder.field(builder.use("c"), "name"),
                                builder.string_constant(": "),
                                td(builder.field(builder.use("c"), "type")),
                            ),
                        ),
                    ),
                ),
                (
                    "err",
                    builder.foreach(
                        builder.use("r"),
                        "er",
                        self.log(builder.concatenate(builder.string_constant("err: "), builder.use("er"))),
                    ),
                ),
            )
        )
        return builder.sequence(*out)


def module(builder):
    return test_common.module(builder, Case(builder), mariadb.FILE, spec)
