"""Spec-to-call helpers shared by the good-ormning-<dialect>-test.atz builders. Each is a method of the dialects' `Case`
(bound as a class attribute: `self` is the dialect's case, providing `e`, `mb` and the dialect-specific methods the
helpers use: `expr`, `source`, `select_value`, `write_value`, `frame_bound`, `field_mod`, `migration_version_log`,
`op_<kind>` for the version op kinds). The library module is bound as `S`; a table `t` as `t_<t>`, its field `f`
as `f_<t>_<f>`, a custom type `c` as `c_<c>`."""

from ..eco_mb import p


def tvar(t):
    return "t_" + t


def fvar(t, f):
    return "f_" + t + "_" + f


def lib(self, *keys):
    return self.e.fld(self.e.v("S"), *keys)


def log(self, x):
    return self.e.call(self.mb.log(), x)


def fv(self, t, f):
    return self.e.v(fvar(t, f))


def exprs(self, xs):
    return self.e.list_new(self.lib("expr", "type"), *[self.expr(x) for x in xs])


def opt_expr(self, x):
    e = self.e
    if x is None:
        return e.opt_none(self.lib("expr", "type"))
    return e.opt_some(self.lib("expr", "type"), self.expr(x))


def fields(self, t, names):
    return self.e.list_new(self.lib("field", "type"), *[self.fv(t, f) for f in names])


def fresh(self, stem):
    self.n = getattr(self, "n", 0) + 1
    return stem + str(self.n)


def type_(self, spec):
    e = self.e
    if spec[0].startswith("ct:"):
        t = e.fld(e.call(self.lib("custom_type", "field_type"), e.v("c_" + spec[0][3:])), "type")
    else:
        t = e.call(self.lib("types", spec[0]), e.tup())
    for mod in spec[1:]:
        t = e.call(self.lib("types", mod), t)
    return t


def set_values(self, t, values):
    """`(field, expr)` pairs; a value `(_, param, field)` is the crate's `set_field(param, field)`."""
    e = self.e
    ft = e.tup(self.lib("field", "type"), self.lib("expr", "type"))
    out = []
    for v in values:
        if len(v) == 3:
            out.append(e.call(self.lib("expr", "set_field"), e.tup(e.dstr(v[1]), self.fv(t, v[2]))))
        else:
            out.append(e.tup(self.fv(t, v[0]), self.expr(v[1])))
    return e.list_new(ft, *out)


def returns(self, q, rets):
    e = self.e
    out = []
    for r in rets:
        if r[0] == "field":
            out.append(e.call_m(q, "return_field", self.fv(r[1], r[2])))
        elif r[0] == "fields":
            out.append(
                e.call_m(q, "return_fields", e.list_new(self.lib("field", "type"), *[self.fv(r[1], f) for f in r[2]]))
            )
        elif r[0] == "expr":
            out.append(e.call_m(q, "return_", self.expr(r[1])))
        elif r[0] == "named":
            out.append(e.call_m(q, "return_named", e.tup(e.dstr(r[1]), self.expr(r[2]))))
        else:
            out.append(e.call_m(q, "return_", self.expr(r)))
    return out


def bound(self, b):
    """A window frame bound."""
    e = self.e
    if b[0] in ("preceding", "following"):
        return e.call(self.frame_bound(b[0]), self.expr(b[1]))
    return e.call(self.frame_bound(b[0]), e.tup())


def fn(self, name, args):
    """A call of a helpers.rs function (sqlite, pg)."""
    e = self.e

    def f():
        return self.lib("fns", name)

    if name in ("max", "min", "sum", "avg", "count", "count_distinct", "length", "abs", "as_utc"):
        return e.call(f(), self.expr(args[0]))
    if name in ("row_number", "rank", "dense_rank"):
        return e.call(f(), e.tup())
    if name in ("and", "or"):
        return e.call(self.lib("expr", name), self.exprs(args[0]))
    if name == "coalesce":
        return e.call(f(), self.exprs(args[0]))
    if name == "nullif":
        return e.call(f(), e.tup(self.expr(args[0]), self.expr(args[1])))
    if name == "str_to_str":
        return e.call(f(), e.tup(e.dstr(args[0]), self.expr(args[1])))
    if name == "fixed":
        return e.call(
            f(),
            e.tup(
                e.dstr(args[0]),
                self.exprs(args[1]),
                e.call(self.lib("prims", {"str": "string"}.get(args[2], args[2])), e.tup()),
                e.call(self.lib("fns", "opt", args[3]), e.tup()),
            ),
        )
    if name == "same_as_first":
        return e.call(f(), e.tup(e.dstr(args[0]), self.exprs(args[1])))
    if name in ("field_eq", "field_gt", "field_gte", "field_lt", "field_lte", "field_param"):
        return e.call(self.lib("expr", name), e.tup(e.dstr(args[0]), self.fv(args[1], args[2])))
    raise ValueError(name)


