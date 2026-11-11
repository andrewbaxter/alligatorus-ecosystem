"""good-ormning-sqlite-test.atz: the spec.py cases on good-ormning-sqlite.atz at compile time, logged in the oracle's
format; tests/ormning/good-ormning-sqlite-test.att compares the log with the crate's output."""

from ..eco_mb import p
from . import sqlite
from . import sqlite_spec as spec
from . import test_common

PRIM_FN = {"str": "str"}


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
    body = test_common.body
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

    def lit(self, kind, x):
        e, mb = self.e, self.mb
        prim = {
            "i16": mb.builtin("types", "short"),
            "i32": mb.types_int(),
            "i64": mb.types_long(),
            "u32": mb.builtin("types", "uint"),
            "auto": mb.types_long(),
            "anyint": mb.types_long(),
            "f32": e.types_float(),
            "f64": e.types_double(),
            "anyfloat": e.types_double(),
        }[kind]
        name = {"anyint": "lit_any_int", "anyfloat": "lit_any_float"}.get(kind, "lit_" + kind)
        return e.call(self.lib("expr", name), mb.as_(e.n(x), prim))

    def frame_bound(self, kind):
        return self.lib("frame_bound", kind)

    def op_rowid(self, op, bind):
        """`("rowid", table, sql name or None)`."""
        e = self.e
        _, t, sql = op
        arg = e.opt_some(self.mb.types_string(), e.dstr(sql)) if sql is not None else e.opt_none(self.mb.types_string())
        return [
            e.let(
                test_common.fvar(t, "rowid"),
                e.call(self.lib("table", "rowid_field"), e.tup(e.v(test_common.tvar(t)), arg)),
            )
        ]

    def expr(self, x):
        e, mb = self.e, self.mb
        kind = x[0]
        ex = lambda name, arg: e.call(self.lib("expr", name), arg)
        if kind in ("i16", "i32", "i64", "u32", "auto", "anyint", "f32", "f64", "anyfloat"):
            return self.lit(kind, x[1])
        if kind == "str":
            return ex("lit_string", e.dstr(x[1]))
        if kind == "utcs":
            return ex("lit_utctime_s", mb.as_(e.n(x[1]), mb.types_long()))
        if kind == "utcms":
            return ex("lit_utctime_ms", mb.as_(e.n(x[1]), mb.types_long()))
        if kind == "fot":
            return ex(
                "lit_fixed_offset_time",
                e.call(
                    self.lib("expr", "fixed_offset"),
                    e.tup(mb.as_(e.n(x[1]), mb.types_long()), mb.as_(e.n(x[2]), mb.types_int())),
                ),
            )
        if kind == "null":
            return ex("lit_null", e.call(self.lib("types", x[1]), e.tup()))
        if kind == "bool":
            return ex("lit_bool", mb.as_(e.b(x[1]), mb.types_bool()))
        if kind == "bytes":
            ub = mb.builtin("types", "ubyte")
            return ex("lit_bytes", e.list_new(ub, *[mb.as_(e.n(b), ub) for b in x[1]]))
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
        if kind == "paren":
            return ex("paren", self.expr(x[1]))
        if kind == "between":
            return ex(
                "between", e.tup(self.expr(x[1]), mb.as_(e.b(x[2]), mb.types_bool()), self.expr(x[3]), self.expr(x[4]))
            )
        if kind == "like":
            return ex(
                "like", e.tup(self.expr(x[1]), self.expr(x[2]), self.opt_expr(x[3]), mb.as_(e.b(x[4]), mb.types_bool()))
            )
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
        if kind == "window":
            et = self.lib("expr", "type")
            orders = e.list_new(
                e.tup(et, self.lib("order_type")),
                *[e.tup(self.expr(o), e.call(self.lib("order", od), e.tup())) for o, od in x[3]],
            )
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
            return ex("window", e.tup(self.expr(x[1]), self.exprs(x[2]), orders, frame))
        raise ValueError(x)

    # ---- statements: each returns (statements, value)

    def source(self, src, alias, hint=None):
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
        elif kind in ("rarray", "grarray"):
            js = e.call(
                self.lib("source", "func"),
                e.tup(
                    e.dstr("rarray" if kind == "rarray" else "__good_ormning_rarray"),
                    e.list_new(self.lib("expr", "type"), self.expr(("param", src[1], src[2]))),
                ),
            )
        elif kind == "func":
            js = e.call(self.lib("source", "func"), e.tup(e.dstr(src[1]), self.exprs(src[2])))
        elif kind == "nested":
            _, base, base_alias, joins = src
            js = e.call(
                self.lib("source", "nested"),
                e.tup(
                    self.source(base, base_alias),
                    e.list_new(
                        self.lib("source", "join_type"),
                        *[
                            e.call(
                                self.lib("source", "join"),
                                e.tup(
                                    e.call(self.lib("join_type", jt), e.tup()), self.source(js_, ja), self.opt_expr(on)
                                ),
                            )
                            for jt, js_, ja, on in joins
                        ],
                    ),
                ),
            )
        else:
            raise ValueError(src)
        st = self.mb.types_string()
        al = e.opt_none(st) if alias is None else e.opt_some(st, e.dstr(alias))
        ht = self.lib("index_hint_type")
        hint = e.opt_none(ht) if hint is None else e.opt_some(ht, self.hint(hint))
        return e.call(self.lib("source", "named"), e.tup(js, al, hint))

    def hint(self, h):
        e = self.e
        if h[0] == "indexed_by":
            return e.call(self.lib("index_hint", "indexed_by"), e.dstr(h[1]))
        return e.call(self.lib("index_hint", "not_indexed"), e.tup())

    def sb_source(self, src, alias):
        e = self.e
        if src[0] == "table":
            js = e.call(self.lib("source", "sb_table"), e.v("t_" + src[1]))
        elif src[0] == "table_id":
            js = e.call(self.lib("source", "sb_table_id"), e.dstr(src[1]))
        elif src[0] == "subsel":
            js = e.call(self.lib("source", "sb_subsel"), self.select_body_value(src[1]))
        else:
            raise ValueError(src)
        st = self.mb.types_string()
        al = e.opt_none(st) if alias is None else e.opt_some(st, e.dstr(alias))
        return e.call(self.lib("source", "sb_named"), e.tup(js, al))

    def select_body_value(self, spec):
        e = self.e
        _, src, cl = spec
        q = self.fresh("sb")
        qv = e.v(q)
        stmts = [e.let(q, e.call(self.lib("select_body", "new_from"), self.sb_source(src, cl.get("alias"))))]
        stmts += self.returns(qv, cl.get("returns", []))
        if "where" in cl:
            stmts.append(e.call_m(qv, "where_", self.expr(cl["where"])))
        for jt, jsrc, jalias, on in cl.get("joins", []):
            stmts.append(
                e.call_m(
                    qv,
                    "join",
                    e.call(
                        self.lib("source", "sb_join"),
                        e.tup(
                            e.call(self.lib("join_type", jt), e.tup()), self.sb_source(jsrc, jalias), self.opt_expr(on)
                        ),
                    ),
                )
            )
        if "group" in cl:
            stmts.append(e.call_m(qv, "group", self.exprs(cl["group"])))
        for o, od in cl.get("order", []):
            stmts.append(e.call_m(qv, "order", e.tup(self.expr(o), e.call(self.lib("order", od), e.tup()))))
        if "limit" in cl:
            stmts.append(e.call_m(qv, "limit", self.expr(cl["limit"])))
        if "offset" in cl:
            stmts.append(e.call_m(qv, "offset", self.expr(cl["offset"])))
        lbl = self.fresh("sbv")
        return self.mb.labeled(lbl, e.seq(*stmts, self.mb.return_to(lbl, qv)))

    def select_value(self, spec):
        """A select object (a labeled block making it)."""
        e = self.e
        _, src, cl = spec
        q = self.fresh("q")
        stmts = [e.let(q, e.call(self.lib("select", "new_from"), self.source(src, cl.get("alias"), cl.get("hint"))))]
        qv = e.v(q)
        stmts += self.returns(qv, cl.get("returns", []))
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
                        self.lib("junction", "new"),
                        e.tup(e.call(self.lib("junction", op), e.tup()), self.body(js)),
                    ),
                )
            )
        if "with" in cl:
            stmts += self.with_(qv, cl["with"])
        lbl = self.fresh("sel")
        return self.mb.labeled(lbl, e.seq(*stmts, self.mb.return_to(lbl, qv)))

    def with_(self, qv, w):
        """The statements setting the `with` clause `w` (`(recursive, [cte...])`) of the select or delete `qv`."""
        e = self.e
        rec, ctes = w
        stmts = []
        cte_vals = []
        for cid, cols, body, junctions in ctes:
            c = self.fresh("cte")
            stmts.append(e.let(c, e.call(self.lib("cte", "new"), e.tup(e.dstr(cid), self.body(body)))))
            for cname, ctype in cols:
                if ctype is None:
                    stmts.append(e.call_m(e.v(c), "column_inferred", e.dstr(cname)))
                else:
                    stmts.append(e.call_m(e.v(c), "column", e.tup(e.dstr(cname), self.type_(ctype))))
            for op, js in junctions:
                stmts.append(
                    e.call_m(
                        e.v(c),
                        "body_junction",
                        e.call(
                            self.lib("junction", "new"),
                            e.tup(e.call(self.lib("junction", op), e.tup()), self.body(js)),
                        ),
                    )
                )
            cte_vals.append(e.v(c))
        stmts.append(
            e.call_m(
                qv,
                "with",
                e.call(
                    self.lib("with"),
                    e.tup(e.list_new(self.lib("cte", "type"), *cte_vals), self.mb.as_(e.b(rec), self.mb.types_bool())),
                ),
            )
        )
        return stmts

    def query(self, spec):
        """A query record (a labeled block making it)."""
        e = self.e
        kind = spec[0]
        rc = e.call(self.lib("res_count", spec[-1]), e.tup())
        name = e.dstr("q")
        if kind == "select":
            return e.call(self.lib("select", "build_query"), e.tup(self.select_value(spec[:3]), name, rc))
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
            if "hint" in cl:
                stmts.append(e.call_m(qv, "index_hint", self.hint(cl["hint"])))
        elif kind == "delete":
            _, t, cl = spec[:3]
            stmts.append(e.let(q, e.call(self.lib("delete", "new"), e.v("t_" + t))))
            stmts += test_common.alias_sources(self, qv, cl, "using")
            if "with" in cl:
                stmts += self.with_(qv, cl["with"])
        else:
            raise ValueError(spec)
        if "where" in cl:
            stmts.append(e.call_m(qv, "where_", self.expr(cl["where"])))
        stmts += self.returns(qv, cl.get("returns", []))
        lbl = self.fresh("qry")
        return self.mb.labeled(
            lbl, e.seq(*stmts, self.mb.return_to(lbl, e.call(self.lib(kind, "build_query"), e.tup(qv, name, rc))))
        )

    def query_case(self, name, ops, spec):
        e = self.e
        out = [self.log(e.dstr("== " + name))]
        out += self.version(ops, "v")
        out.append(e.let("qr", e.call(self.lib("build_query"), e.tup(e.v("v"), self.query(spec)))))
        out.append(
            e.match_of(
                e.v("qr"),
                "r",
                None,
                (
                    "ok",
                    e.seq(
                        self.log(e.cat(e.dstr("sql: "), e.fld(e.v("r"), "sql"))),
                        e.foreach(
                            e.fld(e.v("r"), "args"),
                            "a",
                            self.log(
                                e.cat(
                                    e.dstr("arg: "),
                                    e.fld(e.v("a"), "name"),
                                    e.dstr(": "),
                                    e.call(self.lib("type_debug"), e.fld(e.v("a"), "type")),
                                )
                            ),
                        ),
                        e.foreach(
                            e.fld(e.v("r"), "returns"),
                            "c",
                            self.log(
                                e.cat(
                                    e.dstr("ret: "),
                                    e.fld(e.v("c"), "name"),
                                    e.dstr(": "),
                                    e.call(self.lib("type_debug"), e.fld(e.v("c"), "type")),
                                )
                            ),
                        ),
                    ),
                ),
                ("err", e.foreach(e.v("r"), "er", self.log(e.cat(e.dstr("err: "), e.v("er"))))),
            )
        )
        return e.seq(*out)


def module(e):
    return test_common.module(e, Case(e), sqlite.FILE, spec)
