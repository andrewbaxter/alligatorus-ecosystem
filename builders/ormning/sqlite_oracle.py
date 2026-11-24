"""The oracle program for good_ormning_sqlite_test.atz (see oracle.py)."""

from . import sqlite_spec as spec
from . import oracle_common
from .oracle_common import PRIMITIVE_RUST, camel, rust_string


def sqlite_serial_expr(expression):
    kind = expression[0]
    if kind == "utcs":
        return "SerialExpr::LitUtcTimeSChrono(chrono::DateTime::from_timestamp(%d, 0).unwrap())" % expression[1]
    if kind == "utcms":
        return "SerialExpr::LitUtcTimeMsChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % expression[1]
    if kind == "bin":
        return "SerialExpr::BinOp { left: Box::new(%s), op: BinOp::%s, right: Box::new(%s) }" % (
            sqlite_serial_expr(expression[2]),
            camel(expression[1]),
            sqlite_serial_expr(expression[3]),
        )

    if kind == "str":
        return "SerialExpr::LitString(%s.to_string())" % rust_string(expression[1])
    if kind == "null":
        return (
            "SerialExpr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })"
            % PRIMITIVE_RUST[expression[1]]
        )
    if kind == "auto":
        return "SerialExpr::LitAuto(%d)" % expression[1]
    if kind == "i32":
        return "SerialExpr::LitI32(%d)" % expression[1]
    if kind == "i64":
        return "SerialExpr::LitI64(%d)" % expression[1]
    if kind == "f64":
        return "SerialExpr::LitF64(%r)" % expression[1]
    if kind == "bool":
        return "SerialExpr::LitBool(%s)" % ("true" if expression[1] else "false")
    if kind == "bytes":
        return "SerialExpr::LitBytes(vec![%s])" % ", ".join(str(byte) for byte in expression[1])
    raise ValueError(expression)


def rowid_operation(operation):
    _, table, sql = operation
    argument = "Some(%s)" % rust_string(sql) if sql is not None else "None"
    return "let f_%s_rowid = t_%s.rowid_field(%s);" % (table, table, argument)


def sqlite_version(operations):
    return oracle_common.version(operations, sqlite_serial_expr, {"rowid": rowid_operation})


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


