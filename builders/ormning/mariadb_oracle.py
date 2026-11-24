"""The oracle program for good-ormning-mariadb-test.atz (see oracle.py): the crate's graph migration per version,
preceded by the per-version checks of good-ormning's `generate` (copied verbatim from good-ormning 0.8.1
`src/mariadb/mod.rs`, which the core crate doesn't have), and the statement hash `generate` stores."""

import json

from . import mariadb_spec as spec
from . import oracle_common
from .mariadb_schema import PRIMITIVE_DEBUG


def rust_string(text):
    return json.dumps(text, ensure_ascii=False).replace("\\u0001", "\\u{1}")


CHRONO_VARIANTS = {
    "date": "date_chrono",
    "datetime": "datetime_chrono",
    "time": "time_chrono",
    "timestamp": "timestamp_chrono",
}
RUST_PRIMITIVE = dict(PRIMITIVE_DEBUG, date="DateChrono", datetime="DatetimeChrono", time="TimeChrono")
ACTION = {"cascade": "Cascade", "no_action": "NoAction", "restrict": "Restrict", "set_null": "SetNull"}


def serial_expr(expression):
    kind = expression[0]
    if kind == "str":
        return "SerialExpr::LitString(%s.to_string())" % rust_string(expression[1])
    if kind in ("date", "time", "timestamp"):
        return "SerialExpr::Lit%s(%s.to_string())" % (kind.capitalize(), rust_string(expression[1]))
    if kind == "decimal":
        return "SerialExpr::LitAnyDecimal(%s.to_string())" % rust_string(expression[1])
    if kind == "null":
        return (
            "SerialExpr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })"
            % RUST_PRIMITIVE[expression[1]]
        )
    if kind == "anyint":
        return "SerialExpr::LitAnyInt(%d)" % expression[1]
    if kind in ("i16", "i32", "i64", "u32"):
        return "SerialExpr::Lit%s(%d)" % (kind.upper(), expression[1])
    if kind in ("f32", "f64"):
        return "SerialExpr::Lit%s(%r%s)" % (kind.upper(), expression[1], kind)
    if kind == "bool":
        return "SerialExpr::LitBool(%s)" % ("true" if expression[1] else "false")
    if kind == "bytes":
        return "SerialExpr::LitBytes(vec![%s])" % ", ".join(str(byte) for byte in expression[1])
    raise ValueError(expression)


def version(operations):
    out = ["{", "let v = Version::new();"]
    for operation in operations:
        kind = operation[0]
        if kind == "custom":
            _, custom_id, rust_type, base = operation
            table = "type_%s()" % CHRONO_VARIANTS.get(base[0], base[0])
            for modifier in base[1:]:
                table += "." + modifier + "()"
            out.append(
                "let c_%s = v.custom_type(%s).rust_type(%s).base_type(%s.build());"
                % (custom_id, rust_string(custom_id), rust_string(rust_type), table)
            )
        elif kind == "table":
            renamed_from = ".renamed_from(%s)" % rust_string(operation[2]) if len(operation) > 2 else ""
            out.append("let t_%s = v.table(%s)%s;" % (operation[1], rust_string(operation[1]), renamed_from))
        elif kind == "field":
            _, table, name, type_ = operation
            if type_[0].startswith("ct:"):
                field_type = "FieldTypeBuilder(c_%s.field_type())" % type_[0][3:]
            else:
                field_type = "field_%s()" % CHRONO_VARIANTS.get(type_[0], type_[0])
            renamed_from = ""
            for modifier in type_[1:]:
                if modifier == "opt":
                    field_type += ".opt()"
                elif modifier == "auto":
                    field_type += ".auto_increment()"
                elif modifier[0] == "default":
                    field_type += ".default(%s)" % serial_expr(modifier[1])
                elif modifier[0] in ("max_len", "precision", "scale"):
                    field_type += ".%s(%d)" % modifier
                elif modifier[0] == "renamed":
                    renamed_from = ".renamed_from(%s)" % rust_string(modifier[1])
                else:
                    raise ValueError(modifier)
            out.append(
                "let f_%s_%s = t_%s.field(%s, %s.build())%s;"
                % (table, name, table, rust_string(name), field_type, renamed_from)
            )
        elif kind == "index":
            _, table, name, fields, unique, renamed_from = operation
            index_kind = "unique_index" if unique else "index"
            references = ", ".join("&f_%s_%s" % (table, field) for field in fields)
            renamed_text = ".renamed_from(%s)" % rust_string(renamed_from) if renamed_from else ""
            out.append("t_%s.%s(%s, &[%s])%s;" % (table, index_kind, rust_string(name), references, renamed_text))
        elif kind == "pk":
            _, table, fields, renamed_from = operation
            references = ", ".join("&f_%s_%s" % (table, field) for field in fields)
            renamed_text = ".renamed_from(%s)" % rust_string(renamed_from) if renamed_from else ""
            out.append("t_%s.primary_key(&[%s])%s;" % (table, references, renamed_text))
        elif kind == "fk":
            _, table, name, remote, pairs, renamed_from, on_delete, on_update = operation
            references = ", ".join(
                "(&f_%s_%s, &f_%s_%s)" % (table, local_field, remote, remote_field)
                for local_field, remote_field in pairs
            )
            modifiers = ""
            if on_delete:
                modifiers += ".on_delete(ForeignKeyAction::%s)" % ACTION[on_delete]
            if on_update:
                modifiers += ".on_update(ForeignKeyAction::%s)" % ACTION[on_update]
            if renamed_from:
                modifiers += ".renamed_from(%s)" % rust_string(renamed_from)
            out.append("t_%s.foreign_key(%s, &[%s])%s;" % (table, rust_string(name), references, modifiers))
        else:
            raise ValueError(operation)
    out.append("v.build()")
    out.append("}")
    return "\n".join(out)


