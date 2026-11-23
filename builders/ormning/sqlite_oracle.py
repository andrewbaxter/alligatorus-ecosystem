"""The oracle program for good-ormning-sqlite-test.atz (see oracle.py)."""

from . import sqlite_spec as spec
from . import oracle_common
from .oracle_common import PRIM_RUST, camel, rs_str


def sqlite_serial_expr(x):
    kind = x[0]
    if kind == "utcs":
        return "SerialExpr::LitUtcTimeSChrono(chrono::DateTime::from_timestamp(%d, 0).unwrap())" % x[1]
    if kind == "utcms":
        return "SerialExpr::LitUtcTimeMsChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % x[1]
    if kind == "bin":
        return "SerialExpr::BinOp { left: Box::new(%s), op: BinOp::%s, right: Box::new(%s) }" % (
            sqlite_serial_expr(x[2]),
            camel(x[1]),
            sqlite_serial_expr(x[3]),
        )

    if kind == "str":
        return "SerialExpr::LitString(%s.to_string())" % rs_str(x[1])
    if kind == "null":
        return "SerialExpr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })" % PRIM_RUST[x[1]]
    if kind == "auto":
        return "SerialExpr::LitAuto(%d)" % x[1]
    if kind == "i32":
        return "SerialExpr::LitI32(%d)" % x[1]
    if kind == "i64":
        return "SerialExpr::LitI64(%d)" % x[1]
    if kind == "f64":
        return "SerialExpr::LitF64(%r)" % x[1]
    if kind == "bool":
        return "SerialExpr::LitBool(%s)" % ("true" if x[1] else "false")
    if kind == "bytes":
        return "SerialExpr::LitBytes(vec![%s])" % ", ".join(str(b) for b in x[1])
    raise ValueError(x)


def rowid_op(op):
    _, t, sql = op
    arg = "Some(%s)" % rs_str(sql) if sql is not None else "None"
    return "let f_%s_rowid = t_%s.rowid_field(%s);" % (t, t, arg)


def sqlite_version(ops):
    return oracle_common.version(ops, sqlite_serial_expr, {"rowid": rowid_op})


SQLITE_HEAD = r"""#![allow(unused_variables, unused_imports)]
use good_ormning_core::{
    QueryResCount,
    graphmigrate::migrate,
    sqlite::{
        *,
        graph::utils::SqliteMigrateCtx,
        query::{
            expr::*,
            helpers::*,
            insert::*,
            select::*,
            select_body::{self, SelectJunction, SelectJunctionOperator},
            utils::*,
        },
        schema::{field::*, table::TableRef},
        types::*,
    },
    utils::Errs,
};
use std::collections::HashMap;

fn migrate_case(name: &str, versions: Vec<Version>) {
    println!("== {}", name);
    let errs = Errs::new();
    let mut out = vec![];
    let mut prev: Option<Version> = None;
    for (i, version) in versions.into_iter().enumerate() {
        let mut names = HashMap::new();
        for (tid, t) in &version.tables {
            names.insert(tid.clone(), t.id.clone());
        }
        let mut state = SqliteMigrateCtx::new(errs.clone(), names, version.clone());
        migrate(&mut state, prev.take().map(|v| v.to_migrate_nodes()), &version.to_migrate_nodes());
        for s in &state.statements {
            out.push(format!("v{}: {}", i, s));
        }
        prev = Some(version);
    }
    match errs.raise() {
        Ok(()) => {
            for l in out {
                println!("{}", l);
            }
        },
        Err(es) => {
            for e in es {
                println!("{}", format!("err: {}", e).replace("Chrono", ""));
            }
        },
    }
}
"""


