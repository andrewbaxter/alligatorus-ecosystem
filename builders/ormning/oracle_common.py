"""Rust-text helpers shared by the `<dialect>_oracle.py` programs (see oracle.py). The methods (functions taking
`self`) are bound as class attributes of the dialects' query renderers, which provide `rust_string` (the dialect's
string literal), `expr`, `select`, `select_body`, `write` and `type_`; `PRIMITIVE_RUST`, `FIELD_FUNCTION_CHRONO`,
`version` and `expr` are the sqlite and pg ones (their crates share `SimpleSimpleType` and the expression tree core)."""

import json


def rust_string(text):
    """A Rust string literal (sqlite, pg)."""
    return json.dumps(text)


def rust_boolean(value):
    return "true" if value else "false"


def camel(name):
    return {"ilike": "ILike"}.get(name, "".join(part.capitalize() for part in name.split("_")))


# sqlite, pg: the spec primitives' `SimpleSimpleType` variants and the type/field constructors of the chrono time types
PRIMITIVE_RUST = {
    "auto": "Auto",
    "bool": "Bool",
    "bytes": "Bytes",
    "f32": "F32",
    "f64": "F64",
    "i16": "I16",
    "i32": "I32",
    "i64": "I64",
    "str": "String",
    "u32": "U32",
    "utctime_s": "UtcTimeSChrono",
    "utctime_ms": "UtcTimeMsChrono",
}
FIELD_FUNCTION_CHRONO = {"utctime_s": "utctime_s_chrono", "utctime_ms": "utctime_ms_chrono"}


def primitive_type(type_spec, functions):
    """The built `Type` of the type spec `type_spec` over a primitive (`functions` renaming some primitives'
    constructors)."""
    out = "type_%s()" % functions.get(type_spec[0], type_spec[0])
    for modifier in type_spec[1:]:
        out += ".%s()" % modifier
    return out + ".build()"


def renamed(string_literal, renamed_from):
    return ".renamed_from(%s)" % string_literal(renamed_from) if renamed_from else ""


def version(operations, serial_expr, extra_operations):
    """A Rust block making the version of the operations (sqlite, pg); `serial_expr` renders migration fill exprs,
    `extra_operations` maps the dialect's further operation kinds to their statement renderers."""
    out = ["{", "let v = Version::new();"]
    for operation in operations:
        kind = operation[0]
        if kind == "custom":
            custom_id, custom_name, base = operation[1:4]
            renamed_from = renamed(rust_string, operation[4] if len(operation) > 4 else None)
            out.append(
                "let c_%s = v.custom_type(%s).rust_type(%s).base_type(type_%s().build())%s;"
                % (
                    custom_id,
                    rust_string(custom_id),
                    rust_string(custom_name),
                    FIELD_FUNCTION_CHRONO.get(base, base),
                    renamed_from,
                )
            )
        elif kind == "table":
            renamed_from = renamed(rust_string, operation[2] if len(operation) > 2 else None)
            out.append("let t_%s = v.table(%s)%s;" % (operation[1], rust_string(operation[1]), renamed_from))
        elif kind == "field":
            _, table, name, type_ = operation
            if type_[0].startswith("ct:"):
                field_type = "FieldTypeBuilder(c_%s.field_type())" % type_[0][3:]
            else:
                field_type = "field_%s()" % FIELD_FUNCTION_CHRONO.get(type_[0], type_[0])
            renamed_from = ""
            for modifier in type_[1:]:
                if modifier == "opt":
                    field_type += ".opt()"
                elif modifier[0] == "fill":
                    field_type += ".migrate_fill(%s)" % serial_expr(modifier[1])
                elif modifier[0] == "renamed":
                    renamed_from = renamed(rust_string, modifier[1])
            out.append(
                "let f_%s_%s = t_%s.field(%s, %s.build())%s;"
                % (table, name, table, rust_string(name), field_type, renamed_from)
            )
        elif kind == "index":
            _, table, name, fields, unique, renamed_from = operation
            index_kind = "unique_index" if unique else "index"
            references = ", ".join("&f_%s_%s" % (table, field) for field in fields)
            out.append(
                "t_%s.%s(%s, &[%s])%s;"
                % (table, index_kind, rust_string(name), references, renamed(rust_string, renamed_from))
            )
        elif kind == "pk":
            _, table, name, fields, renamed_from = operation
            references = ", ".join("&f_%s_%s" % (table, field) for field in fields)
            out.append(
                "t_%s.primary_key(%s, &[%s])%s;"
                % (table, rust_string(name), references, renamed(rust_string, renamed_from))
            )
        elif kind == "fk":
            _, table, name, remote, pairs, renamed_from = operation
            references = ", ".join(
                "(&f_%s_%s, &f_%s_%s)" % (table, local_field, remote, remote_field)
                for local_field, remote_field in pairs
            )
            out.append(
                "t_%s.foreign_key(%s, &[%s])%s;"
                % (table, rust_string(name), references, renamed(rust_string, renamed_from))
            )
        else:
            out.append(extra_operations[kind](operation))
    out.append("v.build()")
    out.append("}")
    return "\n".join(out)