def select_body_value(self, spec):
    """A select body object (a labeled block making it), pg and mariadb."""
    e = self.e
    _, src, cl = spec
    q = self.fresh("sb")
    qv = e.v(q)
    if cl.get("new"):
        made = e.call(self.lib("select_body", "new"), e.v("t_" + src[1]))
    else:
        made = e.call(self.lib("select_body", "new_from"), self.source(src, cl.get("alias")))
    stmts = [e.let(q, made)]
    stmts += self.common_clauses(qv, cl)
    lbl = self.fresh("sbv")
    return self.mb.labeled(lbl, e.seq(*stmts, self.mb.return_to(lbl, qv)))


def body(self, spec):
    """A query body of a select, select body or statement spec."""
    e = self.e
    if spec[0] == "select_body":
        return e.call(self.lib("select_body", "body"), self.select_body_value(spec))
    if spec[0] in ("insert", "update", "delete"):
        return e.call(self.lib(spec[0], "body"), self.write_value(spec))
    return e.call(self.lib("select", "body"), self.select_value(spec))


def with_value(self, w):
    """The statements making the CTEs of `w` and the `with` value over them."""
    e = self.e
    rec, ctes = w
    stmts = []
    cte_vals = []
    for cid, cols, body in ctes:
        c = self.fresh("cte")
        stmts.append(e.let(c, e.call(self.lib("cte", "new"), e.tup(e.dstr(cid), self.body(body)))))
        for cname, ctype in cols:
            if ctype is None:
                stmts.append(e.call_m(e.v(c), "column_inferred", e.dstr(cname)))
            else:
                stmts.append(e.call_m(e.v(c), "column", e.tup(e.dstr(cname), self.type_(ctype))))
        cte_vals.append(e.v(c))
    w = e.call(
        self.lib("with"),
        e.tup(e.list_new(self.lib("cte", "type"), *cte_vals), self.mb.as_(e.b(rec), self.mb.types_bool())),
    )
    return stmts, w


def insert_sources(self, qv, t, cl):
    """The insert `qv`'s "rows" and "select" sources (into the table `t`)."""
    e = self.e
    stmts = []
    if "rows" in cl:
        cols, rows = cl["rows"]
        et = self.lib("expr", "type")
        stmts.append(
            e.call_m(
                qv,
                "source",
                e.call(
                    self.lib("insert_source", "rows"),
                    e.tup(self.fields(t, cols), e.list_new(e.list_type(et), *[self.exprs(r) for r in rows])),
                ),
            )
        )
    if "select" in cl:
        cols, s_ = cl["select"]
        stmts.append(
            e.call_m(
                qv,
                "source",
                e.call(self.lib("insert_source", "select"), e.tup(self.fields(t, cols), self.select_value(s_))),
            )
        )
    return stmts


def alias_sources(self, qv, cl, key):
    """The update/delete `qv`'s "alias" and its `key` ("from" or "using") sources."""
    e = self.e
    stmts = []
    if "alias" in cl:
        stmts.append(e.call_m(qv, "alias", e.dstr(cl["alias"])))
    for src, al in cl.get(key, []):
        stmts.append(e.call_m(qv, key, self.source(src, al)))
    return stmts


def insert_conflict(self, qv, t, cl):
    """The insert `qv`'s "conflict" clause (sqlite, pg): `do_update`, `do_nothing`, `do_nothing_on` or another
    field-less `insert_conflict` constructor."""
    e = self.e
    if "conflict" not in cl:
        return []
    c = cl["conflict"]
    if c[0] == "do_update":
        return [e.call_m(qv, "on_conflict_do_update", e.tup(self.fields(t, c[1]), self.set_values(t, c[2])))]
    if c[0] == "do_nothing":
        return [e.call_m(qv, "on_conflict_do_nothing", e.tup())]
    if c[0] == "do_nothing_on":
        return [e.call_m(qv, "on_conflict", e.call(self.lib("insert_conflict", "do_nothing_on"), self.fields(t, c[1])))]
    return [e.call_m(qv, "on_conflict", e.call(self.lib("insert_conflict", c[0]), e.tup()))]