HEAD = r"""#![allow(unused_variables, unused_imports, unused_mut)]
use good_ormning_core::{
    graphmigrate::migrate,
    mariadb::{
        *,
        graph::utils::MariadbMigrateCtx,
        query::{delete::*, expr::*, helpers::*, insert::*, select::*, select_body::*, update::*, utils::*},
        schema::{constraint::*, field::*, table::*},
        types::*,
    },
    utils::Errs,
    QueryResCount,
};
use std::collections::{HashMap, HashSet};
use std::rc::Rc;

fn validate(errs: &Errs, path: &rpds::Vector<String>, version: &Version) {
"""

TAIL = r"""
}

fn statements_hash(migration: &[String]) -> String {
    let mut hash: u64 = 0xcbf29ce484222325;
    for statement in migration {
        for b in statement.as_bytes().iter().chain([0u8].iter()) {
            hash ^= *b as u64;
            hash = hash.wrapping_mul(0x100000001b3);
        }
    }
    return format!("{:016x}", hash);
}

fn migrate_case(name: &str, versions: Vec<Version>) {
    println!("== {}", name);
    let errs = Errs::new();
    let mut out = vec![];
    let mut prev: Option<Version> = None;
    for (i, version) in versions.into_iter().enumerate() {
        let path = rpds::vector![format!("Migration to {}", i)];
        validate(&errs, &path, &version);
        let mut names = HashMap::new();
        for (tid, t) in &version.tables {
            names.insert(tid.clone(), t.id.clone());
        }
        let mut state = MariadbMigrateCtx::new(errs.clone(), names, version.clone());
        migrate(&mut state, prev.take().map(|v| v.to_migrate_nodes()), &version.to_migrate_nodes());
        for s in &state.statements {
            out.push(format!("v{}: {}", i, s));
        }
        out.push(format!("v{} hash: {}", i, statements_hash(&state.statements)));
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


def main_rust():
    return oracle_common.main_rust([HEAD, VALIDATE, TAIL, QUERY_HEAD], spec, version, query_version, QueryRenderer())


# good-ormning 0.8.1 src/mariadb/mod.rs, the per-table checks of `generate` (verbatim)
VALIDATE = (
    r"""        for (table_id, table) in &version.tables {
            let path = path.push_back(format!("Table {}", table_id));
            let unbounded = |field: &Field| match field.type_.variant {
                Some(
                    TypeVariant::TinyText |
                    TypeVariant::Text |
                    TypeVariant::MediumText |
                    TypeVariant::TinyBlob |
                    TypeVariant::Blob |
                    TypeVariant::MediumBlob,
                ) => true,
                Some(
                    TypeVariant::Char |
                    TypeVariant::Binary |
                    TypeVariant::Mediumint |
                    TypeVariant::Timestamp |
                    TypeVariant::Year,
                ) => false,
                None => matches!(field.type_.type_.type_.type_, SimpleSimpleType::String | SimpleSimpleType::Bytes) &&
                    field.type_.max_len.is_none(),
            };
            let key_fields = |fields: Vec<&String>, what: &str| {
                for f in fields {
                    let Some(field) = table.fields.get(f) else {
                        continue;
                    };
                    if unbounded(field) {
                        errs.err(
                            &path,
                            format!(
                                "Field {} is used in {} but has no maximum length; MariaDB needs string and bytes"""
    r""" fields to have a maximum length (`max_len`) to be used in keys",
                                f,
                                what
                            ),
                        );
                    }
                }
            };
            let mut auto_fields = vec![];
            for (field_id, field) in &table.fields {
                let is_time =
                    matches!(temporal(&field.type_.type_.type_.type_), Some(Temporal::Datetime | Temporal::Time));
                let is_decimal = field.type_.type_.type_.type_ == SimpleSimpleType::Decimal;
                if let Some(precision) = field.type_.precision {
                    if is_time && precision > 6 {
                        errs.err(
                            &path,
                            format!(
                                "Field {} has precision {}, but MariaDB's maximum for datetimes and times is 6",
                                field_id,
                                precision
                            ),
                        );
                    } else if is_decimal && (precision < 1 || precision > 65) {
                        errs.err(
                            &path,
                            format!(
                                "Field {} has precision {}, but MariaDB decimals have a precision from 1 to 65",
                                field_id,
                                precision
                            ),
                        );
                    } else if !is_time && !is_decimal {
                        errs.err(
                            &path,
                            format!("Field {} has a precision but isn't a datetime, time, or decimal field", field_id),
                        );
                    }
                }
                if let Some(scale) = field.type_.scale {
                    if !is_decimal {
                        errs.err(&path, format!("Field {} has a scale but isn't a decimal field", field_id));
                    } else {
                        match field.type_.precision {
                            Some(precision) => {
                                if scale > 38 || scale > precision {
                                    errs.err(
                                        &path,
                                        format!(
                                            "Field {} has scale {}, but MariaDB decimal scales must be at most 38 and"""
    r""" at most the precision",
                                            field_id,
                                            scale
                                        ),
                                    );
                                }
                            },
                            None => {
                                errs.err(&path, format!("Field {} has a scale but no precision", field_id));
                            },
                        }
                    }
                }
                let base = &field.type_.type_.type_.type_;
                let is_int =
                    matches!(
                        base,
                        SimpleSimpleType::I8 | SimpleSimpleType::I16 | SimpleSimpleType::I32 | SimpleSimpleType::I64 |
                            SimpleSimpleType::U8 |
                            SimpleSimpleType::U16 |
                            SimpleSimpleType::U32 |
                            SimpleSimpleType::U64
                    );
                if field.type_.auto_increment {
                    if !is_int {
                        errs.err(&path, format!("Field {} is auto increment but isn't an integer field", field_id));
                    }
                    if field.type_.type_.opt {
                        errs.err(&path, format!("Field {} is auto increment but optional", field_id));
                    }
                    if field.type_.default.is_some() {
                        errs.err(&path, format!("Field {} is auto increment but has a default", field_id));
                    }
                    auto_fields.push(field_id.clone());
                }
                let variant_ok = match &field.type_.variant {
                    None => true,
                    Some(TypeVariant::Mediumint) => matches!(base, SimpleSimpleType::I32 | SimpleSimpleType::U32),
                    Some(TypeVariant::Year) => *base == SimpleSimpleType::U16,
                    Some(TypeVariant::Timestamp) => temporal(base) == Some(Temporal::Datetime),
                    Some(TypeVariant::Char | TypeVariant::TinyText | TypeVariant::Text | TypeVariant::MediumText) => {
                        *base == SimpleSimpleType::String
                    },
                    Some(
                        TypeVariant::Binary | TypeVariant::TinyBlob | TypeVariant::Blob | TypeVariant::MediumBlob,
                    ) => {
                        *base == SimpleSimpleType::Bytes
                    },
                };
                if !variant_ok {
                    errs.err(
                        &path,
                        format!(
                            "Field {} has variant {:?} which doesn't match its type",
                            field_id,
                            field.type_.variant
                        ),
                    );
                }
                match &field.type_.variant {
                    Some(TypeVariant::Char | TypeVariant::Binary) => {
                        if field.type_.max_len.map(|l| l > 255).unwrap_or(false) {
                            errs.err(
                                &path,
                                format!("Field {} is fixed length, which MariaDB limits to 255", field_id),
                            );
                        }
                    },
                    None => {
                        if field.type_.max_len.is_some() &&
                            !matches!(base, SimpleSimpleType::String | SimpleSimpleType::Bytes) {
                            errs.err(
                                &path,
                                format!("Field {} has a max length but isn't a string or bytes field", field_id),
                            );
                        }
                    },
                    _ => {
                        if field.type_.max_len.is_some() {
                            errs.err(
                                &path,
                                format!(
                                    "Field {} has a max length, but its type ({:?}) doesn't take one",
                                    field_id,
                                    field.type_.variant
                                ),
                            );
                        }
                    },
                }
            }
            if auto_fields.len() > 1 {
                errs.err(
                    &path,
                    format!("MariaDB only allows one auto increment field per table, but this has {:?}", auto_fields),
                );
            }
            let mut keyed_first = HashSet::new();
            for c in table.constraints.values() {
                match &c.type_ {
                    ConstraintType::PrimaryKey(x) => {
                        key_fields(x.fields.iter().collect(), &format!("primary key {}", c.id));
                        if let Some(f) = x.fields.first() {
                            keyed_first.insert(f.clone());
                        }
                    },
                    ConstraintType::ForeignKey(x) => {
                        key_fields(x.fields.iter().map(|(l, _)| l).collect(), &format!("foreign key {}", c.id));
                        if x.on_delete == Some(ForeignKeyAction::SetNull) ||
                            x.on_update == Some(ForeignKeyAction::SetNull) {
                            for (l, _) in &x.fields {
                                if table.fields.get(l).map(|f| !f.type_.type_.opt).unwrap_or(false) {
                                    errs.err(
                                        &path,
                                        format!(
                                            "Foreign key {} sets field {} to null, but the field isn't optional",
                                            c.id,
                                            l
                                        ),
                                    );
                                }
                            }
                        }
                        if let Some(remote_table) = version.tables.get(&x.remote_table) {
                            for (_, r) in &x.fields {
                                if let Some(field) = remote_table.fields.get(r) {
                                    if unbounded(field) {
                                        errs.err(
                                            &path,
                                            format!(
                                                "Foreign key {} references field {}.{} which has no maximum length;"""
    r""" MariaDB needs string and bytes fields to have a maximum length (`max_len`) to be used in keys",
                                                c.id,
                                                x.remote_table,
                                                r
                                            ),
                                        );
                                    }
                                }
                            }
                        }
                    },
                }
            }
            for i in table.indices.values() {
                if !i.unique {
                    key_fields(i.fields.iter().collect(), &format!("index {}", i.id));
                }
                if let Some(f) = i.fields.first() {
                    keyed_first.insert(f.clone());
                }
            }
            for f in &auto_fields {
                if !keyed_first.contains(f) {
                    errs.err(
                        &path,
                        format!(
                            "MariaDB requires auto increment fields to be the first field in the primary key or an"""
    r""" index, but {} isn't",
                            f
                        ),
                    );
                }
            }
        }
"""
)


def camel(name):
    return "".join(expression.capitalize() for expression in name.split("_"))


def rust_boolean(value):
    return "true" if value else "false"


class QueryRenderer:
    """Rust expressions for the spec's query cases."""

    rust_string = staticmethod(rust_string)
    box = oracle_common.box
    option_box = oracle_common.option_box
    option_string = oracle_common.option_string
    exprs = oracle_common.exprs
    orders = oracle_common.orders
    bound = oracle_common.bound
    returns = oracle_common.returns
    body = oracle_common.body
    with_ = oracle_common.with_

    def source(self, source, alias):
        if source[0] == "unnest":
            _, name, types, ordinality, columns = source
            join_text = (
                "JoinSource::Unnest { param: %s.to_string(), types: %s, with_ordinality: %s, columns: vec![%s] }"
                % (
                    rust_string(name),
                    self.types(types),
                    rust_boolean(ordinality),
                    ", ".join("%s.to_string()" % rust_string(column) for column in columns),
                )
            )
        else:
            join_text = oracle_common.join_source(self, source)
        return "NamedSelectSource { source: %s, alias: %s }" % (join_text, self.option_string(alias))

    def type_(self, type_spec):
        if type_spec[0].startswith("ct:"):
            out = "c_%s.field_type().type_" % type_spec[0][3:]
            if "opt" in type_spec[1:]:
                out = "{ let mut t = %s; t.opt = true; t }" % out
            return out
        return oracle_common.primitive_type(type_spec, CHRONO_VARIANTS)

    def types(self, type_specs):
        return "vec![%s]" % ", ".join(self.type_(type_spec) for type_spec in type_specs)

    def function(self, name, arguments):
        if name in ("avg", "sum", "max", "min", "count", "count_distinct", "length", "abs", "values"):
            return "fn_%s(%s)" % (name, self.expr(arguments[0]))
        if name in ("row_number", "rank", "dense_rank"):
            return "fn_%s()" % name
        if name in ("and", "or"):
            return "expr_%s(%s)" % (name, self.exprs(arguments[0]))
        if name in ("coalesce", "mod"):
            return "fn_%s(%s)" % (name, self.exprs(arguments[0]))
        if name == "nullif":
            return "fn_nullif(%s, %s)" % (self.expr(arguments[0]), self.expr(arguments[1]))
        if name == "if":
            return "fn_if(%s, %s, %s)" % tuple(self.expr(argument) for argument in arguments[:3])
        if name == "str_to_str":
            return "fn_str_to_str(%s, %s)" % (rust_string(arguments[0]), self.expr(arguments[1]))
        if name == "fixed":
            return "fn_fixed(%s, %s, SimpleSimpleType::%s, FnOpt::%s)" % (
                rust_string(arguments[0]),
                self.exprs(arguments[1]),
                RUST_PRIMITIVE[arguments[2]],
                camel(arguments[3]),
            )
        if name == "string":
            return "fn_string(%s, %s, FnOpt::%s)" % (
                rust_string(arguments[0]),
                self.exprs(arguments[1]),
                camel(arguments[2]),
            )
        if name in ("same_as_first", "greatest_least", "window_value", "date_add"):
            return "fn_%s(%s, %s)" % (name, rust_string(arguments[0]), self.exprs(arguments[1]))
        if name in ("eq_field", "gt_field", "gte_field", "lt_field", "lte_field", "in_field", "field_param"):
            return "%s(%s, &f_%s_%s)" % (name, rust_string(arguments[0]), arguments[1], arguments[2])
        raise ValueError(name)

    def window_spec(self, base, partition, order, frame_spec):
        if frame_spec is None:
            frame = "None"
        else:
            frame_type, start, end = frame_spec
            frame = "Some(WindowFrame { type_: WindowFrameType::%s, start: %s, end: %s })" % (
                camel(frame_type),
                self.bound(start),
                "None" if end is None else "Some(%s)" % self.bound(end),
            )
        return "WindowSpec { base: %s, partition_by: %s, order_by: %s, frame: %s }" % (
            self.option_string(base),
            self.exprs(partition),
            self.orders(order),
            frame,
        )

    def expr(self, expression):
        kind = expression[0]
        if kind in ("i16", "i32", "i64", "u32", "u64"):
            return "Expr::Lit%s(%d)" % (kind.upper(), expression[1])
        if kind == "anyint":
            return "Expr::LitAnyInt(%d)" % expression[1]
        if kind in ("f32", "f64", "anyfloat"):
            return "Expr::%s(%r)" % (
                {"f32": "LitF32", "f64": "LitF64", "anyfloat": "LitAnyFloat"}[kind],
                float(expression[1]),
            )
        if kind == "str":
            return "Expr::LitString(%s.to_string())" % rust_string(expression[1])
        if kind in ("date", "time", "timestamp"):
            return "Expr::Lit%s(%s.to_string())" % (kind.capitalize(), rust_string(expression[1]))
        if kind == "decimal":
            return "Expr::LitAnyDecimal(%s.to_string())" % rust_string(expression[1])
        if kind == "datetime":
            return (
                "Expr::LitDatetimeChrono(chrono::DateTime::from_timestamp_micros(%d).unwrap().naive_utc())"
                % expression[1]
            )
        if kind == "bool":
            return "Expr::LitBool(%s)" % rust_boolean(expression[1])
        if kind == "bytes":
            return "Expr::LitBytes(vec![%s])" % ", ".join(str(byte) for byte in expression[1])
        if kind == "null":
            return (
                "Expr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })"
                % RUST_PRIMITIVE[expression[1]]
            )
        if kind == "field":
            return "Expr::Field(f_%s_%s.to_ref())" % (expression[1], expression[2])
        if kind == "fref":
            return "Expr::Field(FieldRef { table_id: %s.into(), field_id: %s.into() })" % (
                rust_string(expression[1]),
                rust_string(expression[2]),
            )
        if kind == "param":
            return "Expr::Param { name: %s.into(), type_: %s }" % (
                rust_string(expression[1]),
                self.type_(expression[2]),
            )
        if kind == "plist":
            return "Expr::ParamList { name: %s.into(), types: %s }" % (
                rust_string(expression[1]),
                self.types(expression[2]),
            )
        if kind == "bin":
            return "Expr::BinOp { left: %s, op: BinOp::%s, right: %s }" % (
                self.box(expression[2]),
                camel(expression[1]),
                self.box(expression[3]),
            )
        if kind == "chain":
            return "Expr::BinOpChain { op: BinOp::%s, exprs: %s }" % (camel(expression[1]), self.exprs(expression[2]))
        if kind == "prefix":
            return "Expr::PrefixOp { op: PrefixOp::%s, right: %s }" % (camel(expression[1]), self.box(expression[2]))
        if kind == "array":
            return "Expr::LitArray(%s)" % self.exprs(expression[1])
        if kind == "paren":
            return "Expr::Paren(%s)" % self.box(expression[1])
        if kind == "star":
            return "Expr::Star"
        if kind == "between":
            return "Expr::Between { e: %s, negated: %s, low: %s, high: %s }" % (
                self.box(expression[1]),
                rust_boolean(expression[2]),
                self.box(expression[3]),
                self.box(expression[4]),
            )
        if kind == "like":
            return "Expr::Like { expr: %s, negated: %s, pattern: %s, escape: %s }" % (
                self.box(expression[1]),
                rust_boolean(expression[2]),
                self.box(expression[3]),
                self.option_box(expression[4]),
            )
        if kind == "case":
            conditions = "vec![%s]" % ", ".join(
                "(%s, %s)" % (self.expr(condition), self.expr(result)) for condition, result in expression[2]
            )
            return "Expr::Case { operand: %s, conditions: %s, else_: %s }" % (
                self.option_box(expression[1]),
                conditions,
                self.option_box(expression[3]),
            )
        if kind == "cast":
            return "Expr::Cast { expr: %s, type_: %s, type_args: vec![%s] }" % (
                self.box(expression[1]),
                self.type_(expression[2]),
                ", ".join(str(type_argument) for type_argument in expression[3]),
            )
        if kind == "collate":
            return "Expr::Collate(%s, %s.to_string())" % (self.box(expression[1]), rust_string(expression[2]))
        if kind == "exists":
            return "Expr::Exists(Box::new(%s.q))" % self.select(expression[1])
        if kind == "subsel":
            return "Expr::Select(Box::new(%s.q))" % self.select(expression[1])
        if kind == "extract":
            return "Expr::Extract { unit: %s.to_string(), expr: %s }" % (
                rust_string(expression[1]),
                self.box(expression[2]),
            )
        if kind == "interval":
            return "Expr::Interval { value: %s, unit: %s.to_string() }" % (
                self.box(expression[1]),
                rust_string(expression[2]),
            )
        if kind == "group_concat":
            _, distinct, arguments, orders, separator, limit = expression
            return "Expr::GroupConcat { distinct: %s, args: %s, order_by: %s, separator: %s, limit: %s }" % (
                rust_boolean(distinct),
                self.exprs(arguments),
                self.orders(orders),
                self.option_string(separator),
                self.option_box(limit),
            )
        if kind == "trim":
            return "Expr::Trim { where_: %s, what: %s, expr: %s }" % (
                "None" if expression[1] is None else "Some(TrimWhere::%s)" % camel(expression[1]),
                self.option_box(expression[2]),
                self.box(expression[3]),
            )
        if kind == "window":
            over = expression[2]
            if over[0] == "named":
                over_text = "WindowOver::Named(%s.to_string())" % rust_string(over[1])
            else:
                over_text = "WindowOver::Spec(%s)" % self.window_spec(*over[1:])
            return "Expr::Window { expr: %s, over: %s }" % (self.box(expression[1]), over_text)
        if kind == "call":
            _, function_name, arguments, result_type, distinct = expression
            return (
                "Expr::Call { func: %s.to_string(), args: %s, compute_type: ComputeType(Rc::new(move |_, _, _| "
                "ExprType(vec![(ExprValName::empty(), %s)]))), distinct: %s }"
                % (rust_string(function_name), self.exprs(arguments), self.type_(result_type), rust_boolean(distinct))
            )
        if kind == "fn":
            return self.function(expression[1], expression[2:])
        raise ValueError(expression)

    def join(self, join_spec):
        join_type, joined_source, joined_alias, condition = join_spec
        if condition is None:
            condition_text = "None"
        elif condition[0] == "on":
            condition_text = "Some(JoinCondition::On(%s))" % self.expr(condition[1])
        elif condition[0] == "using":
            condition_text = "Some(JoinCondition::Using(vec![%s]))" % ", ".join(
                "%s.to_string()" % rust_string(using_field) for using_field in condition[1]
            )
        else:
            condition_text = "Some(JoinCondition::Natural)"
        return "Join { source: Box::new(%s), type_: JoinType::%s, condition: %s }" % (
            self.source(joined_source, joined_alias),
            camel(join_type),
            condition_text,
        )

    def joins(self, clauses):
        return "".join(".join(%s)" % self.join(join_spec) for join_spec in clauses.get("joins", []))

    def junctions(self, clauses):
        return [
            "q.q.junctions.push(SelectJunction { op: SelectJunctionOperator::%s, body: %s });"
            % (camel(operator), self.body(junction_body))
            for operator, junction_body in clauses.get("junctions", [])
        ]

    def common(self, clauses):
        out = self.returns(clauses.get("returns", []))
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
        tail = self.junctions(clauses)
        if "having" in clauses:
            tail.append("q.q.having = Some(%s);" % self.expr(clauses["having"]))
        if clauses.get("distinct"):
            tail.append("q.q.distinct = true;")
        return out, tail

    def select_body(self, spec):
        _, source, clauses = spec
        if clauses.get("new"):
            out = "new_select_body(&t_%s)" % source[1]
        else:
            out = "sb_from(%s)" % self.source(source, clauses.get("alias"))
        more, tail = self.common(clauses)
        return "{ let mut q = %s%s; %s q.build() }" % (out, more, " ".join(tail))

    def select(self, spec):
        _, source, clauses = spec
        if clauses.get("new"):
            out = "new_select(&t_%s)" % source[1]
        else:
            out = "new_select_from(%s)" % self.source(source, clauses.get("alias"))
        more, tail = self.common(clauses)
        out += more
        if "with_" in clauses:
            out += ".with(%s)" % self.with_(clauses["with_"])
        if "fetch" in clauses:
            quantity, ties = clauses["fetch"]
            tail.append(
                "q.q.fetch = Some(SelectFetch { quantity: %s, with_ties: %s });"
                % ("None" if quantity is None else "Some(%s)" % self.expr(quantity), rust_boolean(ties))
            )
        if "lock" in clauses:
            tail.append("q.q.lock = Some(SelectLock::%s);" % camel(clauses["lock"]))
        if "first" in clauses:
            tail.append("q.q.first = Some(Box::new(%s.q));" % self.select(clauses["first"]))
        for name, base, partition, order, frame_spec in clauses.get("windows", []):
            tail.append(
                "q.q.windows.push((%s.to_string(), %s));"
                % (rust_string(name), self.window_spec(base, partition, order, frame_spec))
            )
        if tail:
            return "{ let mut q = %s; %s q }" % (out, " ".join(tail))
        return "(%s)" % out

    def fields(self, table, names):
        return ", ".join("f_%s_%s.to_ref()" % (table, column) for column in names)

    def values(self, table, values):
        out = []
        for value in values:
            if len(value) == 3:
                out.append("set_field(%s, &f_%s_%s)" % (rust_string(value[1]), table, value[2]))
            else:
                out.append("(f_%s_%s.clone(), %s)" % (table, value[0], self.expr(value[1])))
        return "vec![%s]" % ", ".join(out)

    def query(self, spec):
        kind = spec[0]
        if kind == "update":
            return '%s.build_query("q")' % self.write(spec)
        result_count = "QueryResCount::%s" % camel(spec[-1])
        clauses = spec[2] if kind == "select" else spec[-2]
        rendered = self.select(spec[:3]) if kind == "select" else self.write(spec)
        if "res_name" in clauses:
            return '%s.build_query_named_res("q", %s, %s)' % (rendered, result_count, rust_string(clauses["res_name"]))
        return '%s.build_query("q", %s)' % (rendered, result_count)

    def write(self, spec):
        kind = spec[0]
        statements = []
        if kind in ("insert", "update"):
            _, table, values, clauses = spec[:4]
            statements.append("let mut w = new_%s(&t_%s, %s);" % (kind, table, self.values(table, values)))
        else:
            _, table, clauses = spec[:3]
            statements.append("let mut w = new_delete(&t_%s);" % table)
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
        if clauses.get("ignore"):
            statements.append("w = w.ignore();")
        if clauses.get("replace"):
            statements.append("w = w.replace();")
        if "dku" in clauses:
            statements.append("w = w.on_duplicate_key_update(%s);" % self.values(table, clauses["dku"]))
        if "alias" in clauses:
            statements.append("w.q.alias = Some(%s.to_string());" % rust_string(clauses["alias"]))
        for join_spec in clauses.get("joins", []):
            statements.append("w = w.join(%s);" % self.join(join_spec))
        for target in clauses.get("targets", []):
            statements.append("w.q.targets.push(%s.to_string());" % rust_string(target))
        if "where" in clauses:
            statements.append("w = w.where_(%s);" % self.expr(clauses["where"]))
        for ordered, direction in clauses.get("order", []):
            statements.append("w = w.order(%s, Order::%s);" % (self.expr(ordered), camel(direction)))
        if "limit" in clauses:
            statements.append("w = w.limit(%s);" % self.expr(clauses["limit"]))
        if clauses.get("returns"):
            statements.append("w = w%s;" % self.returns(clauses["returns"]))
        return "{ %s w }" % " ".join(statements)


QUERY_HEAD = (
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

fn str_lits(s: &str) -> Vec<String> {
    let mut out = vec![];
    let mut cur: Option<String> = None;
    for ch in s.chars() {
        match (&mut cur, ch) {
            (None, '"') => cur = Some(String::new()),
            (Some(c), '"') => {
                out.push(c.clone());
                cur = None;
            },
            (Some(c), x) => c.push(x),
            _ => { },
        }
    }
    return out;
}

fn query_case(name: &str, version: Version, q: Query) {
    println!("== {}", name);
    let mut lookup: HashMap<TableRef, MariadbTableInfo> = HashMap::new();
    for (table_id, table) in &version.tables {
        let mut fields = HashMap::new();
        for (field_id, field) in &table.fields {
            fields.insert(FieldRef { table_id: table_id.clone(), field_id: field_id.clone() }, MariadbFieldInfo {
                sql_name: field.id.clone(),
                type_: field.type_.type_.clone(),
                has_default: field.type_.auto_increment || field.type_.default.is_some(),
            });
        }
        lookup.insert(TableRef(table_id.clone()), MariadbTableInfo { sql_name: table.id.clone(), fields: fields });
    }
    let errs = Errs::new();
    let mut ctx = MariadbQueryCtx::new(errs.clone(), lookup);
    let path = rpds::vector![format!("Query {}", q.name)];
    let res = q.body.build(&mut ctx, &path, q.res_count.clone());
    let mut out = vec![];
    for (i, part) in res.1.to_string().split(PARAM_MARKER).enumerate() {
        if i % 2 == 0 {
            out.push(format!("sql: {}", part));
            continue;
        }
        if let Some(index) = part.strip_prefix(PARAM_TABLE) {
            let arg = ctx.query_args[index.parse::<usize>().unwrap()].to_string();
            let (n, vals) =
                ctx.list_params.iter().map(|(k, v)| (k.clone(), v.1.to_string())).find(|(_, v)|"""
    r""" arg.starts_with(v)).unwrap();
            let rest = &arg[vals.len()..];
            let open2 = rest[rest.find(']').unwrap()..].find('[').unwrap() + rest.find(']').unwrap();
            out.push(format!("sql table: {} {}", n, rest.trim_end().ends_with("true")));
            for t in str_lits(&rest[..open2]) {
                out.push(format!("sql table template: {}", t));
            }
            for t in str_lits(&rest[open2..]) {
                out.push(format!("sql table name: {}", t));
            }
            continue;
        }
        if let Some(index) = part.strip_prefix(PARAM_LIST) {
            let arg = ctx.query_args[index.parse::<usize>().unwrap()].to_string();
            let (n, vals) =
                ctx.list_params.iter().map(|(k, v)| (k.clone(), v.1.to_string())).find(|(_, v)|"""
    r""" arg.starts_with(v)).unwrap();
            let rest = &arg[vals.len()..];
            let width = rest.trim_end().rsplit(' ').next().unwrap().trim_end_matches("usize").to_string();
            out.push(format!("sql list: {} {} {}", n, str_lits(rest)[0], width));
            continue;
        }
        let arg = ctx.query_args[part.parse::<usize>().unwrap()].to_string();
        let n = ctx.rust_arg_lookup.iter().find(|(_, v)| v.1.to_string() == arg).unwrap().0.clone();
        out.push(format!("sql arg: {}", n));
    }
    for (n, _) in &ctx.rust_args {
        if let Some((t, _)) = ctx.rust_arg_lookup.get(n) {
            out.push(format!("arg: {}: {:?}", n, t));
        } else {
            out.push(format!("arg list: {}", n));
            for t in &ctx.list_params.get(n).unwrap().0 {
                out.push(format!("arg list type: {:?}", t));
            }
        }
    }
    let mut seen = std::collections::HashSet::new();
    let single = res.0.0.len() == 1 && q.res_name.is_none();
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
        out.push(format!("ret: {}: {:?}", k.id, v));
    }
    match errs.raise() {
        Ok(()) => {
            for l in out {
                println!("{}", l.replace("Chrono", ""));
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


def query_version(operations):
    return oracle_common.query_version(version(operations))