def query_version(version_):
    """The statements of the version block `version_` (a `version` text) without the block (handles stay bound)."""
    body = version_.split("\n")[1:-2]
    return "\n".join(body)


def main_rust(heads, spec, version_of, query_version_of, renderer):
    """The program: `heads` (the preamble texts), a `migrate_case` per spec migration (`version_of(operations)` per
    version) and a `query_case` per spec query (`query_version_of(operations)` statements, the query rendered by
    `renderer`)."""
    out = [*heads, "fn main() {"]
    for name, versions in spec.migrations():
        out.append(
            "migrate_case(%s, vec![%s]);"
            % (renderer.rust_string(name), ", ".join(version_of(version_operations) for version_operations in versions))
        )
    for name, operations, query_spec in spec.QUERIES:
        out.append("{")
        out.append(query_version_of(operations))
        out.append("let query = %s;" % renderer.query(query_spec))
        out.append("query_case(%s, v.build(), query);" % renderer.rust_string(name))
        out.append("}")
    out.append("}")
    return "\n".join(out)


# ---- query renderer methods


def type_(self, type_spec):
    """The `Type` of the type spec `type_spec` (sqlite, pg): a custom type's by the renderer's
    `custom_type(id, modifiers)`."""
    if type_spec[0].startswith("ct:"):
        return self.custom_type(type_spec[0][3:], type_spec[1:])
    return primitive_type(type_spec, FIELD_FUNCTION_CHRONO)


def box(self, expression):
    return "Box::new(%s)" % self.expr(expression)


def option_box(self, expression):
    return "None" if expression is None else "Some(%s)" % self.box(expression)


def exprs(self, expressions):
    return "vec![%s]" % ", ".join(self.expr(expression) for expression in expressions)


def orders(self, orderings):
    return "vec![%s]" % ", ".join(
        "(%s, Order::%s)" % (self.expr(ordered), camel(direction)) for ordered, direction in orderings
    )


def option_string(self, text):
    """An `Option<String>`."""
    return "None" if text is None else "Some(%s.to_string())" % self.rust_string(text)


def field_reference(self, table, field):
    return "FieldRef { table_id: %s.into(), field_id: %s.into() }" % (self.rust_string(table), self.rust_string(field))


def bound(self, frame_bound):
    if frame_bound[0] in ("preceding", "following"):
        return "WindowFrameBound::%s(%s)" % (camel(frame_bound[0]), self.box(frame_bound[1]))
    return "WindowFrameBound::%s" % camel(frame_bound[0])


def body(self, spec):
    """A query body of a select, select body or statement spec."""
    if spec[0] == "select_body":
        return "Box::new(%s)" % self.select_body(spec)
    if spec[0] in ("insert", "update", "delete"):
        return "Box::new(%s.q)" % self.write(spec)
    return "Box::new(%s.q)" % self.select(spec)


def with_(self, with_spec):
    recursive, ctes = with_spec
    cte_texts = []
    for cte_id, columns, body_ in ctes:
        column_texts = ", ".join(
            "(%s.to_string(), %s.to_string(), %s)"
            % (
                self.rust_string(name),
                self.rust_string(name),
                "None" if type_spec is None else "Some(%s)" % self.type_(type_spec),
            )
            for name, type_spec in columns
        )
        cte_texts.append(
            "Cte { table_id: %s.to_string(), columns: vec![%s], body: %s }"
            % (self.rust_string(cte_id), column_texts, self.body(body_))
        )
    return "With { recursive: %s, ctes: vec![%s] }" % (rust_boolean(recursive), ", ".join(cte_texts))


def returns(self, returned):
    out = ""
    for item in returned:
        if item[0] == "field":
            out += ".return_field(&f_%s_%s)" % (item[1], item[2])
        elif item[0] == "fields":
            out += ".return_fields(&[%s])" % ", ".join("&f_%s_%s" % (item[1], field) for field in item[2])
        elif item[0] == "expr":
            out += ".return_(%s)" % self.expr(item[1])
        elif item[0] == "named":
            out += ".return_named(%s, %s)" % (self.rust_string(item[1]), self.expr(item[2]))
        else:
            out += ".return_(%s)" % self.expr(item)
    return out


