"""Spec-to-call helpers shared by the good-ormning-<dialect>-test.atz builders. Each is a method of the dialects' `Case`
(bound as a class attribute: `self` is the dialect's case, providing `e`, `mb` and the dialect-specific methods the
helpers use: `expr`, `source`, `select_value`, `write_value`, `frame_bound`, `field_mod`, `migration_version_log`,
`op_<kind>` for the version op kinds). The library module is bound as `S`; a table `t` as `t_<t>`, its field `f`
as `f_<t>_<f>`, a custom type `c` as `c_<c>`."""


def tvar(t):
    return "t_" + t


def fvar(t, f):
    return "f_" + t + "_" + f


def lib(self, *keys):
    return self.builder.field(self.builder.use("S"), *keys)


def log(self, x):
    return self.builder.call(self.module_builder.log(), x)


def fv(self, t, f):
    return self.builder.use(fvar(t, f))


def exprs(self, xs):
    return self.builder.list_new(self.lib("expr", "type"), *[self.expr(x) for x in xs])


def opt_expr(self, x):
    builder = self.builder
    if x is None:
        return builder.option_none(self.lib("expr", "type"))
    return builder.option_some(self.lib("expr", "type"), self.expr(x))


def fields(self, t, names):
    return self.builder.list_new(self.lib("field", "type"), *[self.fv(t, f) for f in names])


def fresh(self, stem):
    self.n = getattr(self, "n", 0) + 1
    return stem + str(self.n)


def type_(self, spec):
    builder = self.builder
    if spec[0].startswith("ct:"):
        t = builder.field(builder.call(self.lib("custom_type", "field_type"), builder.use("c_" + spec[0][3:])), "type")
    else:
        t = builder.call(self.lib("types", spec[0]), builder.tuple())
    for mod in spec[1:]:
        t = builder.call(self.lib("types", mod), t)
    return t


def set_values(self, t, values):
    """`(field, expr)` pairs; a value `(_, param, field)` is the crate's `set_field(param, field)`."""
    builder = self.builder
    ft = builder.tuple(self.lib("field", "type"), self.lib("expr", "type"))
    out = []
    for v in values:
        if len(v) == 3:
            out.append(
                builder.call(
                    self.lib("expr", "set_field"), builder.tuple(builder.string_constant(v[1]), self.fv(t, v[2]))
                )
            )
        else:
            out.append(builder.tuple(self.fv(t, v[0]), self.expr(v[1])))
    return builder.list_new(ft, *out)


def returns(self, q, rets):
    builder = self.builder
    out = []
    for r in rets:
        if r[0] == "field":
            out.append(builder.call_method(q, "return_field", self.fv(r[1], r[2])))
        elif r[0] == "fields":
            out.append(
                builder.call_method(
                    q, "return_fields", builder.list_new(self.lib("field", "type"), *[self.fv(r[1], f) for f in r[2]])
                )
            )
        elif r[0] == "expr":
            out.append(builder.call_method(q, "return_", self.expr(r[1])))
        elif r[0] == "named":
            out.append(
                builder.call_method(q, "return_named", builder.tuple(builder.string_constant(r[1]), self.expr(r[2])))
            )
        else:
            out.append(builder.call_method(q, "return_", self.expr(r)))
    return out


def bound(self, b):
    """A window frame bound."""
    builder = self.builder
    if b[0] in ("preceding", "following"):
        return builder.call(self.frame_bound(b[0]), self.expr(b[1]))
    return builder.call(self.frame_bound(b[0]), builder.tuple())