# ---- versions and migrations


def version(self, ops, bind):
    """The statements making the version `bind` of the ops (each by the case's `op_<kind>(op, bind)`)."""
    e = self.e
    out = [e.let(bind, e.call(self.lib("version", "new"), e.tup()))]
    for op in ops:
        out += getattr(self, "op_" + op[0])(op, bind)
    out.append(e.call(self.lib("version", "build"), e.v(bind)))
    return out


def op_custom(self, op, bind):
    """`("custom", id, rust name, base[, renamed from])` (sqlite, pg)."""
    e = self.e
    cid, cname, base = op[1:4]
    out = [
        e.let(
            "c_" + cid,
            e.call(
                self.lib("version", "custom_type"),
                e.tup(e.v(bind), e.dstr(cid), e.dstr(cname), e.call(self.lib("types", base), e.tup())),
            ),
        )
    ]
    if len(op) > 4:
        out.append(e.call(self.lib("custom_type", "renamed_from"), e.tup(e.v("c_" + cid), e.dstr(op[4]))))
    return out


def op_table(self, op, bind):
    e = self.e
    out = [e.let(tvar(op[1]), e.call(self.lib("version", "table"), e.tup(e.v(bind), e.dstr(op[1]))))]
    if len(op) > 2:
        out.append(e.call(self.lib("table", "renamed_from"), e.tup(e.v(tvar(op[1])), e.dstr(op[2]))))
    return out


def op_field(self, op, bind):
    """`("field", table, name, (prim or "ct:<custom>", mods...))`: each mod but `("renamed", from)` applied by the
    case's `field_mod(field_type, mod)`."""
    e = self.e
    _, t, name, type_ = op
    if type_[0].startswith("ct:"):
        ft = e.call(self.lib("custom_type", "field_type"), e.v("c_" + type_[0][3:]))
    else:
        ft = e.call(self.lib("fields", type_[0]), e.tup())
    renamed = None
    for mod in type_[1:]:
        if mod[0] == "renamed":
            renamed = mod[1]
        else:
            ft = self.field_mod(ft, mod)
    out = [e.let(fvar(t, name), e.call(self.lib("table", "field"), e.tup(e.v(tvar(t)), e.dstr(name), ft)))]
    if renamed is not None:
        out.append(e.call(self.lib("field", "renamed_from"), e.tup(e.v(fvar(t, name)), e.dstr(renamed))))
    return out


def field_mod(self, ft, mod):
    """sqlite, pg: `"opt"` or `("fill", expr)`."""
    e = self.e
    if mod == "opt":
        return e.call(self.lib("fields", "opt"), ft)
    if mod[0] == "fill":
        return e.call(self.lib("fields", "migrate_fill"), e.tup(ft, self.expr(mod[1])))
    raise ValueError(mod)


def field_vars(self, t, names):
    """The list of the fields `names` of the table `t`."""
    return self.e.list_new(self.lib("field", "type"), *[self.e.v(fvar(t, f)) for f in names])


def renamed(self, kind, var, rf):
    """`<kind>.renamed_from(var, rf)` when `rf`."""
    e = self.e
    return [e.call(self.lib(kind, "renamed_from"), e.tup(e.v(var), e.dstr(rf)))] if rf else []


def table_fields_let(self, var, method, t, name, fields_, kind, rf):
    """`let var = table.<method>(t, name, fields)`, then `<kind>.renamed_from(var, rf)` when `rf`."""
    e = self.e
    fl = field_vars(self, t, fields_)
    return [
        e.let(var, e.call(self.lib("table", method), e.tup(e.v(tvar(t)), e.dstr(name), fl))),
        *renamed(self, kind, var, rf),
    ]


def op_index(self, op, bind):
    _, t, name, fields_, unique, rf = op
    return table_fields_let(self, "ix", "unique_index" if unique else "index", t, name, fields_, "index", rf)


def op_pk(self, op, bind):
    """`("pk", table, name, fields, renamed from)` (sqlite, pg)."""
    _, t, name, fields_, rf = op
    return table_fields_let(self, "c", "primary_key", t, name, fields_, "constraint", rf)


