"""Rust-text helpers shared by the `<dialect>_oracle.py` programs (see oracle.py). The methods (functions taking
`self`) are bound as class attributes of the dialects' query renderers, which provide `rs_str` (the dialect's string
literal), `expr`, `select`, `select_body`, `write` and `type_`; `PRIM_RUST`, `FIELD_FN_CHRONO`, `version` and
`expr` are the sqlite and pg ones (their crates share `SimpleSimpleType` and the expression tree core)."""

import json


def rs_str(s):
    """A Rust string literal (sqlite, pg)."""
    return json.dumps(s)


def rs_bool(b):
    return "true" if b else "false"


def camel(s):
    return {"ilike": "ILike"}.get(s, "".join(x.capitalize() for x in s.split("_")))


# sqlite, pg: the spec prims' `SimpleSimpleType` variants and the type/field constructors of the chrono time types
PRIM_RUST = {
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
FIELD_FN_CHRONO = {"utctime_s": "utctime_s_chrono", "utctime_ms": "utctime_ms_chrono"}


def prim_type(t, fns):
    """The built `Type` of the type spec `t` over a prim (`fns` renaming some prims' constructors)."""
    out = "type_%s()" % fns.get(t[0], t[0])
    for m in t[1:]:
        out += ".%s()" % m
    return out + ".build()"


def renamed(rs_str_, rf):
    return ".renamed_from(%s)" % rs_str_(rf) if rf else ""


def version(ops, serial_expr, extra_ops):
    """A Rust block making the version of the ops (sqlite, pg); `serial_expr` renders migration fill exprs,
    `extra_ops` maps the dialect's further op kinds to their statement renderers."""
    out = ["{", "let v = Version::new();"]
    for op in ops:
        kind = op[0]
        if kind == "custom":
            cid, cname, base = op[1:4]
            rf = renamed(rs_str, op[4] if len(op) > 4 else None)
            out.append(
                "let c_%s = v.custom_type(%s).rust_type(%s).base_type(type_%s().build())%s;"
                % (cid, rs_str(cid), rs_str(cname), FIELD_FN_CHRONO.get(base, base), rf)
            )
        elif kind == "table":
            rf = renamed(rs_str, op[2] if len(op) > 2 else None)
            out.append("let t_%s = v.table(%s)%s;" % (op[1], rs_str(op[1]), rf))
        elif kind == "field":
            _, t, name, type_ = op
            if type_[0].startswith("ct:"):
                ft = "FieldTypeBuilder(c_%s.field_type())" % type_[0][3:]
            else:
                ft = "field_%s()" % FIELD_FN_CHRONO.get(type_[0], type_[0])
            rf = ""
            for mod in type_[1:]:
                if mod == "opt":
                    ft += ".opt()"
                elif mod[0] == "fill":
                    ft += ".migrate_fill(%s)" % serial_expr(mod[1])
                elif mod[0] == "renamed":
                    rf = renamed(rs_str, mod[1])
            out.append("let f_%s_%s = t_%s.field(%s, %s.build())%s;" % (t, name, t, rs_str(name), ft, rf))
        elif kind == "index":
            _, t, name, fields, unique, rf = op
            fn = "unique_index" if unique else "index"
            refs = ", ".join("&f_%s_%s" % (t, f) for f in fields)
            out.append("t_%s.%s(%s, &[%s])%s;" % (t, fn, rs_str(name), refs, renamed(rs_str, rf)))
        elif kind == "pk":
            _, t, name, fields, rf = op
            refs = ", ".join("&f_%s_%s" % (t, f) for f in fields)
            out.append("t_%s.primary_key(%s, &[%s])%s;" % (t, rs_str(name), refs, renamed(rs_str, rf)))
        elif kind == "fk":
            _, t, name, remote, pairs, rf = op
            refs = ", ".join("(&f_%s_%s, &f_%s_%s)" % (t, a, remote, b) for a, b in pairs)
            out.append("t_%s.foreign_key(%s, &[%s])%s;" % (t, rs_str(name), refs, renamed(rs_str, rf)))
        else:
            out.append(extra_ops[kind](op))
    out.append("v.build()")
    out.append("}")
    return "\n".join(out)


def query_version(version_):
    """The statements of the version block `version_` (a `version` text) without the block (handles stay bound)."""
    body = version_.split("\n")[1:-2]
    return "\n".join(body)


def main_rs(heads, spec, version_of, query_version_of, q):
    """The program: `heads` (the preamble texts), a `migrate_case` per spec migration (`version_of(ops)` per version)
    and a `query_case` per spec query (`query_version_of(ops)` statements, the query rendered by `q`)."""
    out = [*heads, "fn main() {"]
    for name, versions in spec.migrations():
        out.append("migrate_case(%s, vec![%s]);" % (q.rs_str(name), ", ".join(version_of(v) for v in versions)))
    for name, ops, qs in spec.QUERIES:
        out.append("{")
        out.append(query_version_of(ops))
        out.append("let query = %s;" % q.query(qs))
        out.append("query_case(%s, v.build(), query);" % q.rs_str(name))
        out.append("}")
    out.append("}")
    return "\n".join(out)


# ---- query renderer methods


def type_(self, t):
    """The `Type` of the type spec `t` (sqlite, pg): a custom type's by the renderer's `custom_type(id, mods)`."""
    if t[0].startswith("ct:"):
        return self.custom_type(t[0][3:], t[1:])
    return prim_type(t, FIELD_FN_CHRONO)


def box(self, x):
    return "Box::new(%s)" % self.expr(x)


def opt_box(self, x):
    return "None" if x is None else "Some(%s)" % self.box(x)


def exprs(self, xs):
    return "vec![%s]" % ", ".join(self.expr(x) for x in xs)


def orders(self, os):
    return "vec![%s]" % ", ".join("(%s, Order::%s)" % (self.expr(o), camel(od)) for o, od in os)


def opt_string(self, x):
    """An `Option<String>`."""
    return "None" if x is None else "Some(%s.to_string())" % self.rs_str(x)


def fref(self, t, f):
    return "FieldRef { table_id: %s.into(), field_id: %s.into() }" % (self.rs_str(t), self.rs_str(f))


def bound(self, b):
    if b[0] in ("preceding", "following"):
        return "WindowFrameBound::%s(%s)" % (camel(b[0]), self.box(b[1]))
    return "WindowFrameBound::%s" % camel(b[0])


def body(self, spec):
    """A query body of a select, select body or statement spec."""
    if spec[0] == "select_body":
        return "Box::new(%s)" % self.select_body(spec)
    if spec[0] in ("insert", "update", "delete"):
        return "Box::new(%s.q)" % self.write(spec)
    return "Box::new(%s.q)" % self.select(spec)


def with_(self, w):
    rec, ctes = w
    cs = []
    for cid, cols, body_ in ctes:
        colv = ", ".join(
            "(%s.to_string(), %s.to_string(), %s)"
            % (self.rs_str(n), self.rs_str(n), "None" if t is None else "Some(%s)" % self.type_(t))
            for n, t in cols
        )
        cs.append(
            "Cte { table_id: %s.to_string(), columns: vec![%s], body: %s }" % (self.rs_str(cid), colv, self.body(body_))
        )
    return "With { recursive: %s, ctes: vec![%s] }" % (rs_bool(rec), ", ".join(cs))


def returns(self, rets):
    out = ""
    for r in rets:
        if r[0] == "field":
            out += ".return_field(&f_%s_%s)" % (r[1], r[2])
        elif r[0] == "fields":
            out += ".return_fields(&[%s])" % ", ".join("&f_%s_%s" % (r[1], f) for f in r[2])
        elif r[0] == "expr":
            out += ".return_(%s)" % self.expr(r[1])
        elif r[0] == "named":
            out += ".return_named(%s, %s)" % (self.rs_str(r[1]), self.expr(r[2]))
        else:
            out += ".return_(%s)" % self.expr(r)
    return out


def join_source(self, src):
    """The `JoinSource` of the kinds every dialect has (table, table id, empty, subselect)."""
    k = src[0]
    if k == "table":
        return "JoinSource::Table(t_%s.to_ref())" % src[1]
    if k == "table_id":
        return "JoinSource::Table(TableRef(%s.into()))" % self.rs_str(src[1])
    if k == "empty":
        return "JoinSource::Empty"
    if k == "subsel":
        return "JoinSource::Subsel(Box::new(%s.q))" % self.select(src[1])
    raise ValueError(src)


def fn(self, name, args):
    """A helpers.rs function call, of the functions sqlite and pg share."""
    rs_str_ = self.rs_str
    if name in ("max", "min", "sum", "avg", "count", "count_distinct", "length", "abs"):
        return "fn_%s(%s)" % (name, self.expr(args[0]))
    if name in ("row_number", "rank", "dense_rank"):
        return "fn_%s()" % name
    if name == "coalesce":
        return "fn_coalesce(%s)" % self.exprs(args[0])
    if name == "nullif":
        return "fn_nullif(%s, %s)" % (self.expr(args[0]), self.expr(args[1]))
    if name == "str_to_str":
        return "fn_str_to_str(%s, %s)" % (rs_str_(args[0]), self.expr(args[1]))
    if name == "fixed":
        return "fn_fixed(%s, %s, SimpleSimpleType::%s, FnOpt::%s)" % (
            rs_str_(args[0]),
            self.exprs(args[1]),
            PRIM_RUST[args[2]],
            camel(args[3]),
        )
    if name == "same_as_first":
        return "fn_same_as_first(%s, %s)" % (rs_str_(args[0]), self.exprs(args[1]))
    raise ValueError(name)


def expr(self, x):
    """An `Expr` of the kinds sqlite and pg share."""
    rs_str_ = self.rs_str
    k = x[0]
    lits = {
        "i16": "LitI16",
        "i32": "LitI32",
        "i64": "LitI64",
        "u32": "LitU32",
        "auto": "LitAuto",
        "anyint": "LitAnyInt",
    }
    if k in lits:
        return "Expr::%s(%d)" % (lits[k], x[1])
    if k in ("f32", "f64", "anyfloat"):
        return "Expr::%s(%r)" % ({"f32": "LitF32", "f64": "LitF64", "anyfloat": "LitAnyFloat"}[k], float(x[1]))
    if k == "str":
        return "Expr::LitString(%s.to_string())" % rs_str_(x[1])
    if k == "bool":
        return "Expr::LitBool(%s)" % rs_bool(x[1])
    if k == "bytes":
        return "Expr::LitBytes(vec![%s])" % ", ".join(str(b) for b in x[1])
    if k == "null":
        return "Expr::LitNull(SimpleType { custom: None, type_: SimpleSimpleType::%s })" % PRIM_RUST[x[1]]
    if k == "field":
        return "Expr::Field(f_%s_%s.to_ref())" % (x[1], x[2])
    if k == "fref":
        return "Expr::Field(%s)" % self.fref(x[1], x[2])
    if k == "param":
        return "Expr::Param { name: %s.into(), type_: %s }" % (rs_str_(x[1]), self.type_(x[2]))
    if k == "bin":
        return "Expr::BinOp { left: %s, op: BinOp::%s, right: %s }" % (self.box(x[2]), camel(x[1]), self.box(x[3]))
    if k == "chain":
        return "Expr::BinOpChain { op: BinOp::%s, exprs: %s }" % (camel(x[1]), self.exprs(x[2]))
    if k == "prefix":
        return "Expr::PrefixOp { op: PrefixOp::%s, right: %s }" % (camel(x[1]), self.box(x[2]))
    if k == "array":
        return "Expr::LitArray(%s)" % self.exprs(x[1])
    if k == "paren":
        return "Expr::Paren(%s)" % self.box(x[1])
    if k == "between":
        return "Expr::Between { e: %s, negated: %s, low: %s, high: %s }" % (
            self.box(x[1]),
            rs_bool(x[2]),
            self.box(x[3]),
            self.box(x[4]),
        )
    if k == "case":
        conds = "vec![%s]" % ", ".join("(%s, %s)" % (self.expr(c), self.expr(r)) for c, r in x[2])
        return "Expr::Case { operand: %s, conditions: %s, else_: %s }" % (
            self.opt_box(x[1]),
            conds,
            self.opt_box(x[3]),
        )
    if k == "cast":
        return "Expr::Cast(%s, %s)" % (self.box(x[1]), self.type_(x[2]))
    if k == "collate":
        return "Expr::Collate(%s, %s.to_string())" % (self.box(x[1]), rs_str_(x[2]))
    if k == "exists":
        return "Expr::Exists(Box::new(%s.q))" % self.select(x[1])
    if k == "subsel":
        return "Expr::Select(Box::new(%s.q))" % self.select(x[1])
    if k == "fn":
        return self.fn(x[1], x[2:])
    if k == "window":
        if x[4] is None:
            frame = "None"
        else:
            ft, start, end, excl = x[4]
            frame = "Some(WindowFrame { type_: WindowFrameType::%s, start: %s, end: %s, exclude: %s })" % (
                camel(ft),
                self.bound(start),
                "None" if end is None else "Some(%s)" % self.bound(end),
                "None" if excl is None else "Some(WindowFrameExclude::%s)" % camel(excl),
            )
        return "Expr::Window { expr: %s, partition_by: %s, order_by: %s, frame: %s }" % (
            self.box(x[1]),
            self.exprs(x[2]),
            self.orders(x[3]),
            frame,
        )
    raise ValueError(x)