def fn(self, name, args):
    """A call of a helpers.rs function (sqlite, pg)."""
    builder = self.builder

    def f():
        return self.lib("fns", name)

    if name in ("max", "min", "sum", "avg", "count", "count_distinct", "length", "abs", "as_utc"):
        return builder.call(f(), self.expr(args[0]))
    if name in ("row_number", "rank", "dense_rank"):
        return builder.call(f(), builder.tuple())
    if name in ("and", "or"):
        return builder.call(self.lib("expr", name), self.exprs(args[0]))
    if name == "coalesce":
        return builder.call(f(), self.exprs(args[0]))
    if name == "nullif":
        return builder.call(f(), builder.tuple(self.expr(args[0]), self.expr(args[1])))
    if name == "str_to_str":
        return builder.call(f(), builder.tuple(builder.string_constant(args[0]), self.expr(args[1])))
    if name == "fixed":
        return builder.call(
            f(),
            builder.tuple(
                builder.string_constant(args[0]),
                self.exprs(args[1]),
                builder.call(self.lib("prims", {"str": "string"}.get(args[2], args[2])), builder.tuple()),
                builder.call(self.lib("fns", "opt", args[3]), builder.tuple()),
            ),
        )
    if name == "same_as_first":
        return builder.call(f(), builder.tuple(builder.string_constant(args[0]), self.exprs(args[1])))
    if name in ("field_eq", "field_gt", "field_gte", "field_lt", "field_lte", "field_param"):
        return builder.call(
            self.lib("expr", name), builder.tuple(builder.string_constant(args[0]), self.fv(args[1], args[2]))
        )
    raise ValueError(name)


def select_body_value(self, spec):
    """A select body object (a labeled block making it), pg and mariadb."""
    builder = self.builder
    _, src, cl = spec
    q = self.fresh("sb")
    qv = builder.use(q)
    if cl.get("new"):
        made = builder.call(self.lib("select_body", "new"), builder.use("t_" + src[1]))
    else:
        made = builder.call(self.lib("select_body", "new_from"), self.source(src, cl.get("alias")))
    stmts = [builder.let(q, made)]
    stmts += self.common_clauses(qv, cl)
    lbl = self.fresh("sbv")
    return self.module_builder.labeled(lbl, builder.sequence(*stmts, self.module_builder.return_to(lbl, qv)))


def body(self, spec):
    """A query body of a select, select body or statement spec."""
    builder = self.builder
    if spec[0] == "select_body":
        return builder.call(self.lib("select_body", "body"), self.select_body_value(spec))
    if spec[0] in ("insert", "update", "delete"):
        return builder.call(self.lib(spec[0], "body"), self.write_value(spec))
    return builder.call(self.lib("select", "body"), self.select_value(spec))


