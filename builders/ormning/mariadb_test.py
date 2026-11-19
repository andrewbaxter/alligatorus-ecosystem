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

    def __init__(self, e):
        self.e = e
        self.mb = e.mb

    def expr(self, x):
        e, mb = self.e, self.mb
        kind = x[0]

        def ex(name, arg):
            return e.call(self.lib("expr", name), arg)

        nums = {
            "i16": mb.builtin("types", "short"),
            "i32": mb.types_int(),
            "i64": mb.types_long(),
            "u32": mb.builtin("types", "uint"),
            "anyint": mb.types_long(),
            "f32": e.types_float(),
            "f64": e.types_double(),
        }
        if kind in nums:
            return ex({"anyint": "lit_any_int"}.get(kind, "lit_" + kind), mb.as_(e.n(x[1]), nums[kind]))
        if kind == "str":
            return ex("lit_string", e.dstr(x[1]))
        if kind in ("date", "time", "timestamp"):
            return ex("lit_" + kind, e.dstr(x[1]))
        if kind == "decimal":
            return ex("lit_any_decimal", e.dstr(x[1]))
        if kind == "bool":
            return ex("lit_bool", mb.as_(e.b(x[1]), mb.types_bool()))
        if kind == "bytes":
            ub = mb.builtin("types", "ubyte")
            return ex("lit_bytes", e.list_new(ub, *[mb.as_(e.n(b), ub) for b in x[1]]))
        if kind == "null":
            return ex("lit_null", e.call(self.lib("types", "simple"), e.call(self.lib("prims", x[1]), e.tup())))
        return self.query_expr(x)

    def op_custom(self, op, bind):
        """`("custom", id, rust name, (base type, type mods...))`."""
        e = self.e
        _, cid, rust, base = op
        t = e.call(self.lib("types", base[0]), e.tup())
        for mod in base[1:]:
            t = e.call(self.lib("types", mod), t)
        return [
            e.let(
                "c_" + cid,
                e.call(self.lib("version", "custom_type"), e.tup(e.v(bind), e.dstr(cid), e.dstr(rust), t)),
            )
        ]

    def field_mod(self, ft, mod):
        e, mb = self.e, self.mb
        if mod == "opt":
            return e.call(self.lib("fields", "opt"), ft)
        if mod == "auto":
            return e.call(self.lib("fields", "auto_increment"), ft)
        if mod[0] == "default":
            return e.call(self.lib("fields", "default"), e.tup(ft, self.expr(mod[1])))
        if mod[0] == "max_len":
            return e.call(self.lib("fields", "max_len"), e.tup(ft, mb.as_(e.n(mod[1]), mb.builtin("types", "uint"))))
        if mod[0] in ("precision", "scale"):
            return e.call(self.lib("fields", mod[0]), e.tup(ft, mb.as_(e.n(mod[1]), mb.builtin("types", "ubyte"))))
        raise ValueError(mod)

    def op_pk(self, op, bind):
        """`("pk", table, fields, renamed from)`: MariaDB's primary key is always `PRIMARY`."""
        e = self.e
        _, t, fields, rf = op
        fl = test_common.field_vars(self, t, fields)
        out = [e.let("c", e.call(self.lib("table", "primary_key"), e.tup(e.v(test_common.tvar(t)), fl)))]
        return out + test_common.renamed(self, "constraint", "c", rf)

    def op_fk(self, op, bind):
        """`("fk", table, name, remote table, field pairs, renamed from, on delete, on update)`."""
        e = self.e
        _, t, name, remote, pairs, rf, on_delete, on_update = op
        out = [test_common.fk_let(self, t, name, remote, pairs)]
        for which, action in [("on_delete", on_delete), ("on_update", on_update)]:
            if action:
                out.append(
                    e.call(
                        self.lib("constraint", which), e.tup(e.v("c"), e.call(self.lib("fk_action", action), e.tup()))
                    )
                )
        return out + test_common.renamed(self, "constraint", "c", rf)

    def migration_version_log(self, mv):
        """The statements and the migration hash of the migrated version `mv`."""
        e = self.e
        return e.seq(
            test_common.migration_statement_logs(self, mv),
            self.log(e.cat(e.dstr("v"), e.to_str(e.fld(mv(), "version")), e.dstr(" hash: "), e.fld(mv(), "hash"))),
        )

    def frame_bound(self, kind):
        return self.lib("expr", "frame_bound_" + kind)

    # ---- query expressions

    def long_(self, n):
        e, mb = self.e, self.mb

        def lg(v):
            return mb.as_(e.n(v), mb.types_long())

        if -(1 << 53) <= n <= (1 << 53):
            return lg(n)
        return mb.operator_add(mb.operator_mul(lg(n >> 32), lg(1 << 32)), lg(n & 0xFFFFFFFF))

    def bool_(self, b):
        return self.mb.as_(self.e.b(b), self.mb.types_bool())

    def strs(self, xs):
        return self.e.list_new(self.mb.types_string(), *[self.e.dstr(x) for x in xs])

    def opt_str(self, x):
        st = self.mb.types_string()
        return self.e.opt_none(st) if x is None else self.e.opt_some(st, self.e.dstr(x))

    def types(self, specs):
        return self.e.list_new(self.lib("types", "type"), *[self.type_(t) for t in specs])

    def enum(self, group, tag):
        return self.e.call(self.lib("expr", group + "_" + tag), self.e.tup())

    def order_pairs(self, os):
        e = self.e
        return e.list_new(
            e.tup(self.lib("expr", "type"), self.lib("order_type")),
            *[e.tup(self.expr(o), self.enum("order", od)) for o, od in os],
        )

    def fn(self, name, args):
        e = self.e

        def f():
            return self.lib("expr", "fn_" + name)

        if name in ("avg", "sum", "max", "min", "count", "count_distinct", "length", "abs", "values"):
            return e.call(f(), self.expr(args[0]))
        if name in ("row_number", "rank", "dense_rank"):
            return e.call(f(), e.tup())
        if name in ("and", "or"):
            return e.call(self.lib("expr", "expr_" + name), self.exprs(args[0]))
        if name in ("coalesce", "mod"):
            return e.call(f(), self.exprs(args[0]))
        if name == "nullif":
            return e.call(f(), e.tup(self.expr(args[0]), self.expr(args[1])))
        if name == "if":
            return e.call(f(), e.tup(self.expr(args[0]), self.expr(args[1]), self.expr(args[2])))
        if name == "str_to_str":
            return e.call(f(), e.tup(e.dstr(args[0]), self.expr(args[1])))
        if name == "fixed":
            return e.call(
                f(),
                e.tup(
                    e.dstr(args[0]),
                    self.exprs(args[1]),
                    e.call(self.lib("prims", args[2]), e.tup()),
                    self.enum("fn_opt", args[3]),
                ),
            )
        if name == "string":
            return e.call(f(), e.tup(e.dstr(args[0]), self.exprs(args[1]), self.enum("fn_opt", args[2])))
        if name in ("same_as_first", "greatest_least", "window_value", "date_add"):
            return e.call(f(), e.tup(e.dstr(args[0]), self.exprs(args[1])))
        if name in ("eq_field", "gt_field", "gte_field", "lt_field", "lte_field", "in_field", "field_param"):
            return e.call(self.lib("expr", name), e.tup(e.dstr(args[0]), self.fv(args[1], args[2])))
        raise ValueError(name)

    def frame(self, fr):
        e = self.e
        if fr is None:
            return e.opt_none(self.lib("expr", "window_frame_type"))
        ftype, start, end = fr
        bt = self.lib("expr", "frame_bound_type")
        return e.opt_some(
            self.lib("expr", "window_frame_type"),
            e.call(
                self.lib("expr", "window_frame"),
                e.tup(
                    self.enum("frame_type", ftype),
                    self.bound(start),
                    e.opt_none(bt) if end is None else e.opt_some(bt, self.bound(end)),
                ),
            ),
        )

    def window_spec_args(self, base, part, order, fr):
        return self.e.tup(self.opt_str(base), self.exprs(part), self.order_pairs(order), self.frame(fr))

    def query_expr(self, x):
        e, mb = self.e, self.mb
        kind = x[0]

        def ex(name, arg):
            return e.call(self.lib("expr", name), arg)

        if kind == "anyfloat":
            return ex("lit_any_float", mb.as_(e.n(x[1]), e.types_double()))
        if kind == "u64":
            return ex("lit_u64", self.long_(x[1] - (1 << 64) if x[1] >= 1 << 63 else x[1]))
        if kind == "datetime":
            return ex("lit_datetime", self.long_(x[1]))
        if kind == "field":
            return ex("e_field", self.fv(x[1], x[2]))
        if kind == "fref":
            return ex("e_field_ref", e.tup(e.dstr(x[1]), e.dstr(x[2])))
        if kind == "param":
            return ex("e_param", e.tup(e.dstr(x[1]), self.type_(x[2])))
        if kind == "plist":
            return ex("e_param_list", e.tup(e.dstr(x[1]), self.types(x[2])))
        if kind == "bin":
            return ex("e_bin_op", e.tup(self.expr(x[2]), self.enum("binop", x[1]), self.expr(x[3])))
        if kind == "chain":
            return ex("e_bin_op_chain", e.tup(self.enum("binop", x[1]), self.exprs(x[2])))
        if kind == "prefix":
            return ex("e_prefix_op", e.tup(self.enum("prefix_op", x[1]), self.expr(x[2])))
        if kind == "array":
            return ex("lit_array", self.exprs(x[1]))
        if kind == "paren":
            return ex("e_paren", self.expr(x[1]))
        if kind == "star":
            return ex("e_star", e.tup())
        if kind == "between":
            return ex("e_between", e.tup(self.expr(x[1]), self.bool_(x[2]), self.expr(x[3]), self.expr(x[4])))
        if kind == "like":
            return ex("e_like", e.tup(self.expr(x[1]), self.bool_(x[2]), self.expr(x[3]), self.opt_expr(x[4])))
        if kind == "case":
            et = self.lib("expr", "type")
            conds = e.list_new(e.tup(et, et), *[e.tup(self.expr(c), self.expr(r)) for c, r in x[2]])
            return ex("e_case", e.tup(self.opt_expr(x[1]), conds, self.opt_expr(x[3])))
        if kind == "cast":
            ut = mb.builtin("types", "uint")
            return ex(
                "e_cast", e.tup(self.expr(x[1]), self.type_(x[2]), e.list_new(ut, *[mb.as_(e.n(a), ut) for a in x[3]]))
            )
        if kind == "collate":
            return ex("e_collate", e.tup(self.expr(x[1]), e.dstr(x[2])))
        if kind in ("exists", "subsel"):
            return ex("e_exists" if kind == "exists" else "e_select", self.select_value(x[1]))
        if kind == "extract":
            return ex("e_extract", e.tup(e.dstr(x[1]), self.expr(x[2])))
        if kind == "interval":
            return ex("e_interval", e.tup(self.expr(x[1]), e.dstr(x[2])))
        if kind == "group_concat":
            _, distinct, args, orders, sep, limit = x
            return ex(
                "e_group_concat",
                e.tup(
                    self.bool_(distinct),
                    self.exprs(args),
                    self.order_pairs(orders),
                    self.opt_str(sep),
                    self.opt_expr(limit),
                ),
            )
        if kind == "trim":
            tt = self.lib("expr", "trim_where_type")
            w = e.opt_none(tt) if x[1] is None else e.opt_some(tt, self.enum("trim_where", x[1]))
            return ex("e_trim", e.tup(w, self.opt_expr(x[2]), self.expr(x[3])))
        if kind == "window":
            over = x[2]
            if over[0] == "named":
                ov = ex("window_over_named", e.dstr(over[1]))
            else:
                ov = ex("window_over_spec", self.window_spec_args(*over[1:]))
            return ex("e_window", e.tup(self.expr(x[1]), ov))
        if kind == "call":
            _, func, args, rt, distinct = x
            return ex(
                "e_call",
                e.tup(e.dstr(func), self.exprs(args), ex("compute_type_const", self.type_(rt)), self.bool_(distinct)),
            )
        if kind == "fn":
            return self.fn(x[1], x[2:])
        raise ValueError(x)

    # ---- statements

    def source(self, src, alias):
        e = self.e
        kind = src[0]
        if kind == "table":
            js = e.call(self.lib("source", "table"), e.v("t_" + src[1]))
        elif kind == "table_id":
            js = e.call(self.lib("source", "table_id"), e.dstr(src[1]))
        elif kind == "empty":
            js = e.call(self.lib("source", "empty"), e.tup())
        elif kind == "subsel":
            js = e.call(self.lib("source", "subsel"), self.select_value(src[1]))
        elif kind == "unnest":
            _, name, types, ordinality, cols = src
            js = e.call(
                self.lib("source", "unnest"),
                e.tup(e.dstr(name), self.types(types), self.bool_(ordinality), self.strs(cols)),
            )
        else:
            raise ValueError(src)
        return e.call(self.lib("source", "named"), e.tup(js, self.opt_str(alias)))

    def join_value(self, j):
        e = self.e
        jt, jsrc, jalias, cond = j
        ct = self.lib("join_condition", "type")
        if cond is None:
            c = e.opt_none(ct)
        elif cond[0] == "on":
            c = e.opt_some(ct, e.call(self.lib("join_condition", "on"), self.expr(cond[1])))
        elif cond[0] == "using":
            c = e.opt_some(ct, e.call(self.lib("join_condition", "using"), self.strs(cond[1])))
        else:
            c = e.opt_some(ct, e.call(self.lib("join_condition", "natural"), e.tup()))
        return e.call(
            self.lib("source", "join"),
            e.tup(e.call(self.lib("join_type", jt), e.tup()), self.source(jsrc, jalias), c),
        )

    def common_clauses(self, qv, cl):
        """returns, where, joins, group, having, order, limit, offset, distinct, junctions (select and select body)"""
        e = self.e
        stmts = self.returns(qv, cl.get("returns", []))
        if "where" in cl:
            stmts.append(e.call_m(qv, "where_", self.expr(cl["where"])))
        for j in cl.get("joins", []):
            stmts.append(e.call_m(qv, "join", self.join_value(j)))
        if "group" in cl:
            stmts.append(e.call_m(qv, "group", self.exprs(cl["group"])))
        if "having" in cl:
            stmts.append(e.call_m(qv, "having", self.expr(cl["having"])))
        for o, od in cl.get("order", []):
            stmts.append(e.call_m(qv, "order", e.tup(self.expr(o), self.enum("order", od))))
        if "limit" in cl:
            stmts.append(e.call_m(qv, "limit", self.expr(cl["limit"])))
        if "offset" in cl:
            stmts.append(e.call_m(qv, "offset", self.expr(cl["offset"])))
        if cl.get("distinct"):
            stmts.append(e.call_m(qv, "distinct", self.bool_(True)))
        for op, js in cl.get("junctions", []):
            stmts.append(
                e.call_m(
                    qv,
                    "junction",
                    e.call(
                        self.lib("junction", "new"), e.tup(e.call(self.lib("junction", op), e.tup()), self.body(js))
                    ),
                )
            )
        return stmts

    def select_value(self, spec):
        """A select object (a labeled block making it)."""
        e, mb = self.e, self.mb
        _, src, cl = spec
        q = self.fresh("q")
        if cl.get("new"):
            made = e.call(self.lib("select", "new"), e.v("t_" + src[1]))
        else:
            made = e.call(self.lib("select", "new_from"), self.source(src, cl.get("alias")))
        stmts = [e.let(q, made)]
        qv = e.v(q)
        stmts += self.common_clauses(qv, cl)
        if "fetch" in cl:
            qty, ties = cl["fetch"]
            stmts.append(
                e.call_m(qv, "fetch", e.call(self.lib("select", "fetch"), e.tup(self.opt_expr(qty), self.bool_(ties))))
            )
        if "lock" in cl:
            stmts.append(e.call_m(qv, "lock", e.call(self.lib("select", "lock", cl["lock"]), e.tup())))
        if "first" in cl:
            stmts.append(e.call_m(qv, "first", self.select_value(cl["first"])))
        for name, base, part, order, fr in cl.get("windows", []):
            stmts.append(
                e.call_m(
                    qv,
                    "window",
                    e.tup(
                        e.dstr(name),
                        e.call(self.lib("expr", "window_spec"), self.window_spec_args(base, part, order, fr)),
                    ),
                )
            )
        if "with_" in cl:
            ws, w = self.with_value(cl["with_"])
            stmts += ws
            stmts.append(e.call_m(qv, "with", w))
        lbl = self.fresh("sel")
        return mb.labeled(lbl, e.seq(*stmts, mb.return_to(lbl, qv)))

    def query(self, spec):
        """A query record."""
        e = self.e
        kind = spec[0]
        name = e.dstr("q")
        if kind == "update":
            return e.call(self.lib("update", "build_query"), e.tup(self.write_value(spec), name))
        rc = e.call(self.lib("res_count", spec[-1]), e.tup())
        cl = spec[2] if kind == "select" else spec[-2]
        v = self.select_value(spec[:3]) if kind == "select" else self.write_value(spec)
        if "res_name" in cl:
            return e.call(self.lib(kind, "build_query_named_res"), e.tup(v, name, rc, e.dstr(cl["res_name"])))
        return e.call(self.lib(kind, "build_query"), e.tup(v, name, rc))

    def write_value(self, spec):
        """An insert/update/delete object (a labeled block making it)."""
        e = self.e
        kind = spec[0]
        q = self.fresh("w")
        qv = e.v(q)
        stmts = []
        if kind in ("insert", "update"):
            _, t, values, cl = spec[:4]
            stmts.append(e.let(q, e.call(self.lib(kind, "new"), e.tup(e.v("t_" + t), self.set_values(t, values)))))
        elif kind == "delete":
            _, t, cl = spec[:3]
            stmts.append(e.let(q, e.call(self.lib("delete", "new"), e.v("t_" + t))))
        else:
            raise ValueError(spec)
        stmts += test_common.insert_sources(self, qv, t, cl)
        if cl.get("ignore"):
            stmts.append(e.call_m(qv, "ignore", e.tup()))
        if cl.get("replace"):
            stmts.append(e.call_m(qv, "replace", e.tup()))
        if "dku" in cl:
            stmts.append(e.call_m(qv, "on_duplicate_key_update", self.set_values(t, cl["dku"])))
        if "alias" in cl:
            stmts.append(e.call_m(qv, "alias", e.dstr(cl["alias"])))
        for j in cl.get("joins", []):
            stmts.append(e.call_m(qv, "join", self.join_value(j)))
        for tg in cl.get("targets", []):
            stmts.append(e.call_m(qv, "target", e.dstr(tg)))
        if "where" in cl:
            stmts.append(e.call_m(qv, "where_", self.expr(cl["where"])))
        for o, od in cl.get("order", []):
            stmts.append(e.call_m(qv, "order", e.tup(self.expr(o), self.enum("order", od))))
        if "limit" in cl:
            stmts.append(e.call_m(qv, "limit", self.expr(cl["limit"])))
        stmts += self.returns(qv, cl.get("returns", []))
        lbl = self.fresh("qry")
        return self.mb.labeled(lbl, e.seq(*stmts, self.mb.return_to(lbl, qv)))

    def query_case(self, name, ops, spec):
        e = self.e
        out = [self.log(e.dstr("== " + name))]
        out += self.version(ops, "v")
        out.append(e.let("qr", e.call(self.lib("build_query"), e.tup(e.v("v"), self.query(spec)))))

        def line(*xs):
            return self.log(e.cat(*xs))

        def td(t):
            return e.call(self.lib("type_debug"), t)

        part = e.match_of(
            e.v("pt"),
            "px",
            None,
            ("text", line(e.dstr("sql: "), e.v("px"))),
            (
                "arg",
                e.match_of(
                    e.v("px"),
                    "qa",
                    None,
                    ("single", line(e.dstr("sql arg: "), e.v("qa"))),
                    (
                        "list",
                        line(
                            e.dstr("sql list: "),
                            e.fld(e.v("qa"), "name"),
                            e.dstr(" "),
                            e.fld(e.v("qa"), "template"),
                            e.dstr(" "),
                            e.to_str(e.fld(e.v("qa"), "width")),
                        ),
                    ),
                    (
                        "table",
                        e.seq(
                            line(
                                e.dstr("sql table: "),
                                e.fld(e.v("qa"), "name"),
                                e.dstr(" "),
                                e.if_else(e.fld(e.v("qa"), "with_ordinality"), e.dstr("true"), e.dstr("false")),
                            ),
                            e.foreach(
                                e.fld(e.v("qa"), "templates"), "tq", line(e.dstr("sql table template: "), e.v("tq"))
                            ),
                            e.foreach(e.fld(e.v("qa"), "names"), "tn", line(e.dstr("sql table name: "), e.v("tn"))),
                        ),
                    ),
                ),
            ),
        )
        arg = e.if_else(
            e.fld(e.v("a"), "list"),
            e.seq(
                line(e.dstr("arg list: "), e.fld(e.v("a"), "name")),
                e.foreach(e.fld(e.v("a"), "types"), "at", line(e.dstr("arg list type: "), td(e.v("at")))),
            ),
            e.foreach(
                e.fld(e.v("a"), "types"),
                "at",
                line(e.dstr("arg: "), e.fld(e.v("a"), "name"), e.dstr(": "), td(e.v("at"))),
            ),
        )
        out.append(
            e.match_of(
                e.v("qr"),
                "r",
                None,
                (
                    "ok",
                    e.seq(
                        e.foreach(e.fld(e.v("r"), "parts"), "pt", part),
                        e.foreach(e.fld(e.v("r"), "args"), "a", arg),
                        e.foreach(
                            e.fld(e.v("r"), "returns"),
                            "c",
                            line(e.dstr("ret: "), e.fld(e.v("c"), "name"), e.dstr(": "), td(e.fld(e.v("c"), "type"))),
                        ),
                    ),
                ),
                ("err", e.foreach(e.v("r"), "er", self.log(e.cat(e.dstr("err: "), e.v("er"))))),
            )
        )
        return e.seq(*out)


def module(e):
    return test_common.module(e, Case(e), mariadb.FILE, spec)
