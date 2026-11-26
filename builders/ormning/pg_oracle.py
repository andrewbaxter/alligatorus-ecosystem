"""The oracle program for good_ormning_pg_test.atz (see oracle.py)."""

from . import pg_spec as spec
from . import oracle_common
from .oracle_common import PRIMITIVE_RUST, camel, rust_boolean, rust_string


def pg_serial_expr(expression):
    kind = expression[0]
    if kind == "str":
        return "SerialExpr::LitString(%s.to_string())" % rust_string(expression[1])
    if kind == "null":
        return (
            "SerialExpr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })"
            % PRIMITIVE_RUST[expression[1]]
        )
    if kind in ("auto", "i16", "i32", "i64", "u32"):
        return "SerialExpr::Lit%s(%d)" % (PRIMITIVE_RUST[kind], expression[1])
    if kind in ("f32", "f64"):
        return "SerialExpr::Lit%s(%r)" % (PRIMITIVE_RUST[kind], expression[1])
    if kind == "bool":
        return "SerialExpr::LitBool(%s)" % ("true" if expression[1] else "false")
    if kind == "bytes":
        return "SerialExpr::LitBytes(vec![%s])" % ", ".join(str(byte) for byte in expression[1])
    if kind == "utc":
        return "SerialExpr::LitUtcTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % expression[1]
    if kind == "fixed":
        return (
            "SerialExpr::LitFixedOffsetTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap()"
            ".with_timezone(&chrono::FixedOffset::east_opt(%d).unwrap()))" % (expression[1], expression[2] * 60)
        )
    raise ValueError(expression)


def pg_version(operations):
    return oracle_common.version(operations, pg_serial_expr, {})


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


