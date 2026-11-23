"""good-ormning-pg-test.atz: the pg_spec.py cases on good-ormning-pg.atz at compile time, logged in the oracle's
format; tests/ormning/good-ormning-pg-test.att compares the log with the crate's output."""

from ..eco_mb import entry
from . import pg
from . import pg_spec as spec
from . import test_common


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
    select_body_value = test_common.select_body_value
    body = test_common.body
    with_value = test_common.with_value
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

    def expr(self, x):
        builder, module_builder = self.builder, self.module_builder
        kind = x[0]

        def ex(name, arg):
            return builder.call(self.lib("expr", name), arg)

        nums = {
            "i16": module_builder.builtin("types", "short"),
            "i32": module_builder.types_int(),
            "i64": module_builder.types_long(),
            "u32": module_builder.builtin("types", "uint"),
            "auto": module_builder.types_long(),
            "f32": builder.types_float(),
            "f64": builder.types_double(),
        }
        if kind in nums:
            return ex("lit_" + kind, module_builder.as_(builder.number(x[1]), nums[kind]))
        if kind == "anyint":
            return ex("lit_any_int", module_builder.as_(builder.number(x[1]), module_builder.types_long()))
        if kind == "anyfloat":
            return ex("lit_any_float", module_builder.as_(builder.number(x[1]), builder.types_double()))
        if kind == "str":
            return ex("lit_string", builder.string_constant(x[1]))
        if kind == "null":
            return ex("lit_null", builder.call(self.lib("types", x[1]), builder.tuple()))
        if kind == "bool":
            return ex("lit_bool", module_builder.as_(builder.boolean(x[1]), module_builder.types_bool()))
        if kind == "bytes":
            ub = module_builder.builtin("types", "ubyte")
            return ex("lit_bytes", builder.list_new(ub, *[module_builder.as_(builder.number(b), ub) for b in x[1]]))
        if kind == "utc":
            return ex("lit_utctime", module_builder.as_(builder.number(x[1]), module_builder.types_long()))
        if kind == "fixed":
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
        return self.query_expr(x)

    # ---- query expressions

    def frame_bound(self, kind):
        return self.lib("frame_bound", kind)

    def order_pairs(self, os):
        builder = self.builder
        et = self.lib("expr", "type")
        return builder.list_new(
            builder.tuple(et, self.lib("order_type")),
            *[builder.tuple(self.expr(o), builder.call(self.lib("order", od), builder.tuple())) for o, od in os],
        )

    def query_expr(self, x):
        builder, module_builder = self.builder, self.module_builder
        kind = x[0]

        def ex(name, arg):
            return builder.call(self.lib("expr", name), arg)

        def boolv(b):
            return module_builder.as_(builder.boolean(b), module_builder.types_bool())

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
        if kind == "tuple":
            return ex("tuple", self.exprs(x[1]))
        if kind == "paren":
            return ex("paren", self.expr(x[1]))
        if kind == "between":
            return ex("between", builder.tuple(self.expr(x[1]), boolv(x[2]), self.expr(x[3]), self.expr(x[4])))
        if kind == "like":
            return ex("like", builder.tuple(self.expr(x[1]), self.expr(x[2]), self.opt_expr(x[3]), boolv(x[4])))
        if kind == "is_json":
            jt = self.lib("json_kind_type")
            kind_v = (
                builder.option_none(jt)
                if x[3] is None
                else builder.option_some(jt, builder.call(self.lib("json_kind", x[3]), builder.tuple()))
            )
            uk = (
                builder.option_none(module_builder.types_bool())
                if x[4] is None
                else builder.option_some(module_builder.types_bool(), boolv(x[4]))
            )
            return ex("is_json", builder.tuple(self.expr(x[1]), boolv(x[2]), kind_v, uk))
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
        if kind == "call":
            _, func, args, rt, filt, distinct, orders = x
            obt = self.lib("expr", "order_by_type")
            call = module_builder.as_(
                builder.record(
                    entry("func", builder.string_constant(func)),
                    entry("args", self.exprs(args)),
                    entry("compute_type", builder.call(self.lib("fns", "compute_type_const"), self.type_(rt))),
                    entry("filter", self.opt_expr(filt)),
                    entry("distinct", boolv(distinct)),
                    entry(
                        "order_by",
                        builder.list_new(
                            obt,
                            *[
                                module_builder.as_(
                                    builder.record(
                                        entry("expr", self.expr(o)),
                                        entry("order", builder.call(self.lib("order", od), builder.tuple())),
                                    ),
                                    obt,
                                )
                                for o, od in orders
                            ],
                        ),
                    ),
                ),
                self.lib("expr", "call_type"),
            )
            return ex("call", call)
        if kind == "window":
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
            return ex("window", builder.tuple(self.expr(x[1]), self.exprs(x[2]), self.order_pairs(x[3]), frame))
        raise ValueError(x)

    # ---- statements

    def source(self, src, alias):
        builder = self.builder
        kind = src[0]
        if kind == "table":
            js = builder.call(self.lib("source", "table"), builder.use("t_" + src[1]))
        elif kind == "table_id":
            js = builder.call(self.lib("source", "table_id"), builder.string_constant(src[1]))
        elif kind == "empty":
            js = builder.call(self.lib("source", "empty"), builder.tuple())
        elif kind in ("subsel", "lateral"):
            js = builder.call(self.lib("source", kind), self.select_value(src[1]))
        elif kind == "func":
            _, name, args, ordinality, cols = src
            st = self.module_builder.types_string()
            js = builder.call(
                self.lib("source", "func"),
                builder.tuple(
                    builder.string_constant(name),
                    self.exprs(args),
                    self.module_builder.as_(builder.boolean(ordinality), self.module_builder.types_bool()),
                    builder.list_new(st, *[builder.string_constant(c) for c in cols]),
                ),
            )
        else:
            raise ValueError(src)
        st = self.module_builder.types_string()
        al = builder.option_none(st) if alias is None else builder.option_some(st, builder.string_constant(alias))
        return builder.call(self.lib("source", "named"), builder.tuple(js, al))

    def common_clauses(self, qv, cl):
        """returns, where, joins, group, having, order, limit, offset, distinct, junctions (select and select body)"""
        builder = self.builder
        stmts = self.returns(qv, cl.get("returns", []))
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
        return stmts

    def select_value(self, spec):
        """A select object (a labeled block making it)."""
        builder, module_builder = self.builder, self.module_builder
        _, src, cl = spec
        q = self.fresh("q")
        if cl.get("new"):
            made = builder.call(self.lib("select", "new"), builder.use("t_" + src[1]))
        else:
            made = builder.call(self.lib("select", "new_from"), self.source(src, cl.get("alias")))
        stmts = [builder.let(q, made)]
        qv = builder.use(q)
        stmts += self.common_clauses(qv, cl)
        if "distinct_on" in cl:
            stmts.append(builder.call_method(qv, "distinct_on", self.exprs(cl["distinct_on"])))
        if "fetch" in cl:
            qty, ties = cl["fetch"]
            stmts.append(
                builder.call_method(
                    qv,
                    "fetch",
                    builder.call(
                        self.lib("select", "fetch"),
                        builder.tuple(
                            self.opt_expr(qty), module_builder.as_(builder.boolean(ties), module_builder.types_bool())
                        ),
                    ),
                )
            )
        for strength, of, wait in cl.get("locks", []):
            stmts.append(
                builder.call_method(
                    qv,
                    "lock",
                    builder.call(
                        self.lib("select", "lock"),
                        builder.tuple(
                            builder.call(self.lib("select", "lock_strength", strength), builder.tuple()),
                            builder.list_new(module_builder.types_string(), *[builder.string_constant(o) for o in of]),
                            builder.call(self.lib("select", "lock_wait", wait), builder.tuple()),
                        ),
                    ),
                )
            )
        if "with_" in cl:
            ws, w = self.with_value(cl["with_"])
            stmts += ws
            stmts.append(builder.call_method(qv, "with", w))
        lbl = self.fresh("sel")
        return module_builder.labeled(lbl, builder.sequence(*stmts, module_builder.return_to(lbl, qv)))

    def query(self, spec):
        """A query record (a labeled block making it)."""
        builder = self.builder
        kind = spec[0]
        rc = builder.call(self.lib("res_count", spec[-1]), builder.tuple())
        name = builder.string_constant("q")
        if kind == "select":
            return builder.call(self.lib("select", "build_query"), builder.tuple(self.select_value(spec[:3]), name, rc))
        return builder.call(self.lib(kind, "build_query"), builder.tuple(self.write_value(spec), name, rc))

    def write_value(self, spec):
        """An insert/update/delete object (a labeled block making it)."""
        builder = self.builder
        kind = spec[0]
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
        elif kind == "delete":
            _, t, cl = spec[:3]
            stmts.append(builder.let(q, builder.call(self.lib("delete", "new"), builder.use("t_" + t))))
            stmts += test_common.alias_sources(self, qv, cl, "using")
            if "with_" in cl:
                ws, w = self.with_value(cl["with_"])
                stmts += ws
                stmts.append(builder.call_method(qv, "with", w))
        else:
            raise ValueError(spec)
        if "where" in cl:
            stmts.append(builder.call_method(qv, "where_", self.expr(cl["where"])))
        stmts += self.returns(qv, cl.get("returns", []))
        lbl = self.fresh("qry")
        return self.module_builder.labeled(lbl, builder.sequence(*stmts, self.module_builder.return_to(lbl, qv)))

    def query_case(self, name, ops, spec):
        builder = self.builder
        out = [self.log(builder.string_constant("== " + name))]
        out += self.version(ops, "v")
        out.append(
            builder.let("qr", builder.call(self.lib("build_query"), builder.tuple(builder.use("v"), self.query(spec))))
        )

        def typed(label, item):
            return self.log(
                builder.concatenate(
                    builder.string_constant(label),
                    builder.field(builder.use(item), "name"),
                    builder.string_constant(": "),
                    builder.call(self.lib("type_debug"), builder.field(builder.use(item), "type")),
                )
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
                        builder.foreach(builder.field(builder.use("r"), "args"), "a", typed("arg: ", "a")),
                        builder.foreach(builder.field(builder.use("r"), "returns"), "c", typed("ret: ", "c")),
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
    return test_common.module(builder, Case(builder), pg.FILE, spec)