class SqliteQueryRenderer:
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

    def custom_type(self, custom_id, modifiers):
        return (
            "TypeBuilder(c_%s.field_type().type_)" % custom_id
            + "".join(".%s()" % modifier for modifier in modifiers)
            + ".build()"
        )

    def function(self, name, arguments):
        if name == "as_utc":
            return "as_utc_chrono(%s)" % self.expr(arguments[0])
        if name.startswith("field_"):
            return "expr_%s(%s, &f_%s_%s)" % (name, rust_string(arguments[0]), arguments[1], arguments[2])
        return oracle_common.function(self, name, arguments)

    def expr(self, expression):
        kind = expression[0]
        if kind == "utcs":
            return "Expr::LitUtcTimeSChrono(chrono::DateTime::from_timestamp(%d, 0).unwrap())" % expression[1]
        if kind == "utcms":
            return "Expr::LitUtcTimeMsChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap())" % expression[1]
        if kind == "fot":
            return (
                "Expr::LitFixedOffsetTimeChrono(chrono::DateTime::from_timestamp_millis(%d).unwrap()"
                ".with_timezone(&chrono::FixedOffset::east_opt(%d).unwrap()))" % (expression[1], expression[2] * 60)
            )
        if kind == "like":
            return "Expr::Like { expr: %s, pattern: %s, escape: %s, glob: %s }" % (
                self.box(expression[1]),
                self.box(expression[2]),
                self.option_box(expression[3]),
                "true" if expression[4] else "false",
            )
        return oracle_common.expr(self, expression)

    def source(self, source, alias, hint=None):
        kind = source[0]
        if kind == "table":
            join_text = "JoinSource::Table(t_%s.to_ref())" % source[1]
        elif kind == "table_id":
            join_text = "JoinSource::Table(TableRef(%s.into()))" % rust_string(source[1])
        elif kind == "empty":
            join_text = "JoinSource::Empty"
        elif kind == "subsel":
            join_text = "JoinSource::Subsel(Box::new(%s.q))" % self.select(source[1])
        elif kind in ("rarray", "grarray"):
            join_text = "JoinSource::Func(%s.to_string(), vec![%s])" % (
                rust_string("rarray" if kind == "rarray" else "__good_ormning_rarray"),
                self.expr(("param", source[1], source[2])),
            )
        elif kind == "func":
            join_text = "JoinSource::Func(%s.to_string(), %s)" % (rust_string(source[1]), self.exprs(source[2]))
        elif kind == "nested":
            _, base, base_alias, joins = source
            join_text = "JoinSource::NestedJoin(Box::new(%s), vec![%s])" % (
                self.source(base, base_alias),
                ", ".join(
                    "Join { source: %s, type_: JoinType::%s, on: %s }"
                    % (
                        self.source(nested_source, nested_alias),
                        camel(join_type),
                        "None" if on is None else "Some(%s)" % self.expr(on),
                    )
                    for join_type, nested_source, nested_alias, on in joins
                ),
            )
        else:
            raise ValueError(source)
        alias_text = "None" if alias is None else "Some(%s.to_string())" % rust_string(alias)
        return "NamedSelectSource { source: %s, alias: %s, index_hint: %s }" % (join_text, alias_text, self.hint(hint))

    def hint(self, hint_spec):
        if hint_spec is None:
            return "None"
        if hint_spec[0] == "indexed_by":
            return "Some(IndexHint::IndexedBy(%s.to_string()))" % rust_string(hint_spec[1])
        return "Some(IndexHint::NotIndexed)"

    def select_body_source(self, source, alias):
        kind = source[0]
        if kind == "table":
            join_text = "select_body::JoinSource::Table(t_%s.to_ref())" % source[1]
        elif kind == "table_id":
            join_text = "select_body::JoinSource::Table(TableRef(%s.into()))" % rust_string(source[1])
        elif kind == "subsel":
            join_text = "select_body::JoinSource::Subsel(Box::new(%s))" % self.select_body(source[1])
        else:
            raise ValueError(source)
        alias_text = "None" if alias is None else "Some(%s.to_string())" % rust_string(alias)
        return "select_body::NamedSelectSource { source: %s, alias: %s }" % (join_text, alias_text)

    def select_body(self, spec):
        _, source, clauses = spec
        out = "new_select_body_from(%s)" % self.select_body_source(source, clauses.get("alias"))
        out += self.returns(clauses.get("returns", []))
        if "where" in clauses:
            out += ".where_(%s)" % self.expr(clauses["where"])
        for join_type, joined_source, joined_alias, on in clauses.get("joins", []):
            out += ".join(select_body::Join { source: Box::new(%s), type_: select_body::JoinType::%s, on: %s })" % (
                self.select_body_source(joined_source, joined_alias),
                camel(join_type),
                "None" if on is None else "Some(%s)" % self.expr(on),
            )
        if "group" in clauses:
            out += ".group(%s)" % self.exprs(clauses["group"])
        for ordered, direction in clauses.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(ordered), camel(direction))
        if "limit" in clauses:
            out += ".limit(%s)" % self.expr(clauses["limit"])
        if "offset" in clauses:
            out += ".offset(%s)" % self.expr(clauses["offset"])
        return "%s.build()" % out

    def select(self, spec):
        _, source, clauses = spec
        out = "new_select_from(%s)" % self.source(source, clauses.get("alias"), clauses.get("hint"))
        out += self.returns(clauses.get("returns", []))
        if "where" in clauses:
            out += ".where_(%s)" % self.expr(clauses["where"])
        for join_type, joined_source, joined_alias, on in clauses.get("joins", []):
            out += ".join(Join { source: %s, type_: JoinType::%s, on: %s })" % (
                self.source(joined_source, joined_alias),
                camel(join_type),
                "None" if on is None else "Some(%s)" % self.expr(on),
            )
        if "group" in clauses:
            out += ".group(%s)" % self.exprs(clauses["group"])
        for ordered, direction in clauses.get("order", []):
            out += ".order(%s, Order::%s)" % (self.expr(ordered), camel(direction))
        if "limit" in clauses:
            out += ".limit(%s)" % self.expr(clauses["limit"])
        if "offset" in clauses:
            out += ".offset(%s)" % self.expr(clauses["offset"])
        for operator, junction_body in clauses.get("junctions", []):
            out += ".junction(SelectJunction { op: SelectJunctionOperator::%s, body: %s })" % (
                camel(operator),
                self.body(junction_body),
            )
        if "with" in clauses:
            recursive, ctes = clauses["with"]
            cte_texts = []
            for cte_id, columns, body, junctions in ctes:
                column_texts = ", ".join(
                    "(%s.to_string(), %s.to_string(), %s)"
                    % (
                        rust_string(name),
                        rust_string(name),
                        "None" if type_spec is None else "Some(%s)" % self.type_(type_spec),
                    )
                    for name, type_spec in columns
                )
                junction_body = ", ".join(
                    "SelectJunction { op: SelectJunctionOperator::%s, body: %s }" % (camel(op), self.body(junction))
                    for op, junction in junctions
                )
                cte_texts.append(
                    "Cte { table_id: %s.to_string(), columns: vec![%s], body: %s, body_junctions: vec![%s] }"
                    % (rust_string(cte_id), column_texts, self.body(body), junction_body)
                )
            out += ".with(With { recursive: %s, ctes: vec![%s] })" % (
                "true" if recursive else "false",
                ", ".join(cte_texts),
            )
        tail = []
        if "having" in clauses:
            tail.append("q.q.having = Some(%s);" % self.expr(clauses["having"]))
        if clauses.get("distinct"):
            tail.append("q.q.distinct = true;")
        if tail:
            return "{ let mut q = %s; %s q }" % (out, " ".join(tail))
        return "(%s)" % out

    def query(self, spec):
        kind = spec[0]
        result_count = "QueryResCount::%s" % camel(spec[-1])
        if kind == "select":
            return '%s.build_query("q", %s)' % (self.select(spec[:3]), result_count)
        statements = []
        if kind in ("insert", "update"):
            _, table, values, clauses = spec[:4]
            value_list = "vec![%s]" % ", ".join(
                "(f_%s_%s.clone(), %s)" % (table, field, self.expr(expression)) for field, expression in values
            )
            statements.append("let mut w = new_%s(&t_%s, %s);" % (kind, table, value_list))
        else:
            _, table, clauses = spec[:3]
            statements.append("let mut w = new_delete(&t_%s);" % table)
        if kind == "insert":
            if "rows" in clauses:
                columns, rows = clauses["rows"]
                statements.append(
                    "w.q.source = InsertSource::Rows(InsertRows { columns: vec![%s], rows: vec![%s] });"
                    % (
                        ", ".join("f_%s_%s.to_ref()" % (table, column) for column in columns),
                        ", ".join(self.exprs(row) for row in rows),
                    )
                )
            if "select" in clauses:
                columns, select_spec = clauses["select"]
                statements.append(
                    "w.q.source = InsertSource::Select { columns: vec![%s], select: %s.q };"
                    % (", ".join("f_%s_%s.to_ref()" % (table, column) for column in columns), self.select(select_spec))
                )
            if "conflict" in clauses:
                conflict = clauses["conflict"]
                if conflict[0] == "do_update":
                    statements.append(
                        "w = w.on_conflict_do_update(&[%s], vec![%s]);"
                        % (
                            ", ".join("&f_%s_%s" % (table, field) for field in conflict[1]),
                            ", ".join(
                                "(f_%s_%s.clone(), %s)" % (table, field, self.expr(expression))
                                for field, expression in conflict[2]
                            ),
                        )
                    )
                elif conflict[0] == "do_nothing":
                    statements.append("w = w.on_conflict_do_nothing();")
                elif conflict[0] == "do_nothing_on":
                    statements.append(
                        "w.q.on_conflict = Some(InsertConflict::DoNothingOn { conflict: vec![%s] });"
                        % ", ".join("f_%s_%s.to_ref()" % (table, field) for field in conflict[1])
                    )
                else:
                    statements.append("w.q.on_conflict = Some(InsertConflict::%s);" % camel(conflict[0]))
        if "alias" in clauses:
            statements.append("w.q.alias = Some(%s.to_string());" % rust_string(clauses["alias"]))
        for source, alias in clauses.get("from", []):
            statements.append("w.q.from.push(%s);" % self.source(source, alias))
        for source, alias in clauses.get("using", []):
            statements.append("w.q.using.push(%s);" % self.source(source, alias))
        if "hint" in clauses:
            statements.append("w.q.index_hint = %s;" % self.hint(clauses["hint"]))
        if "where" in clauses:
            statements.append("w = w.where_(%s);" % self.expr(clauses["where"]))
        if clauses.get("returns"):
            statements.append("w = w%s;" % self.returns(clauses["returns"]))
        return '{ %s w.build_query("q", %s) }' % (" ".join(statements), result_count)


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


def sqlite_query_version(operations):
    return oracle_common.query_version(sqlite_version(operations))


def main_rust():
    return oracle_common.main_rust(
        [SQLITE_HEAD, SQLITE_QUERY_HEAD], spec, sqlite_version, sqlite_query_version, SqliteQueryRenderer()
    )