def join_source(self, source):
    """The `JoinSource` of the kinds every dialect has (table, table id, empty, subselect)."""
    kind = source[0]
    if kind == "table":
        return "JoinSource::Table(t_%s.to_ref())" % source[1]
    if kind == "table_id":
        return "JoinSource::Table(TableRef(%s.into()))" % self.rust_string(source[1])
    if kind == "empty":
        return "JoinSource::Empty"
    if kind == "subsel":
        return "JoinSource::Subsel(Box::new(%s.q))" % self.select(source[1])
    raise ValueError(source)


def function(self, name, arguments):
    """A helpers.rs function call, of the functions sqlite and pg share."""
    string_literal = self.rust_string
    if name in ("max", "min", "sum", "avg", "count", "count_distinct", "length", "abs"):
        return "fn_%s(%s)" % (name, self.expr(arguments[0]))
    if name in ("row_number", "rank", "dense_rank"):
        return "fn_%s()" % name
    if name == "coalesce":
        return "fn_coalesce(%s)" % self.exprs(arguments[0])
    if name == "nullif":
        return "fn_nullif(%s, %s)" % (self.expr(arguments[0]), self.expr(arguments[1]))
    if name == "str_to_str":
        return "fn_str_to_str(%s, %s)" % (string_literal(arguments[0]), self.expr(arguments[1]))
    if name == "fixed":
        return "fn_fixed(%s, %s, SimpleSimpleType::%s, FnOpt::%s)" % (
            string_literal(arguments[0]),
            self.exprs(arguments[1]),
            PRIMITIVE_RUST[arguments[2]],
            camel(arguments[3]),
        )
    if name == "same_as_first":
        return "fn_same_as_first(%s, %s)" % (string_literal(arguments[0]), self.exprs(arguments[1]))
    raise ValueError(name)


def expr(self, expression):
    """An `Expr` of the kinds sqlite and pg share."""
    string_literal = self.rust_string
    kind = expression[0]
    literals = {
        "i16": "LitI16",
        "i32": "LitI32",
        "i64": "LitI64",
        "u32": "LitU32",
        "auto": "LitAuto",
        "anyint": "LitAnyInt",
    }
    if kind in literals:
        return "Expr::%s(%d)" % (literals[kind], expression[1])
    if kind in ("f32", "f64", "anyfloat"):
        return "Expr::%s(%r)" % (
            {"f32": "LitF32", "f64": "LitF64", "anyfloat": "LitAnyFloat"}[kind],
            float(expression[1]),
        )
    if kind == "str":
        return "Expr::LitString(%s.to_string())" % string_literal(expression[1])
    if kind == "bool":
        return "Expr::LitBool(%s)" % rust_boolean(expression[1])
    if kind == "bytes":
        return "Expr::LitBytes(vec![%s])" % ", ".join(str(byte) for byte in expression[1])
    if kind == "null":
        return "Expr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })" % PRIMITIVE_RUST[expression[1]]
    if kind == "field":
        return "Expr::Field(f_%s_%s.to_ref())" % (expression[1], expression[2])
    if kind == "fref":
        return "Expr::Field(%s)" % self.field_reference(expression[1], expression[2])
    if kind == "param":
        return "Expr::Param { name: %s.into(), type_: %s }" % (string_literal(expression[1]), self.type_(expression[2]))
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
    if kind == "between":
        return "Expr::Between { e: %s, negated: %s, low: %s, high: %s }" % (
            self.box(expression[1]),
            rust_boolean(expression[2]),
            self.box(expression[3]),
            self.box(expression[4]),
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
        return "Expr::Cast(%s, %s)" % (self.box(expression[1]), self.type_(expression[2]))
    if kind == "collate":
        return "Expr::Collate(%s, %s.to_string())" % (self.box(expression[1]), string_literal(expression[2]))
    if kind == "exists":
        return "Expr::Exists(Box::new(%s.q))" % self.select(expression[1])
    if kind == "subsel":
        return "Expr::Select(Box::new(%s.q))" % self.select(expression[1])
    if kind == "fn":
        return self.function(expression[1], expression[2:])
    if kind == "window":
        if expression[4] is None:
            frame = "None"
        else:
            frame_type, start, end, exclude = expression[4]
            frame = "Some(WindowFrame { type_: WindowFrameType::%s, start: %s, end: %s, exclude: %s })" % (
                camel(frame_type),
                self.bound(start),
                "None" if end is None else "Some(%s)" % self.bound(end),
                "None" if exclude is None else "Some(WindowFrameExclude::%s)" % camel(exclude),
            )
        return "Expr::Window { expr: %s, partition_by: %s, order_by: %s, frame: %s }" % (
            self.box(expression[1]),
            self.exprs(expression[2]),
            self.orders(expression[3]),
            frame,
        )
    raise ValueError(expression)
