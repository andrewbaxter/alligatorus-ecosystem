"""The oracle program for good-ormning-pg-test.atz (see oracle.py)."""

from . import pg_spec as spec
from . import oracle_common
from .oracle_common import PRIM_RUST, camel, rs_bool, rs_str


def pg_serial_expr(x):
    kind = x[0]
    if kind == "str":
        return "SerialExpr::LitString(%s.to_string())" % rs_str(x[1])
    if kind == "null":
        return "SerialExpr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })" % PRIM_RUST[x[1]]
    if kind in ("auto", "i16", "i32", "i64", "u32"):
        return "SerialExpr::Lit%s(%d)" % (PRIM_RUST[kind], x[1])
    if kind in ("f32", "f64"):
        return "SerialExpr::Lit%s(%r)" % (PRIM_RUST[kind], x[1])
    if kind == "bool":
        return "SerialExpr::LitBool(%s)" % ("true" if x[1] else "false")
    if kind == "bytes":
        return "SerialExpr::LitBytes(vec![%s])" % ", ".join(str(b) for b in x[1])
    if kind == "utc":
        return "SerialExpr::LitUtcTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % x[1]
    if kind == "fixed":
        return (
            "SerialExpr::LitFixedOffsetTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap()"
            ".with_timezone(&chrono::FixedOffset::east_opt(%d).unwrap()))" % (x[1], x[2] * 60)
        )
    raise ValueError(x)


def pg_version(ops):
    return oracle_common.version(ops, pg_serial_expr, {})