class SqliteQ:
    """Rust expressions for the spec's query cases."""

    rs_str = staticmethod(rs_str)
    type_ = oracle_common.type_
    fref = oracle_common.fref
    box = oracle_common.box
    opt_box = oracle_common.opt_box
    exprs = oracle_common.exprs
    orders = oracle_common.orders
    bound = oracle_common.bound
    returns = oracle_common.returns
    body = oracle_common.body

    def custom_type(self, cid, mods):
        return "TypeBuilder(c_%s.field_type().type_)" % cid + "".join(".%s()" % m for m in mods) + ".build()"

    def fn(self, name, args):
        if name == "as_utc":
            return "as_utc_chrono(%s)" % self.expr(args[0])
        if name.startswith("field_"):
            return "expr_%s(%s, &f_%s_%s)" % (name, rs_str(args[0]), args[1], args[2])
        return oracle_common.fn(self, name, args)

    def expr(self, x):
        k = x[0]
        if k == "utcs":
            return "Expr::LitUtcTimeSChrono(chrono::DateTime::from_timestamp(%d, 0).unwrap())" % x[1]
        if k == "utcms":
            return "Expr::LitUtcTimeMsChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % x[1]
        if k == "fot":
            return (
                "Expr::LitFixedOffsetTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap()"
                ".with_timezone(&chrono::FixedOffset::east_opt(%d).unwrap()))" % (x[1], x[2] * 60)
            )
        if k == "like":
            return "Expr::Like { expr: %s, pattern: %s, escape: %s, glob: %s }" % (
                self.box(x[1]),
                self.box(x[2]),
                self.opt_box(x[3]),
                "true" if x[4] else "false",
            )
        return oracle_common.expr(self, x)

    def source(self, src, alias, hint=None):
        k = src[0]
        if k == "table":
            js = "JoinSource::Table(t_%s.to_ref())" % src[1]
        elif k == "table_id":
            js = "JoinSource::Table(TableRef(%s.into()))" % rs_str(src[1])
        elif k == "empty":
            js = "JoinSource::Empty"
        elif k == "subsel":
            js = "JoinSource::Subsel(Box::new(%s.q))" % self.select(src[1])
        elif k in ("rarray", "grarray"):
            js = "JoinSource::Func(%s.to_string(), vec![%s])" % (
                rs_str("rarray" if k == "rarray" else "__good_ormning_rarray"),
                self.expr(("param", src[1], src[2])),
            )
        elif k == "func":
            js = "JoinSource::Func(%s.to_string(), %s)" % (rs_str(src[1]), self.exprs(src[2]))
        elif k == "nested":
            _, base, base_alias, joins = src
            js = "JoinSource::NestedJoin(Box::new(%s), vec![%s])" % (
                self.source(base, base_alias),
                ", ".join(
                    "Join { source: %s, type_: JoinType::%s, on: %s }"
                    % (self.source(s_, a_), camel(jt), "None" if on is None else "Some(%s)" % self.expr(on))
                    for jt, s_, a_, on in joins
                ),
            )
        else:
            raise ValueError(src)
        al = "None" if alias is None else "Some(%s.to_string())" % rs_str(alias)
        return "NamedSelectSource { source: %s, alias: %s, index_hint: %s }" % (js, al, self.hint(hint))

    def hint(self, h):
        if h is None:
            return "None"
        if h[0] == "indexed_by":
            return "Some(IndexHint::IndexedBy(%s.to_string()))" % rs_str(h[1])
        return "Some(IndexHint::NotIndexed)"

    def sb_source(self, src, alias):
        k = src[0]
        if k == "table":
            js = "select_body::JoinSource::Table(t_%s.to_ref())" % src[1]
        elif k == "table_id":
            js = "select_body::JoinSource::Table(TableRef(%s.into()))" % rs_str(src[1])
        elif k == "subsel":
            js = "select_body::JoinSource::Subsel(Box::new(%s))" % self.select_body(src[1])
        else:
            raise ValueError(src)
        al = "None" if alias is None else "Some(%s.to_string())" % rs_str(alias)
        return "select_body::NamedSelectSource { source: %s, alias: %s }" % (js, al)

    def select_body(self, spec):
        _, src, cl = spec
        out = "new_select_body_from(%s)" % self.sb_source(src, cl.get("alias"))
        out += self.returns(cl.get("returns", []))
        if "where" in cl:
            out += ".where_(%s)" % self.expr(cl["where"])
        for jt, jsrc, jalias, on in cl.get("joins", []):
            out += ".join(select_body::Join { source: Box::new(%s), type_: select_body::JoinType::%s, on: %s })" % (
                self.sb_source(jsrc, jalias),
                camel(jt),
                "None" if on is None else "Some(%s)" % self.expr(on),
            )
        if "group" in cl:
            out += ".group(%s)" % self.exprs(cl["group"])
        for o, od in cl.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(o), camel(od))
        if "limit" in cl:
            out += ".limit(%s)" % self.expr(cl["limit"])
        if "offset" in cl:
            out += ".offset(%s)" % self.expr(cl["offset"])
        return "%s.build()" % out

    def select(self, spec):
        _, src, cl = spec
        out = "new_select_from(%s)" % self.source(src, cl.get("alias"), cl.get("hint"))
        out += self.returns(cl.get("returns", []))
        if "where" in cl:
            out += ".where_(%s)" % self.expr(cl["where"])
        for jt, jsrc, jalias, on in cl.get("joins", []):
            out += ".join(Join { source: %s, type_: JoinType::%s, on: %s })" % (
                self.source(jsrc, jalias),
                camel(jt),
                "None" if on is None else "Some(%s)" % self.expr(on),
            )
        if "group" in cl:
            out += ".group(%s)" % self.exprs(cl["group"])
        for o, od in cl.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(o), camel(od))
        if "limit" in cl:
            out += ".limit(%s)" % self.expr(cl["limit"])
        if "offset" in cl:
            out += ".offset(%s)" % self.expr(cl["offset"])
        for op, js in cl.get("junctions", []):
            out += ".junction(SelectJunction { op: SelectJunctionOperator::%s, body: %s })" % (camel(op), self.body(js))
        if "with" in cl:
            rec, ctes = cl["with"]
            cs = []
            for cid, cols, body, junctions in ctes:
                colv = ", ".join(
                    "(%s.to_string(), %s.to_string(), %s)"
                    % (rs_str(n), rs_str(n), "None" if t is None else "Some(%s)" % self.type_(t))
                    for n, t in cols
                )
                js = ", ".join(
                    "SelectJunction { op: SelectJunctionOperator::%s, body: %s }" % (camel(op), self.body(j))
                    for op, j in junctions
                )
                cs.append(
                    "Cte { table_id: %s.to_string(), columns: vec![%s], body: %s, body_junctions: vec![%s] }"
                    % (rs_str(cid), colv, self.body(body), js)
                )
            out += ".with(With { recursive: %s, ctes: vec![%s] })" % ("true" if rec else "false", ", ".join(cs))
        tail = []
        if "having" in cl:
            tail.append("q.q.having = Some(%s);" % self.expr(cl["having"]))
        if cl.get("distinct"):
            tail.append("q.q.distinct = true;")
        if tail:
            return "{ let mut q = %s; %s q }" % (out, " ".join(tail))
        return "(%s)" % out

    def query(self, spec):
        kind = spec[0]
        rc = "QueryResCount::%s" % camel(spec[-1])
        if kind == "select":
            return '%s.build_query("q", %s)' % (self.select(spec[:3]), rc)
        stmts = []
        if kind in ("insert", "update"):
            _, t, values, cl = spec[:4]
            vals = "vec![%s]" % ", ".join("(f_%s_%s.clone(), %s)" % (t, f, self.expr(x)) for f, x in values)
            stmts.append("let mut w = new_%s(&t_%s, %s);" % (kind, t, vals))
        else:
            _, t, cl = spec[:3]
            stmts.append("let mut w = new_delete(&t_%s);" % t)
        if kind == "insert":
            if "rows" in cl:
                cols, rows = cl["rows"]
                stmts.append(
                    "w.q.source = InsertSource::Rows(InsertRows { columns: vec![%s], rows: vec![%s] });"
                    % (", ".join("f_%s_%s.to_ref()" % (t, c) for c in cols), ", ".join(self.exprs(r) for r in rows))
                )
            if "select" in cl:
                cols, sl = cl["select"]
                stmts.append(
                    "w.q.source = InsertSource::Select { columns: vec![%s], select: %s.q };"
                    % (", ".join("f_%s_%s.to_ref()" % (t, c) for c in cols), self.select(sl))
                )
            if "conflict" in cl:
                c = cl["conflict"]
                if c[0] == "do_update":
                    stmts.append(
                        "w = w.on_conflict_do_update(&[%s], vec![%s]);"
                        % (
                            ", ".join("&f_%s_%s" % (t, f) for f in c[1]),
                            ", ".join("(f_%s_%s.clone(), %s)" % (t, f, self.expr(x)) for f, x in c[2]),
                        )
                    )
                elif c[0] == "do_nothing":
                    stmts.append("w = w.on_conflict_do_nothing();")
                elif c[0] == "do_nothing_on":
                    stmts.append(
                        "w.q.on_conflict = Some(InsertConflict::DoNothingOn { conflict: vec![%s] });"
                        % ", ".join("f_%s_%s.to_ref()" % (t, f) for f in c[1])
                    )
                else:
                    stmts.append("w.q.on_conflict = Some(InsertConflict::%s);" % camel(c[0]))
        if "alias" in cl:
            stmts.append("w.q.alias = Some(%s.to_string());" % rs_str(cl["alias"]))
        for src, al in cl.get("from", []):
            stmts.append("w.q.from.push(%s);" % self.source(src, al))
        for src, al in cl.get("using", []):
            stmts.append("w.q.using.push(%s);" % self.source(src, al))
        if "hint" in cl:
            stmts.append("w.q.index_hint = %s;" % self.hint(cl["hint"]))
        if "where" in cl:
            stmts.append("w = w.where_(%s);" % self.expr(cl["where"]))
        if cl.get("returns"):
            stmts.append("w = w%s;" % self.returns(cl["returns"]))
        return '{ %s w.build_query("q", %s) }' % (" ".join(stmts), rc)


