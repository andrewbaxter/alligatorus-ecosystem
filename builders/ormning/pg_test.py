"""good-ormning-pg-test.atz: the pg_spec.py cases on good-ormning-pg.atz at compile time, logged in the oracle's
format; tests/ormning/good-ormning-pg-test.att compares the log with the crate's output."""

from ..eco_mb import p
from . import pg
from . import pg_spec as spec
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
    fn = test_common.fn
    select_body_value = test_common.select_body_value
    body = test_common.body
    with_value = test_common.with_value
    version = test_common.version
    op_custom = test_common.op_custom
    op_table = test_common.op_table
    op_field = test_common.op_field
    field_mod = test_common.field_mod
    op_index = test_common.op_index
    op_pk = test_common.op_pk
    op_fk = test_common.op_fk
    migration = test_common.migration
    migration_version_log = test_common.migration_statement_logs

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
            "auto": mb.types_long(),
            "f32": e.types_float(),
            "f64": e.types_double(),
        }
        if kind in nums:
            return ex("lit_" + kind, mb.as_(e.n(x[1]), nums[kind]))
        if kind == "anyint":
            return ex("lit_any_int", mb.as_(e.n(x[1]), mb.types_long()))
        if kind == "anyfloat":
            return ex("lit_any_float", mb.as_(e.n(x[1]), e.types_double()))
        if kind == "str":
            return ex("lit_string", e.dstr(x[1]))
        if kind == "null":
            return ex("lit_null", e.call(self.lib("types", x[1]), e.tup()))
        if kind == "bool":
            return ex("lit_bool", mb.as_(e.b(x[1]), mb.types_bool()))
        if kind == "bytes":
            ub = mb.builtin("types", "ubyte")
            return ex("lit_bytes", e.list_new(ub, *[mb.as_(e.n(b), ub) for b in x[1]]))
        if kind == "utc":
            return ex("lit_utctime", mb.as_(e.n(x[1]), mb.types_long()))
        if kind == "fixed":
            return ex(
                "lit_fixed_offset_time",
                e.call(
                    self.lib("expr", "fixed_offset"),
                    e.tup(mb.as_(e.n(x[1]), mb.types_long()), mb.as_(e.n(x[2]), mb.types_int())),
                ),
            )
        return self.query_expr(x)

    # ---- query expressions

    def frame_bound(self, kind):
        return self.lib("frame_bound", kind)

    def order_pairs(self, os):
        e = self.e
        et = self.lib("expr", "type")
        return e.list_new(
            e.tup(et, self.lib("order_type")),
            *[e.tup(self.expr(o), e.call(self.lib("order", od), e.tup())) for o, od in os],
        )

    def query_expr(self, x):
        e, mb = self.e, self.mb
        kind = x[0]

        def ex(name, arg):
            return e.call(self.lib("expr", name), arg)

        def boolv(b):
            return mb.as_(e.b(b), mb.types_bool())

        if kind == "field":
            return ex("field", self.fv(x[1], x[2]))
        if kind == "fref":
            return ex("field_ref", e.tup(e.dstr(x[1]), e.dstr(x[2])))
        if kind == "param":
            return ex("param", e.tup(e.dstr(x[1]), self.type_(x[2])))
        if kind == "bin":
            return ex("bin_op", e.tup(self.expr(x[2]), e.call(self.lib("binop", x[1]), e.tup()), self.expr(x[3])))
        if kind == "chain":
            return ex("bin_op_chain", e.tup(e.call(self.lib("binop", x[1]), e.tup()), self.exprs(x[2])))
        if kind == "prefix":
            return ex("prefix_op", e.tup(e.call(self.lib("prefix_op", x[1]), e.tup()), self.expr(x[2])))
        if kind == "array":
            return ex("lit_array", self.exprs(x[1]))
        if kind == "tuple":
            return ex("tuple", self.exprs(x[1]))
        if kind == "paren":
            return ex("paren", self.expr(x[1]))
        if kind == "between":
            return ex("between", e.tup(self.expr(x[1]), boolv(x[2]), self.expr(x[3]), self.expr(x[4])))
        if kind == "like":
            return ex("like", e.tup(self.expr(x[1]), self.expr(x[2]), self.opt_expr(x[3]), boolv(x[4])))
        if kind == "is_json":
            jt = self.lib("json_kind_type")
            kind_v = e.opt_none(jt) if x[3] is None else e.opt_some(jt, e.call(self.lib("json_kind", x[3]), e.tup()))
            uk = e.opt_none(mb.types_bool()) if x[4] is None else e.opt_some(mb.types_bool(), boolv(x[4]))
            return ex("is_json", e.tup(self.expr(x[1]), boolv(x[2]), kind_v, uk))
        if kind == "case":
            et = self.lib("expr", "type")
            conds = e.list_new(e.tup(et, et), *[e.tup(self.expr(c), self.expr(r)) for c, r in x[2]])
            return ex("case", e.tup(self.opt_expr(x[1]), conds, self.opt_expr(x[3])))
        if kind == "cast":
            return ex("cast", e.tup(self.expr(x[1]), self.type_(x[2])))
        if kind == "collate":
            return ex("collate", e.tup(self.expr(x[1]), e.dstr(x[2])))
        if kind in ("exists", "subsel"):
            return ex("exists" if kind == "exists" else "select", self.select_value(x[1]))
        if kind == "fn":
            return self.fn(x[1], x[2:])
        if kind == "call":
            _, func, args, rt, filt, distinct, orders = x
            obt = self.lib("expr", "order_by_type")
            call = mb.as_(
                e.rec(
                    p("func", e.dstr(func)),
                    p("args", self.exprs(args)),
                    p("compute_type", e.call(self.lib("fns", "compute_type_const"), self.type_(rt))),
                    p("filter", self.opt_expr(filt)),
                    p("distinct", boolv(distinct)),
                    p(
                        "order_by",
                        e.list_new(
                            obt,
                            *[
                                mb.as_(
                                    e.rec(p("expr", self.expr(o)), p("order", e.call(self.lib("order", od), e.tup()))),
                                    obt,
                                )
                                for o, od in orders
                            ],
                        ),
                    ),
                ),
                self.lib("expr", "call_type"),
            )
            return ex("call", call)
        if kind == "window":
            if x[4] is None:
                frame = e.opt_none(self.lib("window_frame_type"))
            else:
                ftype, start, end, excl = x[4]
                bt = self.lib("frame_bound_type")
                frame = e.opt_some(
                    self.lib("window_frame_type"),
                    e.call(
                        self.lib("expr", "window_frame"),
                        e.tup(
                            e.call(self.lib("frame_type", ftype), e.tup()),
                            self.bound(start),
                            e.opt_none(bt) if end is None else e.opt_some(bt, self.bound(end)),
                            (
                                e.opt_none(self.lib("frame_exclude_type"))
                                if excl is None
                                else e.opt_some(
                                    self.lib("frame_exclude_type"), e.call(self.lib("frame_exclude", excl), e.tup())
                                )
                            ),
                        ),
                    ),
                )
            return ex("window", e.tup(self.expr(x[1]), self.exprs(x[2]), self.order_pairs(x[3]), frame))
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
        elif kind in ("subsel", "lateral"):
            js = e.call(self.lib("source", kind), self.select_value(src[1]))
        elif kind == "func":
            _, name, args, ordinality, cols = src
            st = self.mb.types_string()
            js = e.call(
                self.lib("source", "func"),
                e.tup(
                    e.dstr(name),
                    self.exprs(args),
                    self.mb.as_(e.b(ordinality), self.mb.types_bool()),
                    e.list_new(st, *[e.dstr(c) for c in cols]),
                ),
            )
        else:
            raise ValueError(src)
        st = self.mb.types_string()
        al = e.opt_none(st) if alias is None else e.opt_some(st, e.dstr(alias))
        return e.call(self.lib("source", "named"), e.tup(js, al))

    def common_clauses(self, qv, cl):
        """returns, where, joins, group, having, order, limit, offset, distinct, junctions (select and select body)"""
        e = self.e
        stmts = self.returns(qv, cl.get("returns", []))
        if "where" in cl:
            stmts.append(e.call_m(qv, "where_", self.expr(cl["where"])))
        for jt, jsrc, jalias, on in cl.get("joins", []):
            stmts.append(
                e.call_m(
                    qv,
                    "join",
                    e.call(
                        self.lib("source", "join"),
                        e.tup(e.call(self.lib("join_type", jt), e.tup()), self.source(jsrc, jalias), self.opt_expr(on)),
                    ),
                )
            )
        if "group" in cl:
            stmts.append(e.call_m(qv, "group", self.exprs(cl["group"])))
        if "having" in cl:
            stmts.append(e.call_m(qv, "having", self.expr(cl["having"])))
        for o, od in cl.get("order", []):
            stmts.append(e.call_m(qv, "order", e.tup(self.expr(o), e.call(self.lib("order", od), e.tup()))))
        if "limit" in cl:
            stmts.append(e.call_m(qv, "limit", self.expr(cl["limit"])))
        if "offset" in cl:
            stmts.append(e.call_m(qv, "offset", self.expr(cl["offset"])))
        if cl.get("distinct"):
            stmts.append(e.call_m(qv, "distinct", self.mb.as_(e.b(True), self.mb.types_bool())))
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
        if "distinct_on" in cl:
            stmts.append(e.call_m(qv, "distinct_on", self.exprs(cl["distinct_on"])))
        if "fetch" in cl:
            qty, ties = cl["fetch"]
            stmts.append(
                e.call_m(
                    qv,
                    "fetch",
                    e.call(self.lib("select", "fetch"), e.tup(self.opt_expr(qty), mb.as_(e.b(ties), mb.types_bool()))),
                )
            )
        for strength, of, wait in cl.get("locks", []):
            stmts.append(
                e.call_m(
                    qv,
                    "lock",
                    e.call(
                        self.lib("select", "lock"),
                        e.tup(
                            e.call(self.lib("select", "lock_strength", strength), e.tup()),
                            e.list_new(mb.types_string(), *[e.dstr(o) for o in of]),
                            e.call(self.lib("select", "lock_wait", wait), e.tup()),
                        ),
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
        """A query record (a labeled block making it)."""
        e = self.e
        kind = spec[0]
        rc = e.call(self.lib("res_count", spec[-1]), e.tup())
        name = e.dstr("q")
        if kind == "select":
            return e.call(self.lib("select", "build_query"), e.tup(self.select_value(spec[:3]), name, rc))
        return e.call(self.lib(kind, "build_query"), e.tup(self.write_value(spec), name, rc))

    def write_value(self, spec):
        """An insert/update/delete object (a labeled block making it)."""
        e = self.e
        kind = spec[0]
        q = self.fresh("w")
        qv = e.v(q)
        stmts = []
        if kind == "insert":
            _, t, values, cl = spec[:4]
            stmts.append(e.let(q, e.call(self.lib("insert", "new"), e.tup(e.v("t_" + t), self.set_values(t, values)))))
            stmts += test_common.insert_sources(self, qv, t, cl)
            stmts += test_common.insert_conflict(self, qv, t, cl)
        elif kind == "update":
            _, t, values, cl = spec[:4]
            stmts.append(e.let(q, e.call(self.lib("update", "new"), e.tup(e.v("t_" + t), self.set_values(t, values)))))
            stmts += test_common.alias_sources(self, qv, cl, "from")
        elif kind == "delete":
            _, t, cl = spec[:3]
            stmts.append(e.let(q, e.call(self.lib("delete", "new"), e.v("t_" + t))))
            stmts += test_common.alias_sources(self, qv, cl, "using")
            if "with_" in cl:
                ws, w = self.with_value(cl["with_"])
                stmts += ws
                stmts.append(e.call_m(qv, "with", w))
        else:
            raise ValueError(spec)
        if "where" in cl:
            stmts.append(e.call_m(qv, "where_", self.expr(cl["where"])))
        stmts += self.returns(qv, cl.get("returns", []))
        lbl = self.fresh("qry")
        return self.mb.labeled(lbl, e.seq(*stmts, self.mb.return_to(lbl, qv)))

    def query_case(self, name, ops, spec):
        e = self.e
        out = [self.log(e.dstr("== " + name))]
        out += self.version(ops, "v")
        out.append(e.let("qr", e.call(self.lib("build_query"), e.tup(e.v("v"), self.query(spec)))))

        def typed(label, item):
            return self.log(
                e.cat(
                    e.dstr(label),
                    e.fld(e.v(item), "name"),
                    e.dstr(": "),
                    e.call(self.lib("type_debug"), e.fld(e.v(item), "type")),
                )
            )

        out.append(
            e.match_of(
                e.v("qr"),
                "r",
                None,
                (
                    "ok",
                    e.seq(
                        self.log(e.cat(e.dstr("sql: "), e.fld(e.v("r"), "sql"))),
                        e.foreach(e.fld(e.v("r"), "args"), "a", typed("arg: ", "a")),
                        e.foreach(e.fld(e.v("r"), "returns"), "c", typed("ret: ", "c")),
                    ),
                ),
                ("err", e.foreach(e.v("r"), "er", self.log(e.cat(e.dstr("err: "), e.v("er"))))),
            )
        )
        return e.seq(*out)


def module(e):
    return test_common.module(e, Case(e), pg.FILE, spec)
