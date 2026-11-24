"""good-ormning-pg-test.atz: the pg_spec.py cases on good-ormning-pg.atz at compile time, logged in the oracle's
format; tests/ormning/good-ormning-pg-test.att compares the log with the crate's output."""

from ..source_builder import entry
from . import pg
from . import pg_spec as spec
from . import test_common


class Case:
    library = test_common.library
    log = test_common.log
    field_use = test_common.field_use
    exprs = test_common.exprs
    option_expr = test_common.option_expr
    fields = test_common.fields
    fresh = test_common.fresh
    type_ = test_common.type_
    set_values = test_common.set_values
    returns = test_common.returns
    bound = test_common.bound
    function = test_common.function
    select_body_value = test_common.select_body_value
    body = test_common.body
    with_value = test_common.with_value
    version = test_common.version
    operation_custom = test_common.operation_custom
    operation_table = test_common.operation_table
    operation_field = test_common.operation_field
    field_modifier = test_common.field_modifier
    operation_index = test_common.operation_index
    operation_pk = test_common.operation_pk
    operation_fk = test_common.operation_fk
    migration = test_common.migration
    migration_version_log = test_common.migration_statement_logs

    def __init__(self, builder):
        self.builder = builder
        self.module_builder = builder.module_builder

    def expr(self, spec):
        builder, module_builder = self.builder, self.module_builder
        kind = spec[0]

        def expr_call(name, argument):
            return builder.call(self.library("expr", name), argument)

        numeric_types = {
            "i16": module_builder.builtin("types", "short"),
            "i32": module_builder.types_int(),
            "i64": module_builder.types_long(),
            "u32": module_builder.builtin("types", "uint"),
            "auto": module_builder.types_long(),
            "f32": builder.types_float(),
            "f64": builder.types_double(),
        }
        if kind in numeric_types:
            return expr_call("lit_" + kind, module_builder.as_(builder.number(spec[1]), numeric_types[kind]))
        if kind == "anyint":
            return expr_call("lit_any_int", module_builder.as_(builder.number(spec[1]), module_builder.types_long()))
        if kind == "anyfloat":
            return expr_call("lit_any_float", module_builder.as_(builder.number(spec[1]), builder.types_double()))
        if kind == "str":
            return expr_call("lit_string", builder.string_constant(spec[1]))
        if kind == "null":
            return expr_call("lit_null", builder.call(self.library("types", spec[1]), builder.tuple()))
        if kind == "bool":
            return expr_call("lit_bool", module_builder.as_(builder.boolean(spec[1]), module_builder.types_bool()))
        if kind == "bytes":
            ubyte_type = module_builder.builtin("types", "ubyte")
            return expr_call(
                "lit_bytes",
                builder.list_new(
                    ubyte_type, *[module_builder.as_(builder.number(byte), ubyte_type) for byte in spec[1]]
                ),
            )
        if kind == "utc":
            return expr_call("lit_utctime", module_builder.as_(builder.number(spec[1]), module_builder.types_long()))
        if kind == "fixed":
            return expr_call(
                "lit_fixed_offset_time",
                builder.call(
                    self.library("expr", "fixed_offset"),
                    builder.tuple(
                        module_builder.as_(builder.number(spec[1]), module_builder.types_long()),
                        module_builder.as_(builder.number(spec[2]), module_builder.types_int()),
                    ),
                ),
            )
        return self.query_expr(spec)

    # ---- query expressions

    def frame_bound(self, kind):
        return self.library("frame_bound", kind)

    def order_pairs(self, orders):
        builder = self.builder
        expr_type = self.library("expr", "type")
        return builder.list_new(
            builder.tuple(expr_type, self.library("order_type")),
            *[
                builder.tuple(self.expr(ordered), builder.call(self.library("order", direction), builder.tuple()))
                for ordered, direction in orders
            ],
        )

    def query_expr(self, spec):
        builder, module_builder = self.builder, self.module_builder
        kind = spec[0]

        def expr_call(name, argument):
            return builder.call(self.library("expr", name), argument)

        def boolean(flag):
            return module_builder.as_(builder.boolean(flag), module_builder.types_bool())

        if kind == "field":
            return expr_call("field", self.field_use(spec[1], spec[2]))
        if kind == "fref":
            return expr_call(
                "field_ref", builder.tuple(builder.string_constant(spec[1]), builder.string_constant(spec[2]))
            )
        if kind == "param":
            return expr_call("param", builder.tuple(builder.string_constant(spec[1]), self.type_(spec[2])))
        if kind == "bin":
            return expr_call(
                "bin_op",
                builder.tuple(
                    self.expr(spec[2]),
                    builder.call(self.library("bin_op", spec[1]), builder.tuple()),
                    self.expr(spec[3]),
                ),
            )
        if kind == "chain":
            return expr_call(
                "bin_op_chain",
                builder.tuple(builder.call(self.library("bin_op", spec[1]), builder.tuple()), self.exprs(spec[2])),
            )
        if kind == "prefix":
            return expr_call(
                "prefix_op",
                builder.tuple(builder.call(self.library("prefix_op", spec[1]), builder.tuple()), self.expr(spec[2])),
            )
        if kind == "array":
            return expr_call("lit_array", self.exprs(spec[1]))
        if kind == "tuple":
            return expr_call("tuple", self.exprs(spec[1]))
        if kind == "paren":
            return expr_call("paren", self.expr(spec[1]))
        if kind == "between":
            return expr_call(
                "between", builder.tuple(self.expr(spec[1]), boolean(spec[2]), self.expr(spec[3]), self.expr(spec[4]))
            )
        if kind == "like":
            return expr_call(
                "like",
                builder.tuple(self.expr(spec[1]), self.expr(spec[2]), self.option_expr(spec[3]), boolean(spec[4])),
            )
        if kind == "is_json":
            json_kind_type = self.library("json_kind_type")
            json_kind = (
                builder.option_none(json_kind_type)
                if spec[3] is None
                else builder.option_some(
                    json_kind_type, builder.call(self.library("json_kind", spec[3]), builder.tuple())
                )
            )
            unique_keys = (
                builder.option_none(module_builder.types_bool())
                if spec[4] is None
                else builder.option_some(module_builder.types_bool(), boolean(spec[4]))
            )
            return expr_call("is_json", builder.tuple(self.expr(spec[1]), boolean(spec[2]), json_kind, unique_keys))
        if kind == "case":
            expr_type = self.library("expr", "type")
            conditions = builder.list_new(
                builder.tuple(expr_type, expr_type),
                *[builder.tuple(self.expr(condition), self.expr(result)) for condition, result in spec[2]],
            )
            return expr_call("case", builder.tuple(self.option_expr(spec[1]), conditions, self.option_expr(spec[3])))
        if kind == "cast":
            return expr_call("cast", builder.tuple(self.expr(spec[1]), self.type_(spec[2])))
        if kind == "collate":
            return expr_call("collate", builder.tuple(self.expr(spec[1]), builder.string_constant(spec[2])))
        if kind in ("exists", "subsel"):
            return expr_call("exists" if kind == "exists" else "select", self.select_value(spec[1]))
        if kind == "fn":
            return self.function(spec[1], spec[2:])
        if kind == "call":
            _, function_name, arguments, result_type, filter_, distinct, orders = spec
            order_by_type = self.library("expr", "order_by_type")
            call = module_builder.as_(
                builder.record(
                    entry("func", builder.string_constant(function_name)),
                    entry("args", self.exprs(arguments)),
                    entry(
                        "compute_type", builder.call(self.library("fns", "compute_type_const"), self.type_(result_type))
                    ),
                    entry("filter", self.option_expr(filter_)),
                    entry("distinct", boolean(distinct)),
                    entry(
                        "order_by",
                        builder.list_new(
                            order_by_type,
                            *[
                                module_builder.as_(
                                    builder.record(
                                        entry("expr", self.expr(ordered)),
                                        entry("order", builder.call(self.library("order", direction), builder.tuple())),
                                    ),
                                    order_by_type,
                                )
                                for ordered, direction in orders
                            ],
                        ),
                    ),
                ),
                self.library("expr", "call_type"),
            )
            return expr_call("call", call)
        if kind == "window":
            if spec[4] is None:
                frame = builder.option_none(self.library("window_frame_type"))
            else:
                frame_type, start, end, exclude = spec[4]
                bound_type = self.library("frame_bound_type")
                frame = builder.option_some(
                    self.library("window_frame_type"),
                    builder.call(
                        self.library("expr", "window_frame"),
                        builder.tuple(
                            builder.call(self.library("frame_type", frame_type), builder.tuple()),
                            self.bound(start),
                            (
                                builder.option_none(bound_type)
                                if end is None
                                else builder.option_some(bound_type, self.bound(end))
                            ),
                            (
                                builder.option_none(self.library("frame_exclude_type"))
                                if exclude is None
                                else builder.option_some(
                                    self.library("frame_exclude_type"),
                                    builder.call(self.library("frame_exclude", exclude), builder.tuple()),
                                )
                            ),
                        ),
                    ),
                )
            return expr_call(
                "window", builder.tuple(self.expr(spec[1]), self.exprs(spec[2]), self.order_pairs(spec[3]), frame)
            )
        raise ValueError(spec)

    # ---- statements

    def source(self, source_spec, alias):
        builder = self.builder
        kind = source_spec[0]
        if kind == "table":
            join_source = builder.call(self.library("source", "table"), builder.use("table_" + source_spec[1]))
        elif kind == "table_id":
            join_source = builder.call(self.library("source", "table_id"), builder.string_constant(source_spec[1]))
        elif kind == "empty":
            join_source = builder.call(self.library("source", "empty"), builder.tuple())
        elif kind in ("subsel", "lateral"):
            join_source = builder.call(self.library("source", kind), self.select_value(source_spec[1]))
        elif kind == "func":
            _, name, arguments, with_ordinality, columns = source_spec
            string_type = self.module_builder.types_string()
            join_source = builder.call(
                self.library("source", "func"),
                builder.tuple(
                    builder.string_constant(name),
                    self.exprs(arguments),
                    self.module_builder.as_(builder.boolean(with_ordinality), self.module_builder.types_bool()),
                    builder.list_new(string_type, *[builder.string_constant(column) for column in columns]),
                ),
            )
        else:
            raise ValueError(source_spec)
        string_type = self.module_builder.types_string()
        alias_option = (
            builder.option_none(string_type)
            if alias is None
            else builder.option_some(string_type, builder.string_constant(alias))
        )
        return builder.call(self.library("source", "named"), builder.tuple(join_source, alias_option))

    def common_clauses(self, query, clauses):
        """returns, where, joins, group, having, order, limit, offset, distinct, junctions (select and select body)"""
        builder = self.builder
        statements = self.returns(query, clauses.get("returns", []))
        if "where" in clauses:
            statements.append(builder.call_method(query, "where_", self.expr(clauses["where"])))
        for join_type, join_source_spec, join_alias, on in clauses.get("joins", []):
            statements.append(
                builder.call_method(
                    query,
                    "join",
                    builder.call(
                        self.library("source", "join"),
                        builder.tuple(
                            builder.call(self.library("join_type", join_type), builder.tuple()),
                            self.source(join_source_spec, join_alias),
                            self.option_expr(on),
                        ),
                    ),
                )
            )
        if "group" in clauses:
            statements.append(builder.call_method(query, "group", self.exprs(clauses["group"])))
        if "having" in clauses:
            statements.append(builder.call_method(query, "having", self.expr(clauses["having"])))
        for ordered, direction in clauses.get("order", []):
            statements.append(
                builder.call_method(
                    query,
                    "order",
                    builder.tuple(self.expr(ordered), builder.call(self.library("order", direction), builder.tuple())),
                )
            )
        if "limit" in clauses:
            statements.append(builder.call_method(query, "limit", self.expr(clauses["limit"])))
        if "offset" in clauses:
            statements.append(builder.call_method(query, "offset", self.expr(clauses["offset"])))
        if clauses.get("distinct"):
            statements.append(
                builder.call_method(
                    query, "distinct", self.module_builder.as_(builder.boolean(True), self.module_builder.types_bool())
                )
            )
        for junction_operator, junction_body in clauses.get("junctions", []):
            statements.append(
                builder.call_method(
                    query,
                    "junction",
                    builder.call(
                        self.library("junction", "new"),
                        builder.tuple(
                            builder.call(self.library("junction", junction_operator), builder.tuple()),
                            self.body(junction_body),
                        ),
                    ),
                )
            )
        return statements

    def select_value(self, spec):
        """A select object (a labeled block making it)."""
        builder, module_builder = self.builder, self.module_builder
        _, source_spec, clauses = spec
        query_name = self.fresh("query")
        if clauses.get("new"):
            made = builder.call(self.library("select", "new"), builder.use("table_" + source_spec[1]))
        else:
            made = builder.call(self.library("select", "new_from"), self.source(source_spec, clauses.get("alias")))
        statements = [builder.let(query_name, made)]
        query = builder.use(query_name)
        statements += self.common_clauses(query, clauses)
        if "distinct_on" in clauses:
            statements.append(builder.call_method(query, "distinct_on", self.exprs(clauses["distinct_on"])))
        if "fetch" in clauses:
            qty, ties = clauses["fetch"]
            statements.append(
                builder.call_method(
                    query,
                    "fetch",
                    builder.call(
                        self.library("select", "fetch"),
                        builder.tuple(
                            self.option_expr(qty),
                            module_builder.as_(builder.boolean(ties), module_builder.types_bool()),
                        ),
                    ),
                )
            )
        for strength, lock_tables, wait in clauses.get("locks", []):
            statements.append(
                builder.call_method(
                    query,
                    "lock",
                    builder.call(
                        self.library("select", "lock"),
                        builder.tuple(
                            builder.call(self.library("select", "lock_strength", strength), builder.tuple()),
                            builder.list_new(
                                module_builder.types_string(),
                                *[builder.string_constant(ordered) for ordered in lock_tables],
                            ),
                            builder.call(self.library("select", "lock_wait", wait), builder.tuple()),
                        ),
                    ),
                )
            )
        if "with_" in clauses:
            with_statements, with_clause = self.with_value(clauses["with_"])
            statements += with_statements
            statements.append(builder.call_method(query, "with", with_clause))
        label = self.fresh("select_block")
        return module_builder.labeled(label, builder.sequence(*statements, module_builder.return_to(label, query)))

    def query(self, spec):
        """A query record (a labeled block making it)."""
        builder = self.builder
        kind = spec[0]
        result_count = builder.call(self.library("res_count", spec[-1]), builder.tuple())
        name = builder.string_constant("q")
        if kind == "select":
            return builder.call(
                self.library("select", "build_query"), builder.tuple(self.select_value(spec[:3]), name, result_count)
            )
        return builder.call(
            self.library(kind, "build_query"), builder.tuple(self.write_value(spec), name, result_count)
        )

    def write_value(self, spec):
        """An insert/update/delete object (a labeled block making it)."""
        builder = self.builder
        kind = spec[0]
        query_name = self.fresh("write")
        query = builder.use(query_name)
        statements = []
        if kind == "insert":
            _, table, values, clauses = spec[:4]
            statements.append(
                builder.let(
                    query_name,
                    builder.call(
                        self.library("insert", "new"),
                        builder.tuple(builder.use("table_" + table), self.set_values(table, values)),
                    ),
                )
            )
            statements += test_common.insert_sources(self, query, table, clauses)
            statements += test_common.insert_conflict(self, query, table, clauses)
        elif kind == "update":
            _, table, values, clauses = spec[:4]
            statements.append(
                builder.let(
                    query_name,
                    builder.call(
                        self.library("update", "new"),
                        builder.tuple(builder.use("table_" + table), self.set_values(table, values)),
                    ),
                )
            )
            statements += test_common.alias_sources(self, query, clauses, "from")
        elif kind == "delete":
            _, table, clauses = spec[:3]
            statements.append(
                builder.let(query_name, builder.call(self.library("delete", "new"), builder.use("table_" + table)))
            )
            statements += test_common.alias_sources(self, query, clauses, "using")
            if "with_" in clauses:
                with_statements, with_clause = self.with_value(clauses["with_"])
                statements += with_statements
                statements.append(builder.call_method(query, "with", with_clause))
        else:
            raise ValueError(spec)
        if "where" in clauses:
            statements.append(builder.call_method(query, "where_", self.expr(clauses["where"])))
        statements += self.returns(query, clauses.get("returns", []))
        label = self.fresh("query_block")
        return self.module_builder.labeled(
            label, builder.sequence(*statements, self.module_builder.return_to(label, query))
        )

    def query_case(self, name, ops, spec):
        builder = self.builder
        out = [self.log(builder.string_constant("== " + name))]
        out += self.version(ops, "version")
        out.append(
            builder.let(
                "query_result",
                builder.call(self.library("build_query"), builder.tuple(builder.use("version"), self.query(spec))),
            )
        )

        def typed(label, item):
            return self.log(
                builder.concatenate(
                    builder.string_constant(label),
                    builder.field(builder.use(item), "name"),
                    builder.string_constant(": "),
                    builder.call(self.library("type_debug"), builder.field(builder.use(item), "type")),
                )
            )

        out.append(
            builder.match_of(
                builder.use("query_result"),
                "result",
                None,
                (
                    "ok",
                    builder.sequence(
                        self.log(
                            builder.concatenate(
                                builder.string_constant("sql: "), builder.field(builder.use("result"), "sql")
                            )
                        ),
                        builder.foreach(
                            builder.field(builder.use("result"), "args"), "argument", typed("arg: ", "argument")
                        ),
                        builder.foreach(
                            builder.field(builder.use("result"), "returns"), "returned", typed("ret: ", "returned")
                        ),
                    ),
                ),
                (
                    "err",
                    builder.foreach(
                        builder.use("result"),
                        "error",
                        self.log(builder.concatenate(builder.string_constant("err: "), builder.use("error"))),
                    ),
                ),
            )
        )
        return builder.sequence(*out)


def module(builder):
    return test_common.module(builder, Case(builder), pg.FILE, spec)