SQLITE_QUERY_HEAD = (
    r"""
fn query_case(name: &str, version: Version, q: Query) {
    println!("== {}", name);
    let mut lookup: HashMap<TableRef, SqliteTableInfo> = HashMap::new();
    for (table_id, table) in &version.tables {
        let mut fields = HashMap::new();
        for (field_id, field) in &table.fields {
            fields.insert(FieldRef { table_id: table_id.clone(), field_id: field_id.clone() }, SqliteFieldInfo {
                sql_name: field.id.clone(),
                type_: field.type_.type_.clone(),
            });
        }
        lookup.insert(TableRef(table_id.clone()), SqliteTableInfo { sql_name: table.id.clone(), fields: fields });
    }
    let errs = Errs::new();
    let mut ctx = SqliteQueryCtx::new(errs.clone(), lookup);
    let path = rpds::vector![format!("Query {}", q.name)];
    let res = q.body.build(&mut ctx, &path, q.res_count.clone());
    let mut seen = std::collections::HashSet::new();
    let single = res.0.0.len() == 1 && q.res_name.is_none();
    let mut rets = vec![];
    for (i, (k, v)) in res.0.0.iter().enumerate() {
        if k.id.is_empty() {
            errs.err(&path, format!("Result element {} has no name; name it using `rename` if this is intentional", i));
            continue;
        }
        if !single && !seen.insert(k.id.clone()) {
            errs.err(
                &path,
                format!("Result element {} has name {} which is already used by another result element; rename it"""
    r""" using `as`", i, k.id),
            );
            continue;
        }
        rets.push(format!("ret: {}: {:?}", k.id, v).replace("Chrono", ""));
    }
    let mut args = ctx.rust_arg_lookup.iter().map(|(k, (i, t))| (*i, k.clone(), t.clone())).collect::<Vec<_>>();
    args.sort_by_key(|a| a.0);
    match errs.raise() {
        Ok(()) => {
            println!("sql: {}", res.1.to_string());
            for (_, k, t) in args {
                println!("{}", format!("arg: {}: {:?}", k, t).replace("Chrono", ""));
            }
            for r in rets {
                println!("{}", r);
            }
        },
        Err(es) => {
            for e in es {
                println!("{}", format!("err: {}", e).replace("Chrono", ""));
            }
        },
    }
}
"""
)


def sqlite_query_version(ops):
    return oracle_common.query_version(sqlite_version(ops))


def main_rs():
    return oracle_common.main_rs(
        [SQLITE_HEAD, SQLITE_QUERY_HEAD], spec, sqlite_version, sqlite_query_version, SqliteQ()
    )