class PgQueryRenderer:
    """Rust expressions for the spec's query cases."""

    rust_string = staticmethod(rust_string)
    type_ = oracle_common.type_
    field_reference = oracle_common.field_reference
    box = oracle_common.box
    option_box = oracle_common.option_box
    exprs = oracle_common.exprs
    orders = oracle_common.orders
    bound = oracle_common.bound
    returns = oracle_common.returns
    body = oracle_common.body
    with_ = oracle_common.with_

    def joins(self, clauses):
        return "".join(
            ".join(Join { source: Box::new(%s), type_: JoinType::%s, on: %s })"
            % (
                self.source(joined_source, joined_alias),
                camel(join_type),
                "None" if on is None else "Some(%s)" % self.expr(on),
            )
            for join_type, joined_source, joined_alias, on in clauses.get("joins", [])
        )

    def junctions(self, clauses):
        return [
            "q.q.junctions.push(SelectJunction { op: SelectJunctionOperator::%s, body: %s });"
            % (camel(operator), self.body(junction_body))
            for operator, junction_body in clauses.get("junctions", [])
        ]

    def custom_type(self, custom_id, modifiers):
        return "c_%s.field_type().type_" % custom_id + "".join(".%s()" % modifier for modifier in modifiers)

    def function(self, name, arguments):
        if name in ("and", "or"):
            return "expr_%s(%s)" % (name, self.exprs(arguments[0]))
        if name in PG_HELPER_FIELD:
            return "%s(%s, &f_%s_%s)" % (PG_HELPER_FIELD[name], rust_string(arguments[0]), arguments[1], arguments[2])
        return oracle_common.function(self, name, arguments)

    def expr(self, expression):
        kind = expression[0]
        if kind == "utc":
            return "Expr::LitUtcTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % expression[1]
        if kind == "fixed":
            return (
                "Expr::LitFixedOffsetTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap()"
                ".with_timezone(&chrono::FixedOffset::east_opt(%d).unwrap()))" % (expression[1], expression[2] * 60)
            )
        if kind == "tuple":
            return "Expr::Tuple(%s)" % self.exprs(expression[1])
        if kind == "like":
            return "Expr::Like { expr: %s, pattern: %s, escape: %s, ilike: %s }" % (
                self.box(expression[1]),
                self.box(expression[2]),
                self.option_box(expression[3]),
                rust_boolean(expression[4]),
            )
        if kind == "is_json":
            return "Expr::IsJson { expr: %s, negated: %s, kind: %s, unique_keys: %s }" % (
                self.box(expression[1]),
                rust_boolean(expression[2]),
                "None" if expression[3] is None else "Some(JsonKind::%s)" % camel(expression[3]),
                "None" if expression[4] is None else "Some(%s)" % rust_boolean(expression[4]),
            )
        if kind == "call":
            _, function_name, arguments, result_type, filter_, distinct, orders = expression
            return (
                "Expr::Call { func: %s.to_string(), args: %s, compute_type: ComputeType(Rc::new(move |_, _, _| "
                "ExprType(vec![(ExprValName::empty(), %s)]))), filter: %s, distinct: %s, order_by: %s }"
                % (
                    rust_string(function_name),
                    self.exprs(arguments),
                    self.type_(result_type),
                    self.option_box(filter_),
                    rust_boolean(distinct),
                    self.orders(orders),
                )
            )
        return oracle_common.expr(self, expression)

    def source(self, source, alias):
        kind = source[0]
        if kind == "lateral":
            join_text = "JoinSource::Lateral(Box::new(%s.q))" % self.select(source[1])
        elif kind == "func":
            _, name, arguments, ordinality, columns = source
            join_text = (
                "JoinSource::Func { name: %s.to_string(), args: %s, with_ordinality: %s, columns: vec![%s] }"
                % (
                    rust_string(name),
                    self.exprs(arguments),
                    rust_boolean(ordinality),
                    ", ".join("%s.to_string()" % rust_string(column) for column in columns),
                )
            )
        else:
            join_text = oracle_common.join_source(self, source)
        return "NamedSelectSource { source: %s, alias: %s }" % (join_text, oracle_common.option_string(self, alias))

    def select_body(self, spec):
        _, source, clauses = spec
        if clauses.get("new"):
            out = "new_select_body(&t_%s)" % source[1]
        else:
            out = "sb_from(%s)" % self.source(source, clauses.get("alias"))
        out += self.returns(clauses.get("returns", []))
        if "where" in clauses:
            out += ".where_(%s)" % self.expr(clauses["where"])
        out += self.joins(clauses)
        if "group" in clauses:
            out += ".group(%s)" % self.exprs(clauses["group"])
        for ordered, direction in clauses.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(ordered), camel(direction))
        if "limit" in clauses:
            out += ".limit(%s)" % self.expr(clauses["limit"])
        if "offset" in clauses:
            out += ".offset(%s)" % self.expr(clauses["offset"])
        if clauses.get("distinct"):
            out += ".distinct()"
        tail = self.junctions(clauses)
        if "having" in clauses:
            tail.append("q.q.having = Some(%s);" % self.expr(clauses["having"]))
        return "{ let mut q = %s; %s q.build() }" % (out, " ".join(tail))

    def select(self, spec):
        _, source, clauses = spec
        if clauses.get("new"):
            out = "new_select(&t_%s)" % source[1]
        else:
            out = "new_select_from(%s)" % self.source(source, clauses.get("alias"))
        out += self.returns(clauses.get("returns", []))
        if "where" in clauses:
            out += ".where_(%s)" % self.expr(clauses["where"])
        out += self.joins(clauses)
        if "group" in clauses:
            out += ".group(%s)" % self.exprs(clauses["group"])
        for ordered, direction in clauses.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(ordered), camel(direction))
        if "limit" in clauses:
            out += ".limit(%s)" % self.expr(clauses["limit"])
        if "offset" in clauses:
            out += ".offset(%s)" % self.expr(clauses["offset"])
        if "with_" in clauses:
            out += ".with(%s)" % self.with_(clauses["with_"])
        tail = self.junctions(clauses)
        if "having" in clauses:
            tail.append("q.q.having = Some(%s);" % self.expr(clauses["having"]))
        if clauses.get("distinct"):
            tail.append("q.q.distinct = true;")
        if "distinct_on" in clauses:
            tail.append("q.q.distinct_on = %s;" % self.exprs(clauses["distinct_on"]))
        if "fetch" in clauses:
            quantity, ties = clauses["fetch"]
            tail.append(
                "q.q.fetch = Some(SelectFetch { quantity: %s, with_ties: %s });"
                % ("None" if quantity is None else "Some(%s)" % self.expr(quantity), rust_boolean(ties))
            )
        for strength, of, wait in clauses.get("locks", []):
            tail.append(
                "q.q.lock.push(SelectLock { strength: SelectLockStrength::%s, of: vec![%s], wait: SelectLockWait::%s"
                " });"
                % (
                    camel(strength),
                    ", ".join("%s.to_string()" % rust_string(locked_name) for locked_name in of),
                    camel(wait),
                )
            )
        if tail:
            return "{ let mut q = %s; %s q }" % (out, " ".join(tail))
        return "(%s)" % out

    def fields(self, table, names):
        return ", ".join("f_%s_%s.to_ref()" % (table, column) for column in names)

    def values(self, table, values):
        return "vec![%s]" % ", ".join(
            "(f_%s_%s.clone(), %s)" % (table, field, self.expr(expression)) for field, expression in values
        )

    def query(self, spec):
        kind = spec[0]
        result_count = "QueryResCount::%s" % camel(spec[-1])
        if kind == "select":
            return '%s.build_query("q", %s)' % (self.select(spec[:3]), result_count)
        return '%s.build_query("q", %s)' % (self.write(spec), result_count)

    def write(self, spec):
        kind = spec[0]
        statements = []
        if kind in ("insert", "update"):
            _, table, values, clauses = spec[:4]
            statements.append("let mut w = new_%s(&t_%s, %s);" % (kind, table, self.values(table, values)))
        else:
            _, table, clauses = spec[:3]
            statements.append("let mut w = new_delete(&t_%s);" % table)
        if kind == "insert":
            if "rows" in clauses:
                columns, rows = clauses["rows"]
                statements.append(
                    "w.q.source = InsertSource::Rows(InsertRows { columns: vec![%s], rows: vec![%s] });"
                    % (self.fields(table, columns), ", ".join(self.exprs(row) for row in rows))
                )
            if "select" in clauses:
                columns, select_spec = clauses["select"]
                statements.append(
                    "w.q.source = InsertSource::Select { columns: vec![%s], select: %s.q };"
                    % (self.fields(table, columns), self.select(select_spec))
                )
            if "conflict" in clauses:
                conflict = clauses["conflict"]
                if conflict[0] == "do_update":
                    statements.append(
                        "w = w.on_conflict_do_update(&[%s], %s);"
                        % (
                            ", ".join("&f_%s_%s" % (table, field) for field in conflict[1]),
                            self.values(table, conflict[2]),
                        )
                    )
                elif conflict[0] == "do_nothing":
                    statements.append("w = w.on_conflict_do_nothing();")
                elif conflict[0] == "do_nothing_on":
                    statements.append(
                        "w.q.on_conflict = Some(InsertConflict::DoNothingOn { conflict: vec![%s] });"
                        % self.fields(table, conflict[1])
                    )
                else:
                    raise ValueError(conflict)
        if "alias" in clauses:
            statements.append("w.q.alias = Some(%s.to_string());" % rust_string(clauses["alias"]))
        for source, alias in clauses.get("from", []):
            statements.append("w.q.from.push(%s);" % self.source(source, alias))
        for source, alias in clauses.get("using", []):
            statements.append("w.q.using.push(%s);" % self.source(source, alias))
        if "with_" in clauses:
            statements.append("w = w.with(%s);" % self.with_(clauses["with_"]))
        if "where" in clauses:
            statements.append("w = w.where_(%s);" % self.expr(clauses["where"]))
        if clauses.get("returns"):
            statements.append("w = w%s;" % self.returns(clauses["returns"]))
        return "{ %s w }" % " ".join(statements)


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


def pg_query_version(operations):
    return oracle_common.query_version(pg_version(operations))


def main_rust():
    return oracle_common.main_rust([PG_HEAD, PG_QUERY_HEAD], spec, pg_version, pg_query_version, PgQueryRenderer())