PG_HEAD = r"""#![allow(unused_variables, unused_imports)]
use good_ormning_core::{
    graphmigrate::migrate,
    pg::{
        *,
        graph::utils::PgMigrateCtx,
        query::{
            expr::*,
            helpers::*,
            insert::*,
            select::*,
            select_body::{self, SelectBody, SelectJunction, SelectJunctionOperator},
            utils::*,
        },
        schema::{field::*, table::TableRef},
        types::*,
    },
    utils::Errs,
    QueryResCount,
};
use std::collections::HashMap;
use std::rc::Rc;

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
        let mut state = PgMigrateCtx::new(errs.clone(), names, version.clone());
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


PG_HELPER_FIELD = {
    "field_eq": "eq_field",
    "field_gt": "gt_field",
    "field_gte": "gte_field",
    "field_lt": "lt_field",
    "field_lte": "lte_field",
    "field_param": "field_param",
}


class PgQ:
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
    with_ = oracle_common.with_

    def joins(self, cl):
        return "".join(
            ".join(Join { source: Box::new(%s), type_: JoinType::%s, on: %s })"
            % (self.source(jsrc, jalias), camel(jt), "None" if on is None else "Some(%s)" % self.expr(on))
            for jt, jsrc, jalias, on in cl.get("joins", [])
        )

    def junctions(self, cl):
        return [
            "q.q.junctions.push(SelectJunction { op: SelectJunctionOperator::%s, body: %s });"
            % (camel(op), self.body(js))
            for op, js in cl.get("junctions", [])
        ]

    def custom_type(self, cid, mods):
        return "c_%s.field_type().type_" % cid + "".join(".%s()" % m for m in mods)

    def fn(self, name, args):
        if name in ("and", "or"):
            return "expr_%s(%s)" % (name, self.exprs(args[0]))
        if name in PG_HELPER_FIELD:
            return "%s(%s, &f_%s_%s)" % (PG_HELPER_FIELD[name], rs_str(args[0]), args[1], args[2])
        return oracle_common.fn(self, name, args)

    def expr(self, x):
        k = x[0]
        if k == "utc":
            return "Expr::LitUtcTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % x[1]
        if k == "fixed":
            return (
                "Expr::LitFixedOffsetTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap()"
                ".with_timezone(&chrono::FixedOffset::east_opt(%d).unwrap()))" % (x[1], x[2] * 60)
            )
        if k == "tuple":
            return "Expr::Tuple(%s)" % self.exprs(x[1])
        if k == "like":
            return "Expr::Like { expr: %s, pattern: %s, escape: %s, ilike: %s }" % (
                self.box(x[1]),
                self.box(x[2]),
                self.opt_box(x[3]),
                rs_bool(x[4]),
            )
        if k == "is_json":
            return "Expr::IsJson { expr: %s, negated: %s, kind: %s, unique_keys: %s }" % (
                self.box(x[1]),
                rs_bool(x[2]),
                "None" if x[3] is None else "Some(JsonKind::%s)" % camel(x[3]),
                "None" if x[4] is None else "Some(%s)" % rs_bool(x[4]),
            )
        if k == "call":
            _, func, args, rt, filt, distinct, orders = x
            return (
                "Expr::Call { func: %s.to_string(), args: %s, compute_type: ComputeType(Rc::new(move |_, _, _| "
                "ExprType(vec![(ExprValName::empty(), %s)]))), filter: %s, distinct: %s, order_by: %s }"
                % (
                    rs_str(func),
                    self.exprs(args),
                    self.type_(rt),
                    self.opt_box(filt),
                    rs_bool(distinct),
                    self.orders(orders),
                )
            )
        return oracle_common.expr(self, x)

    def source(self, src, alias):
        k = src[0]
        if k == "lateral":
            js = "JoinSource::Lateral(Box::new(%s.q))" % self.select(src[1])
        elif k == "func":
            _, name, args, ordinality, cols = src
            js = "JoinSource::Func { name: %s.to_string(), args: %s, with_ordinality: %s, columns: vec![%s] }" % (
                rs_str(name),
                self.exprs(args),
                rs_bool(ordinality),
                ", ".join("%s.to_string()" % rs_str(c) for c in cols),
            )
        else:
            js = oracle_common.join_source(self, src)
        return "NamedSelectSource { source: %s, alias: %s }" % (js, oracle_common.opt_string(self, alias))

    def select_body(self, spec):
        _, src, cl = spec
        if cl.get("new"):
            out = "new_select_body(&t_%s)" % src[1]
        else:
            out = "sb_from(%s)" % self.source(src, cl.get("alias"))
        out += self.returns(cl.get("returns", []))
        if "where" in cl:
            out += ".where_(%s)" % self.expr(cl["where"])
        out += self.joins(cl)
        if "group" in cl:
            out += ".group(%s)" % self.exprs(cl["group"])
        for o, od in cl.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(o), camel(od))
        if "limit" in cl:
            out += ".limit(%s)" % self.expr(cl["limit"])
        if "offset" in cl:
            out += ".offset(%s)" % self.expr(cl["offset"])
        if cl.get("distinct"):
            out += ".distinct()"
        tail = self.junctions(cl)
        if "having" in cl:
            tail.append("q.q.having = Some(%s);" % self.expr(cl["having"]))
        return "{ let mut q = %s; %s q.build() }" % (out, " ".join(tail))

    def select(self, spec):
        _, src, cl = spec
        if cl.get("new"):
            out = "new_select(&t_%s)" % src[1]
        else:
            out = "new_select_from(%s)" % self.source(src, cl.get("alias"))
        out += self.returns(cl.get("returns", []))
        if "where" in cl:
            out += ".where_(%s)" % self.expr(cl["where"])
        out += self.joins(cl)
        if "group" in cl:
            out += ".group(%s)" % self.exprs(cl["group"])
        for o, od in cl.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(o), camel(od))
        if "limit" in cl:
            out += ".limit(%s)" % self.expr(cl["limit"])
        if "offset" in cl:
            out += ".offset(%s)" % self.expr(cl["offset"])
        if "with_" in cl:
            out += ".with(%s)" % self.with_(cl["with_"])
        tail = self.junctions(cl)
        if "having" in cl:
            tail.append("q.q.having = Some(%s);" % self.expr(cl["having"]))
        if cl.get("distinct"):
            tail.append("q.q.distinct = true;")
        if "distinct_on" in cl:
            tail.append("q.q.distinct_on = %s;" % self.exprs(cl["distinct_on"]))
        if "fetch" in cl:
            qty, ties = cl["fetch"]
            tail.append(
                "q.q.fetch = Some(SelectFetch { quantity: %s, with_ties: %s });"
                % ("None" if qty is None else "Some(%s)" % self.expr(qty), rs_bool(ties))
            )
        for strength, of, wait in cl.get("locks", []):
            tail.append(
                "q.q.lock.push(SelectLock { strength: SelectLockStrength::%s, of: vec![%s], wait: SelectLockWait::%s"
                " });" % (camel(strength), ", ".join("%s.to_string()" % rs_str(o) for o in of), camel(wait))
            )
        if tail:
            return "{ let mut q = %s; %s q }" % (out, " ".join(tail))
        return "(%s)" % out

    def fields(self, t, names):
        return ", ".join("f_%s_%s.to_ref()" % (t, c) for c in names)

    def values(self, t, values):
        return "vec![%s]" % ", ".join("(f_%s_%s.clone(), %s)" % (t, f, self.expr(x)) for f, x in values)

    def query(self, spec):
        kind = spec[0]
        rc = "QueryResCount::%s" % camel(spec[-1])
        if kind == "select":
            return '%s.build_query("q", %s)' % (self.select(spec[:3]), rc)
        return '%s.build_query("q", %s)' % (self.write(spec), rc)

    def write(self, spec):
        kind = spec[0]
        stmts = []
        if kind in ("insert", "update"):
            _, t, values, cl = spec[:4]
            stmts.append("let mut w = new_%s(&t_%s, %s);" % (kind, t, self.values(t, values)))
        else:
            _, t, cl = spec[:3]
            stmts.append("let mut w = new_delete(&t_%s);" % t)
        if kind == "insert":
            if "rows" in cl:
                cols, rows = cl["rows"]
                stmts.append(
                    "w.q.source = InsertSource::Rows(InsertRows { columns: vec![%s], rows: vec![%s] });"
                    % (self.fields(t, cols), ", ".join(self.exprs(r) for r in rows))
                )
            if "select" in cl:
                cols, sl = cl["select"]
                stmts.append(
                    "w.q.source = InsertSource::Select { columns: vec![%s], select: %s.q };"
                    % (self.fields(t, cols), self.select(sl))
                )
            if "conflict" in cl:
                c = cl["conflict"]
                if c[0] == "do_update":
                    stmts.append(
                        "w = w.on_conflict_do_update(&[%s], %s);"
                        % (", ".join("&f_%s_%s" % (t, f) for f in c[1]), self.values(t, c[2]))
                    )
                elif c[0] == "do_nothing":
                    stmts.append("w = w.on_conflict_do_nothing();")
                elif c[0] == "do_nothing_on":
                    stmts.append(
                        "w.q.on_conflict = Some(InsertConflict::DoNothingOn { conflict: vec![%s] });"
                        % self.fields(t, c[1])
                    )
                else:
                    raise ValueError(c)
        if "alias" in cl:
            stmts.append("w.q.alias = Some(%s.to_string());" % rs_str(cl["alias"]))
        for src, al in cl.get("from", []):
            stmts.append("w.q.from.push(%s);" % self.source(src, al))
        for src, al in cl.get("using", []):
            stmts.append("w.q.using.push(%s);" % self.source(src, al))
        if "with_" in cl:
            stmts.append("w = w.with(%s);" % self.with_(cl["with_"]))
        if "where" in cl:
            stmts.append("w = w.where_(%s);" % self.expr(cl["where"]))
        if cl.get("returns"):
            stmts.append("w = w%s;" % self.returns(cl["returns"]))
        return "{ %s w }" % " ".join(stmts)


PG_QUERY_HEAD = (
    r"""