def with_value(self, w):
    """The statements making the CTEs of `w` and the `with` value over them."""
    builder = self.builder
    rec, ctes = w
    stmts = []
    cte_vals = []
    for cid, cols, body in ctes:
        c = self.fresh("cte")
        stmts.append(
            builder.let(
                c, builder.call(self.lib("cte", "new"), builder.tuple(builder.string_constant(cid), self.body(body)))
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
        cte_vals.append(builder.use(c))
    w = builder.call(
        self.lib("with"),
        builder.tuple(
            builder.list_new(self.lib("cte", "type"), *cte_vals),
            self.module_builder.as_(builder.boolean(rec), self.module_builder.types_bool()),
        ),
    )
    return stmts, w


def insert_sources(self, qv, t, cl):
    """The insert `qv`'s "rows" and "select" sources (into the table `t`)."""
    builder = self.builder
    stmts = []
    if "rows" in cl:
        cols, rows = cl["rows"]
        et = self.lib("expr", "type")
        stmts.append(
            builder.call_method(
                qv,
                "source",
                builder.call(
                    self.lib("insert_source", "rows"),
                    builder.tuple(
                        self.fields(t, cols), builder.list_new(builder.list_type(et), *[self.exprs(r) for r in rows])
                    ),
                ),
            )
        )
    if "select" in cl:
        cols, s_ = cl["select"]
        stmts.append(
            builder.call_method(
                qv,
                "source",
                builder.call(
                    self.lib("insert_source", "select"), builder.tuple(self.fields(t, cols), self.select_value(s_))
                ),
            )
        )
    return stmts


def alias_sources(self, qv, cl, key):
    """The update/delete `qv`'s "alias" and its `key` ("from" or "using") sources."""
    builder = self.builder
    stmts = []
    if "alias" in cl:
        stmts.append(builder.call_method(qv, "alias", builder.string_constant(cl["alias"])))
    for src, al in cl.get(key, []):
        stmts.append(builder.call_method(qv, key, self.source(src, al)))
    return stmts


def insert_conflict(self, qv, t, cl):
    """The insert `qv`'s "conflict" clause (sqlite, pg): `do_update`, `do_nothing`, `do_nothing_on` or another
    field-less `insert_conflict` constructor."""
    builder = self.builder
    if "conflict" not in cl:
        return []
    c = cl["conflict"]
    if c[0] == "do_update":
        return [
            builder.call_method(
                qv, "on_conflict_do_update", builder.tuple(self.fields(t, c[1]), self.set_values(t, c[2]))
            )
        ]
    if c[0] == "do_nothing":
        return [builder.call_method(qv, "on_conflict_do_nothing", builder.tuple())]
    if c[0] == "do_nothing_on":
        return [
            builder.call_method(
                qv, "on_conflict", builder.call(self.lib("insert_conflict", "do_nothing_on"), self.fields(t, c[1]))
            )
        ]
    return [builder.call_method(qv, "on_conflict", builder.call(self.lib("insert_conflict", c[0]), builder.tuple()))]


# ---- versions and migrations


def version(self, ops, bind):
    """The statements making the version `bind` of the ops (each by the case's `op_<kind>(op, bind)`)."""
    builder = self.builder
    out = [builder.let(bind, builder.call(self.lib("version", "new"), builder.tuple()))]
    for op in ops:
        out += getattr(self, "op_" + op[0])(op, bind)
    out.append(builder.call(self.lib("version", "build"), builder.use(bind)))
    return out


def op_custom(self, op, bind):
    """`("custom", id, rust name, base[, renamed from])` (sqlite, pg)."""
    builder = self.builder
    cid, cname, base = op[1:4]
    out = [
        builder.let(
            "c_" + cid,
            builder.call(
                self.lib("version", "custom_type"),
                builder.tuple(
                    builder.use(bind),
                    builder.string_constant(cid),
                    builder.string_constant(cname),
                    builder.call(self.lib("types", base), builder.tuple()),
                ),
            ),
        )
    ]
    if len(op) > 4:
        out.append(
            builder.call(
                self.lib("custom_type", "renamed_from"),
                builder.tuple(builder.use("c_" + cid), builder.string_constant(op[4])),
            )
        )
    return out


def op_table(self, op, bind):
    builder = self.builder
    out = [
        builder.let(
            tvar(op[1]),
            builder.call(
                self.lib("version", "table"), builder.tuple(builder.use(bind), builder.string_constant(op[1]))
            ),
        )
    ]
    if len(op) > 2:
        out.append(
            builder.call(
                self.lib("table", "renamed_from"),
                builder.tuple(builder.use(tvar(op[1])), builder.string_constant(op[2])),
            )
        )
    return out


def op_field(self, op, bind):
    """`("field", table, name, (prim or "ct:<custom>", mods...))`: each mod but `("renamed", from)` applied by the
    case's `field_mod(field_type, mod)`."""
    builder = self.builder
    _, t, name, type_ = op
    if type_[0].startswith("ct:"):
        ft = builder.call(self.lib("custom_type", "field_type"), builder.use("c_" + type_[0][3:]))
    else:
        ft = builder.call(self.lib("fields", type_[0]), builder.tuple())
    renamed = None
    for mod in type_[1:]:
        if mod[0] == "renamed":
            renamed = mod[1]
        else:
            ft = self.field_mod(ft, mod)
    out = [
        builder.let(
            fvar(t, name),
            builder.call(
                self.lib("table", "field"), builder.tuple(builder.use(tvar(t)), builder.string_constant(name), ft)
            ),
        )
    ]
    if renamed is not None:
        out.append(
            builder.call(
                self.lib("field", "renamed_from"),
                builder.tuple(builder.use(fvar(t, name)), builder.string_constant(renamed)),
            )
        )
    return out


def field_mod(self, ft, mod):
    """sqlite, pg: `"opt"` or `("fill", expr)`."""
    builder = self.builder
    if mod == "opt":
        return builder.call(self.lib("fields", "opt"), ft)
    if mod[0] == "fill":
        return builder.call(self.lib("fields", "migrate_fill"), builder.tuple(ft, self.expr(mod[1])))
    raise ValueError(mod)


def field_vars(self, t, names):
    """The list of the fields `names` of the table `t`."""
    return self.builder.list_new(self.lib("field", "type"), *[self.builder.use(fvar(t, f)) for f in names])


def renamed(self, kind, var, rf):
    """`<kind>.renamed_from(var, rf)` when `rf`."""
    builder = self.builder
    return (
        [builder.call(self.lib(kind, "renamed_from"), builder.tuple(builder.use(var), builder.string_constant(rf)))]
        if rf
        else []
    )


def table_fields_let(self, var, method, t, name, fields_, kind, rf):
    """`let var = table.<method>(t, name, fields)`, then `<kind>.renamed_from(var, rf)` when `rf`."""
    builder = self.builder
    fl = field_vars(self, t, fields_)
    return [
        builder.let(
            var,
            builder.call(
                self.lib("table", method), builder.tuple(builder.use(tvar(t)), builder.string_constant(name), fl)
            ),
        ),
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
    builder = self.builder
    ft = self.lib("field", "type")
    fl = builder.list_new(
        builder.tuple(ft, ft), *[builder.tuple(builder.use(fvar(t, a)), builder.use(fvar(remote, b))) for a, b in pairs]
    )
    return builder.let(
        "c",
        builder.call(
            self.lib("table", "foreign_key"), builder.tuple(builder.use(tvar(t)), builder.string_constant(name), fl)
        ),
    )


def op_fk(self, op, bind):
    """`("fk", table, name, remote table, field pairs, renamed from)` (sqlite, pg)."""
    _, t, name, remote, pairs, rf = op
    return [fk_let(self, t, name, remote, pairs), *renamed(self, "constraint", "c", rf)]


def migration_statement_logs(self, mv):
    """A log line per statement of the migrated version `mv` (the expr of the variable)."""
    builder = self.builder
    return builder.foreach(
        builder.field(mv(), "statements"),
        "st",
        self.log(
            builder.concatenate(
                builder.string_constant("v"),
                builder.to_string(builder.field(mv(), "version")),
                builder.string_constant(": "),
                builder.use("st"),
            )
        ),
    )


def migration(self, name, versions):
    """Migrate through the versions, logging each version's statements (`migration_version_log`) or the errors."""
    builder = self.builder
    out = [self.log(builder.string_constant("== " + name))]
    out.append(
        builder.let(
            "vs", builder.list_new(builder.tuple(self.module_builder.types_long(), self.lib("version", "type")))
        )
    )
    for i, ops in enumerate(versions):
        out.append(
            builder.sequence(
                *self.version(ops, "v"),
                builder.push(
                    builder.use("vs"),
                    builder.tuple(
                        self.module_builder.as_(builder.number(i), self.module_builder.types_long()), builder.use("v")
                    ),
                ),
            )
        )
    out.append(
        builder.match_of(
            builder.call(self.lib("migrate"), builder.use("vs")),
            "r",
            None,
            (
                "ok",
                builder.foreach(
                    builder.field(builder.use("r"), "versions"),
                    "mv",
                    self.migration_version_log(lambda: builder.use("mv")),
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


def module(builder, c, lib_file, spec):
    """The test module: the library as `S`, then the spec's migrations and queries on the case `c`."""
    top = [builder.let("S", builder.import_local("S", lib_file))]
    for name, versions in spec.migrations():
        top.append(c.migration(name, versions))
    for name, ops, q in spec.QUERIES:
        top.append(c.query_case(name, ops, q))
    return top