def fk_let(self, t, name, remote, pairs):
    """`let c = table.foreign_key(...)` of the `(local, remote)` field name pairs."""
    e = self.e
    ft = self.lib("field", "type")
    fl = e.list_new(e.tup(ft, ft), *[e.tup(e.v(fvar(t, a)), e.v(fvar(remote, b))) for a, b in pairs])
    return e.let("c", e.call(self.lib("table", "foreign_key"), e.tup(e.v(tvar(t)), e.dstr(name), fl)))


def op_fk(self, op, bind):
    """`("fk", table, name, remote table, field pairs, renamed from)` (sqlite, pg)."""
    _, t, name, remote, pairs, rf = op
    return [fk_let(self, t, name, remote, pairs), *renamed(self, "constraint", "c", rf)]


def migration_statement_logs(self, mv):
    """A log line per statement of the migrated version `mv` (the expr of the variable)."""
    e = self.e
    return e.foreach(
        e.fld(mv(), "statements"),
        "st",
        self.log(e.cat(e.dstr("v"), e.to_str(e.fld(mv(), "version")), e.dstr(": "), e.v("st"))),
    )


def migration(self, name, versions):
    """Migrate through the versions, logging each version's statements (`migration_version_log`) or the errors."""
    e = self.e
    out = [self.log(e.dstr("== " + name))]
    out.append(e.let("vs", e.list_new(e.tup(self.mb.types_long(), self.lib("version", "type")))))
    for i, ops in enumerate(versions):
        out.append(
            e.seq(
                *self.version(ops, "v"),
                e.push(e.v("vs"), e.tup(self.mb.as_(e.n(i), self.mb.types_long()), e.v("v"))),
            )
        )
    out.append(
        e.match_of(
            e.call(self.lib("migrate"), e.v("vs")),
            "r",
            None,
            ("ok", e.foreach(e.fld(e.v("r"), "versions"), "mv", self.migration_version_log(lambda: e.v("mv")))),
            ("err", e.foreach(e.v("r"), "er", self.log(e.cat(e.dstr("err: "), e.v("er"))))),
        )
    )
    return e.seq(*out)


def module(e, c, lib_file, spec):
    """The test module: the library as `S`, then the spec's migrations and queries on the case `c`."""
    top = [e.let("S", e.import_local("S", lib_file))]
    for name, versions in spec.migrations():
        top.append(c.migration(name, versions))
    for name, ops, q in spec.QUERIES:
        top.append(c.query_case(name, ops, q))
    return top


def macro_expr(self, x, base):
    """The query macro's forms the db cases (sqlite_db_spec.py, pg_db_spec.py) need beyond the dialect's `Case.expr`
    (`base`, rendering every other form): `("null", "any_null")` (the macro's `null`, of type AnyNull) and `("agg",
    call, cond or None, [(x, order)...])` (the function call `call` with the aggregate clauses `filter (where cond)`
    and the in-argument `order by`)."""
    if x == ("null", "any_null"):
        e, mb = self.e, self.mb
        simple = e.rec(
            p("custom", e.opt_none(mb.types_string())), p("type", e.call(self.lib("prims", "any_null"), e.tup()))
        )
        no = mb.as_(e.b(False), mb.types_bool())
        any_null = mb.as_(e.rec(p("arr", no), p("opt", no), p("type", simple)), self.lib("types", "type"))
        return e.call(self.lib("expr", "lit_null"), any_null)
    if x[0] == "agg":
        e, mb = self.e, self.mb
        _, call, filter_, order = x

        def c(k):
            return e.fld(e.v("call"), k)

        et = self.lib("expr", "type")
        order_by = e.list_new(
            self.lib("expr", "order_by_type"),
            *[
                mb.as_(
                    e.rec(p("expr", self.expr(o)), p("order", e.call(self.lib("order", od), e.tup()))),
                    self.lib("expr", "order_by_type"),
                )
                for o, od in order
            ],
        )
        changed = mb.as_(
            e.rec(
                *[p(k, c(k)) for k in ["func", "args", "compute_type", "distinct"]],
                p("filter", e.opt_none(et) if filter_ is None else e.opt_some(et, self.expr(filter_))),
                p("order_by", order_by),
            ),
            self.lib("expr", "call_type"),
        )
        return e.match_of(
            e.call_m0(self.expr(call), "view"),
            "call",
            e.mb.panic(e.dstr("aggregate clauses on a non-call")),
            ("call", e.call(self.lib("expr", "call"), changed)),
        )
    return base(self, x)