fn sb_from(table: NamedSelectSource) -> SelectBodyBuilder {
    return SelectBodyBuilder { q: SelectBody {
        table: table,
        returning: vec![],
        join: vec![],
        where_: None,
        group: vec![],
        having: None,
        order: vec![],
        limit: None,
        offset: None,
        distinct: false,
        junctions: vec![],
    } };
}

fn query_case(name: &str, version: Version, q: Query) {
    println!("== {}", name);
    let mut lookup: HashMap<TableRef, PgTableInfo> = HashMap::new();
    for (table_id, table) in &version.tables {
        let mut fields = HashMap::new();
        for (field_id, field) in &table.fields {
            fields.insert(FieldRef { table_id: table_id.clone(), field_id: field_id.clone() }, PgFieldInfo {
                sql_name: field.id.clone(),
                type_: field.type_.type_.clone(),
            });
        }
        lookup.insert(TableRef(table_id.clone()), PgTableInfo { sql_name: table.id.clone(), fields: fields });
    }
    let errs = Errs::new();
    let mut ctx = PgQueryCtx::new(errs.clone(), lookup);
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


def pg_query_version(ops):
    return oracle_common.query_version(pg_version(ops))


def main_rs():
    return oracle_common.main_rs([PG_HEAD, PG_QUERY_HEAD], spec, pg_version, pg_query_version, PgQ())
