"""good-ormning-sqlite-test.atz: the spec.py cases on good-ormning-sqlite.atz at compile time, logged in the oracle's
format; tests/ormning/good-ormning-sqlite-test.att compares the log with the crate's output."""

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

    def __init__(self, builder):
        self.builder = builder
        self.module_builder = builder.module_builder

    def lit(self, kind, x):
        builder, module_builder = self.builder, self.module_builder
        prim = {
            "i16": module_builder.builtin("types", "short"),
            "i32": module_builder.types_int(),
            "i64": module_builder.types_long(),
            "u32": module_builder.builtin("types", "uint"),
            "auto": module_builder.types_long(),
            "anyint": module_builder.types_long(),
            "f32": builder.types_float(),
            "f64": builder.types_double(),
            "anyfloat": builder.types_double(),
        }[kind]
        name = {"anyint": "lit_any_int", "anyfloat": "lit_any_float"}.get(kind, "lit_" + kind)
        return builder.call(self.lib("expr", name), module_builder.as_(builder.number(x), prim))

    def frame_bound(self, kind):
        return self.lib("frame_bound", kind)

    def op_rowid(self, op, bind):
        """`("rowid", table, sql name or None)`."""
        builder = self.builder
        _, t, sql = op
        arg = (
            builder.option_some(self.module_builder.types_string(), builder.string_constant(sql))
            if sql is not None
            else builder.option_none(self.module_builder.types_string())
        )
        return [
            builder.let(
                test_common.fvar(t, "rowid"),
                builder.call(self.lib("table", "rowid_field"), builder.tuple(builder.use(test_common.tvar(t)), arg)),
            )
        ]

    def expr(self, x):
        builder, module_builder = self.builder, self.module_builder
        kind = x[0]

        def ex(name, arg):
            return builder.call(self.lib("expr", name), arg)

        if kind in ("i16", "i32", "i64", "u32", "auto", "anyint", "f32", "f64", "anyfloat"):
            return self.lit(kind, x[1])
        if kind == "str":
            return ex("lit_string", builder.string_constant(x[1]))
        if kind == "utcs":
            return ex("lit_utctime_s", module_builder.as_(builder.number(x[1]), module_builder.types_long()))
        if kind == "utcms":
            return ex("lit_utctime_ms", module_builder.as_(builder.number(x[1]), module_builder.types_long()))
        if kind == "fot":
            return ex(
                "lit_fixed_offset_time",
                builder.call(
                    self.lib("expr", "fixed_offset"),
                    builder.tuple(
                        module_builder.as_(builder.number(x[1]), module_builder.types_long()),
                        module_builder.as_(builder.number(x[2]), module_builder.types_int()),
                    ),
                ),
            )
        if kind == "null":
            return ex("lit_null", builder.call(self.lib("types", x[1]), builder.tuple()))
        if kind == "bool":
            return ex("lit_bool", module_builder.as_(builder.boolean(x[1]), module_builder.types_bool()))
        if kind == "bytes":
            ub = module_builder.builtin("types", "ubyte")
            return ex("lit_bytes", builder.list_new(ub, *[module_builder.as_(builder.number(b), ub) for b in x[1]]))
        if kind == "field":
            return ex("field", self.fv(x[1], x[2]))
        if kind == "fref":
            return ex("field_ref", builder.tuple(builder.string_constant(x[1]), builder.string_constant(x[2])))
        if kind == "param":
            return ex("param", builder.tuple(builder.string_constant(x[1]), self.type_(x[2])))
        if kind == "bin":
            return ex(
                "bin_op",
                builder.tuple(self.expr(x[2]), builder.call(self.lib("binop", x[1]), builder.tuple()), self.expr(x[3])),
            )
        if kind == "chain":
            return ex(
                "bin_op_chain", builder.tuple(builder.call(self.lib("binop", x[1]), builder.tuple()), self.exprs(x[2]))
            )
        if kind == "prefix":
            return ex(
                "prefix_op", builder.tuple(builder.call(self.lib("prefix_op", x[1]), builder.tuple()), self.expr(x[2]))
            )
        if kind == "array":
            return ex("lit_array", self.exprs(x[1]))
        if kind == "paren":
            return ex("paren", self.expr(x[1]))
        if kind == "between":
            return ex(
                "between",
                builder.tuple(
                    self.expr(x[1]),
                    module_builder.as_(builder.boolean(x[2]), module_builder.types_bool()),
                    self.expr(x[3]),
                    self.expr(x[4]),
                ),
            )
        if kind == "like":
            return ex(
                "like",
                builder.tuple(
                    self.expr(x[1]),
                    self.expr(x[2]),
                    self.opt_expr(x[3]),
                    module_builder.as_(builder.boolean(x[4]), module_builder.types_bool()),
                ),
            )
        if kind == "case":
            et = self.lib("expr", "type")
            conds = builder.list_new(
                builder.tuple(et, et), *[builder.tuple(self.expr(c), self.expr(r)) for c, r in x[2]]
            )
            return ex("case", builder.tuple(self.opt_expr(x[1]), conds, self.opt_expr(x[3])))
        if kind == "cast":
            return ex("cast", builder.tuple(self.expr(x[1]), self.type_(x[2])))
        if kind == "collate":
            return ex("collate", builder.tuple(self.expr(x[1]), builder.string_constant(x[2])))
        if kind in ("exists", "subsel"):
            return ex("exists" if kind == "exists" else "select", self.select_value(x[1]))
        if kind == "fn":
            return self.fn(x[1], x[2:])
        if kind == "window":
            et = self.lib("expr", "type")
            orders = builder.list_new(
                builder.tuple(et, self.lib("order_type")),
                *[builder.tuple(self.expr(o), builder.call(self.lib("order", od), builder.tuple())) for o, od in x[3]],
            )
            if x[4] is None:
                frame = builder.option_none(self.lib("window_frame_type"))
            else:
                ftype, start, end, excl = x[4]
                bt = self.lib("frame_bound_type")
                frame = builder.option_some(
                    self.lib("window_frame_type"),
                    builder.call(
                        self.lib("expr", "window_frame"),
                        builder.tuple(
                            builder.call(self.lib("frame_type", ftype), builder.tuple()),
                            self.bound(start),
                            builder.option_none(bt) if end is None else builder.option_some(bt, self.bound(end)),
                            (
                                builder.option_none(self.lib("frame_exclude_type"))
                                if excl is None
                                else builder.option_some(
                                    self.lib("frame_exclude_type"),
                                    builder.call(self.lib("frame_exclude", excl), builder.tuple()),
                                )
                            ),
                        ),
                    ),
                )
            return ex("window", builder.tuple(self.expr(x[1]), self.exprs(x[2]), orders, frame))
        raise ValueError(x)

    # ---- statements: each returns (statements, value)

    def source(self, src, alias, hint=None):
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
        elif kind in ("rarray", "grarray"):
            js = builder.call(
                self.lib("source", "func"),
                builder.tuple(
                    builder.string_constant("rarray" if kind == "rarray" else "__good_ormning_rarray"),
                    builder.list_new(self.lib("expr", "type"), self.expr(("param", src[1], src[2]))),
                ),
            )
        elif kind == "func":
            js = builder.call(
                self.lib("source", "func"), builder.tuple(builder.string_constant(src[1]), self.exprs(src[2]))
            )
        elif kind == "nested":
            _, base, base_alias, joins = src
            js = builder.call(
                self.lib("source", "nested"),
                builder.tuple(
                    self.source(base, base_alias),
                    builder.list_new(
                        self.lib("source", "join_type"),
                        *[
                            builder.call(
                                self.lib("source", "join"),
                                builder.tuple(
                                    builder.call(self.lib("join_type", jt), builder.tuple()),
                                    self.source(js_, ja),
                                    self.opt_expr(on),
                                ),
                            )
                            for jt, js_, ja, on in joins
                        ],
                    ),
                ),
            )
        else:
            raise ValueError(src)
        st = self.module_builder.types_string()
        al = builder.option_none(st) if alias is None else builder.option_some(st, builder.string_constant(alias))
        ht = self.lib("index_hint_type")
        hint = builder.option_none(ht) if hint is None else builder.option_some(ht, self.hint(hint))
        return builder.call(self.lib("source", "named"), builder.tuple(js, al, hint))

    def hint(self, h):
        builder = self.builder
        if h[0] == "indexed_by":
            return builder.call(self.lib("index_hint", "indexed_by"), builder.string_constant(h[1]))
        return builder.call(self.lib("index_hint", "not_indexed"), builder.tuple())

    def sb_source(self, src, alias):
        builder = self.builder
        if src[0] == "table":
            js = builder.call(self.lib("source", "sb_table"), builder.use("t_" + src[1]))
        elif src[0] == "table_id":
            js = builder.call(self.lib("source", "sb_table_id"), builder.string_constant(src[1]))
        elif src[0] == "subsel":
            js = builder.call(self.lib("source", "sb_subsel"), self.select_body_value(src[1]))
        else:
            raise ValueError(src)
        st = self.module_builder.types_string()
        al = builder.option_none(st) if alias is None else builder.option_some(st, builder.string_constant(alias))
        return builder.call(self.lib("source", "sb_named"), builder.tuple(js, al))

    def select_body_value(self, spec):
        builder = self.builder
        _, src, cl = spec
        q = self.fresh("sb")
        qv = builder.use(q)
        stmts = [
            builder.let(q, builder.call(self.lib("select_body", "new_from"), self.sb_source(src, cl.get("alias"))))
        ]
        stmts += self.returns(qv, cl.get("returns", []))
        if "where" in cl:
            stmts.append(builder.call_method(qv, "where_", self.expr(cl["where"])))
        for jt, jsrc, jalias, on in cl.get("joins", []):
            stmts.append(
                builder.call_method(
                    qv,
                    "join",
                    builder.call(
                        self.lib("source", "sb_join"),
                        builder.tuple(
                            builder.call(self.lib("join_type", jt), builder.tuple()),
                            self.sb_source(jsrc, jalias),
                            self.opt_expr(on),
                        ),
                    ),
                )
            )
        if "group" in cl:
            stmts.append(builder.call_method(qv, "group", self.exprs(cl["group"])))
        for o, od in cl.get("order", []):
            stmts.append(
                builder.call_method(
                    qv, "order", builder.tuple(self.expr(o), builder.call(self.lib("order", od), builder.tuple()))
                )
            )
        if "limit" in cl:
            stmts.append(builder.call_method(qv, "limit", self.expr(cl["limit"])))
        if "offset" in cl:
            stmts.append(builder.call_method(qv, "offset", self.expr(cl["offset"])))
        lbl = self.fresh("sbv")
        return self.module_builder.labeled(lbl, builder.sequence(*stmts, self.module_builder.return_to(lbl, qv)))

    def select_value(self, spec):
        """A select object (a labeled block making it)."""
        builder = self.builder
        _, src, cl = spec
        q = self.fresh("q")
        stmts = [
            builder.let(
                q, builder.call(self.lib("select", "new_from"), self.source(src, cl.get("alias"), cl.get("hint")))
            )
        ]
        qv = builder.use(q)
        stmts += self.returns(qv, cl.get("returns", []))
        if "where" in cl:
            stmts.append(builder.call_method(qv, "where_", self.expr(cl["where"])))
        for jt, jsrc, jalias, on in cl.get("joins", []):
            stmts.append(
                builder.call_method(
                    qv,
                    "join",
                    builder.call(
                        self.lib("source", "join"),
                        builder.tuple(
                            builder.call(self.lib("join_type", jt), builder.tuple()),
                            self.source(jsrc, jalias),
                            self.opt_expr(on),
                        ),
                    ),
                )
            )
        if "group" in cl:
            stmts.append(builder.call_method(qv, "group", self.exprs(cl["group"])))
        if "having" in cl:
            stmts.append(builder.call_method(qv, "having", self.expr(cl["having"])))
        for o, od in cl.get("order", []):
            stmts.append(
                builder.call_method(
                    qv, "order", builder.tuple(self.expr(o), builder.call(self.lib("order", od), builder.tuple()))
                )
            )
        if "limit" in cl:
            stmts.append(builder.call_method(qv, "limit", self.expr(cl["limit"])))
        if "offset" in cl:
            stmts.append(builder.call_method(qv, "offset", self.expr(cl["offset"])))
        if cl.get("distinct"):
            stmts.append(
                builder.call_method(
                    qv, "distinct", self.module_builder.as_(builder.boolean(True), self.module_builder.types_bool())
                )
            )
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
        if "with" in cl:
            stmts += self.with_(qv, cl["with"])
        lbl = self.fresh("sel")
        return self.module_builder.labeled(lbl, builder.sequence(*stmts, self.module_builder.return_to(lbl, qv)))

    def with_(self, qv, w):
        """The statements setting the `with` clause `w` (`(recursive, [cte...])`) of the select or delete `qv`."""
        builder = self.builder
        rec, ctes = w
        stmts = []
        cte_vals = []
        for cid, cols, body, junctions in ctes:
            c = self.fresh("cte")
            stmts.append(
                builder.let(
                    c,
                    builder.call(self.lib("cte", "new"), builder.tuple(builder.string_constant(cid), self.body(body))),
                )
            )
            for cname, ctype in cols:
                if ctype is None:
                    stmts.append(builder.call_method(builder.use(c), "column_inferred", builder.string_constant(cname)))
                else:
                    stmts.append(
                        builder.call_method(
                            builder.use(c), "column", builder.tuple(builder.string_constant(cname), self.type_(ctype))
                        )
                    )
            for op, js in junctions:
                stmts.append(
                    builder.call_method(
                        builder.use(c),
                        "body_junction",
                        builder.call(
                            self.lib("junction", "new"),
                            builder.tuple(builder.call(self.lib("junction", op), builder.tuple()), self.body(js)),
                        ),
                    )
                )
            cte_vals.append(builder.use(c))
        stmts.append(
            builder.call_method(
                qv,
                "with",
                builder.call(
                    self.lib("with"),
                    builder.tuple(
                        builder.list_new(self.lib("cte", "type"), *cte_vals),
                        self.module_builder.as_(builder.boolean(rec), self.module_builder.types_bool()),
                    ),
                ),
            )
        )
        return stmts

    def query(self, spec):
        """A query record (a labeled block making it)."""
        builder = self.builder
        kind = spec[0]
        rc = builder.call(self.lib("res_count", spec[-1]), builder.tuple())
        name = builder.string_constant("q")
        if kind == "select":
            return builder.call(self.lib("select", "build_query"), builder.tuple(self.select_value(spec[:3]), name, rc))
        q = self.fresh("w")
        qv = builder.use(q)
        stmts = []
        if kind == "insert":
            _, t, values, cl = spec[:4]
            stmts.append(
                builder.let(
                    q,
                    builder.call(
                        self.lib("insert", "new"), builder.tuple(builder.use("t_" + t), self.set_values(t, values))
                    ),
                )
            )
            stmts += test_common.insert_sources(self, qv, t, cl)
            stmts += test_common.insert_conflict(self, qv, t, cl)
        elif kind == "update":
            _, t, values, cl = spec[:4]
            stmts.append(
                builder.let(
                    q,
                    builder.call(
                        self.lib("update", "new"), builder.tuple(builder.use("t_" + t), self.set_values(t, values))
                    ),
                )
            )
            stmts += test_common.alias_sources(self, qv, cl, "from")
            if "hint" in cl:
                stmts.append(builder.call_method(qv, "index_hint", self.hint(cl["hint"])))
        elif kind == "delete":
            _, t, cl = spec[:3]
            stmts.append(builder.let(q, builder.call(self.lib("delete", "new"), builder.use("t_" + t))))
            stmts += test_common.alias_sources(self, qv, cl, "using")
            if "with" in cl:
                stmts += self.with_(qv, cl["with"])
        else:
            raise ValueError(spec)
        if "where" in cl:
            stmts.append(builder.call_method(qv, "where_", self.expr(cl["where"])))
        stmts += self.returns(qv, cl.get("returns", []))
        lbl = self.fresh("qry")
        return self.module_builder.labeled(
            lbl,
            builder.sequence(
                *stmts,
                self.module_builder.return_to(
                    lbl, builder.call(self.lib(kind, "build_query"), builder.tuple(qv, name, rc))
                ),
            ),
        )

    def query_case(self, name, ops, spec):
        builder = self.builder
        out = [self.log(builder.string_constant("== " + name))]
        out += self.version(ops, "v")
        out.append(
            builder.let("qr", builder.call(self.lib("build_query"), builder.tuple(builder.use("v"), self.query(spec))))
        )
        out.append(
            builder.match_of(
                builder.use("qr"),
                "r",
                None,
                (
                    "ok",
                    builder.sequence(
                        self.log(
                            builder.concatenate(
                                builder.string_constant("sql: "), builder.field(builder.use("r"), "sql")
                            )
                        ),
                        builder.foreach(
                            builder.field(builder.use("r"), "args"),
                            "a",
                            self.log(
                                builder.concatenate(
                                    builder.string_constant("arg: "),
                                    builder.field(builder.use("a"), "name"),
                                    builder.string_constant(": "),
                                    builder.call(self.lib("type_debug"), builder.field(builder.use("a"), "type")),
                                )
                            ),
                        ),
                        builder.foreach(
                            builder.field(builder.use("r"), "returns"),
                            "c",
                            self.log(
                                builder.concatenate(
                                    builder.string_constant("ret: "),
                                    builder.field(builder.use("c"), "name"),
                                    builder.string_constant(": "),
                                    builder.call(self.lib("type_debug"), builder.field(builder.use("c"), "type")),
                                )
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
    return test_common.module(builder, Case(builder), sqlite.FILE, spec)
