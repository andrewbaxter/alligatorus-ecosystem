"""good-ormning-mariadb-test.atz: the mariadb_spec.py cases on good-ormning-mariadb.atz at compile time, logged in the
oracle's format; tests/ormning/good-ormning-mariadb-test.att compares the log with the crate's output."""

from . import mariadb
from . import mariadb_spec as spec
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
    select_body_value = test_common.select_body_value
    body = test_common.body
    with_value = test_common.with_value
    version = test_common.version
    operation_table = test_common.operation_table
    operation_field = test_common.operation_field
    operation_index = test_common.operation_index
    migration = test_common.migration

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
            "anyint": module_builder.types_long(),
            "f32": builder.types_float(),
            "f64": builder.types_double(),
        }
        if kind in numeric_types:
            return expr_call(
                {"anyint": "lit_any_int"}.get(kind, "lit_" + kind),
                module_builder.as_(builder.number(spec[1]), numeric_types[kind]),
            )
        if kind == "str":
            return expr_call("lit_string", builder.string_constant(spec[1]))
        if kind in ("date", "time", "timestamp"):
            return expr_call("lit_" + kind, builder.string_constant(spec[1]))
        if kind == "decimal":
            return expr_call("lit_any_decimal", builder.string_constant(spec[1]))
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
        if kind == "null":
            return expr_call(
                "lit_null",
                builder.call(
                    self.library("types", "simple"), builder.call(self.library("primitives", spec[1]), builder.tuple())
                ),
            )
        return self.query_expr(spec)

    def operation_custom(self, operation, bind):
        """`("custom", id, rust name, (base type, type mods...))`."""
        builder = self.builder
        _, custom_id, rust, base = operation
        base_type = builder.call(self.library("types", base[0]), builder.tuple())
        for modifier in base[1:]:
            base_type = builder.call(self.library("types", modifier), base_type)
        return [
            builder.let(
                "custom_" + custom_id,
                builder.call(
                    self.library("version", "custom_type"),
                    builder.tuple(
                        builder.use(bind), builder.string_constant(custom_id), builder.string_constant(rust), base_type
                    ),
                ),
            )
        ]

    def field_modifier(self, field_type, modifier):
        builder, module_builder = self.builder, self.module_builder
        if modifier == "opt":
            return builder.call(self.library("fields", "opt"), field_type)
        if modifier == "auto":
            return builder.call(self.library("fields", "auto_increment"), field_type)
        if modifier[0] == "default":
            return builder.call(self.library("fields", "default"), builder.tuple(field_type, self.expr(modifier[1])))
        if modifier[0] == "max_len":
            return builder.call(
                self.library("fields", "max_len"),
                builder.tuple(
                    field_type, module_builder.as_(builder.number(modifier[1]), module_builder.builtin("types", "uint"))
                ),
            )
        if modifier[0] in ("precision", "scale"):
            return builder.call(
                self.library("fields", modifier[0]),
                builder.tuple(
                    field_type,
                    module_builder.as_(builder.number(modifier[1]), module_builder.builtin("types", "ubyte")),
                ),
            )
        raise ValueError(modifier)

    def operation_pk(self, operation, bind):
        """`("pk", table, fields, renamed from)`: MariaDB's primary key is always `PRIMARY`."""
        builder = self.builder
        _, table, fields, renamed_from = operation
        field_list = test_common.field_vars(self, table, fields)
        out = [
            builder.let(
                "constraint",
                builder.call(
                    self.library("table", "primary_key"),
                    builder.tuple(builder.use(test_common.table_variable(table)), field_list),
                ),
            )
        ]
        return out + test_common.renamed(self, "constraint", "constraint", renamed_from)

    def operation_fk(self, operation, bind):
        """`("fk", table, name, remote table, field pairs, renamed from, on delete, on update)`."""
        builder = self.builder
        _, table, name, remote, pairs, renamed_from, on_delete, on_update = operation
        out = [test_common.foreign_key_let(self, table, name, remote, pairs)]
        for which, action in [("on_delete", on_delete), ("on_update", on_update)]:
            if action:
                out.append(
                    builder.call(
                        self.library("constraint", which),
                        builder.tuple(
                            builder.use("constraint"),
                            builder.call(self.library("foreign_key_action", action), builder.tuple()),
                        ),
                    )
                )
        return out + test_common.renamed(self, "constraint", "constraint", renamed_from)

    def migration_version_log(self, migrated_version):
        """The statements and the migration hash of the migrated version `migrated_version`."""
        builder = self.builder
        return builder.sequence(
            test_common.migration_statement_logs(self, migrated_version),
            self.log(
                builder.concatenate(
                    builder.string_constant("v"),
                    builder.to_string(builder.field(migrated_version(), "version")),
                    builder.string_constant(" hash: "),
                    builder.field(migrated_version(), "hash"),
                )
            ),
        )

    def frame_bound(self, kind):
        return self.library("expr", "frame_bound_" + kind)

    # ---- query expressions

    def long_(self, number):
        builder, module_builder = self.builder, self.module_builder

        def long_constant(part):
            return module_builder.as_(builder.number(part), module_builder.types_long())

        if -(1 << 53) <= number <= (1 << 53):
            return long_constant(number)
        return module_builder.operator_add(
            module_builder.operator_mul(long_constant(number >> 32), long_constant(1 << 32)),
            long_constant(number & 0xFFFFFFFF),
        )

    def boolean(self, flag):
        return self.module_builder.as_(self.builder.boolean(flag), self.module_builder.types_bool())

    def strings(self, texts):
        return self.builder.list_new(
            self.module_builder.types_string(), *[self.builder.string_constant(text) for text in texts]
        )

    def option_string(self, text):
        string_type = self.module_builder.types_string()
        return (
            self.builder.option_none(string_type)
            if text is None
            else self.builder.option_some(string_type, self.builder.string_constant(text))
        )

    def types(self, specs):
        return self.builder.list_new(self.library("types", "type"), *[self.type_(type_spec) for type_spec in specs])

    def enum(self, group, tag):
        return self.builder.call(self.library("expr", group + "_" + tag), self.builder.tuple())

    def order_pairs(self, orders):
        builder = self.builder
        return builder.list_new(
            builder.tuple(self.library("expr", "type"), self.library("order_type")),
            *[builder.tuple(self.expr(ordered), self.enum("order", direction)) for ordered, direction in orders],
        )

    def function(self, name, arguments):
        builder = self.builder

        def helper():
            return self.library("expr", "fn_" + name)

        if name in ("avg", "sum", "max", "min", "count", "count_distinct", "length", "abs", "values"):
            return builder.call(helper(), self.expr(arguments[0]))
        if name in ("row_number", "rank", "dense_rank"):
            return builder.call(helper(), builder.tuple())
        if name in ("and", "or"):
            return builder.call(self.library("expr", "expr_" + name), self.exprs(arguments[0]))
        if name in ("coalesce", "mod"):
            return builder.call(helper(), self.exprs(arguments[0]))
        if name == "nullif":
            return builder.call(helper(), builder.tuple(self.expr(arguments[0]), self.expr(arguments[1])))
        if name == "if":
            return builder.call(
                helper(), builder.tuple(self.expr(arguments[0]), self.expr(arguments[1]), self.expr(arguments[2]))
            )
        if name == "str_to_str":
            return builder.call(helper(), builder.tuple(builder.string_constant(arguments[0]), self.expr(arguments[1])))
        if name == "fixed":
            return builder.call(
                helper(),
                builder.tuple(
                    builder.string_constant(arguments[0]),
                    self.exprs(arguments[1]),
                    builder.call(self.library("primitives", arguments[2]), builder.tuple()),
                    self.enum("fn_opt", arguments[3]),
                ),
            )
        if name == "string":
            return builder.call(
                helper(),
                builder.tuple(
                    builder.string_constant(arguments[0]), self.exprs(arguments[1]), self.enum("fn_opt", arguments[2])
                ),
            )
        if name in ("same_as_first", "greatest_least", "window_value", "date_add"):
            return builder.call(
                helper(), builder.tuple(builder.string_constant(arguments[0]), self.exprs(arguments[1]))
            )
        if name in ("eq_field", "gt_field", "gte_field", "lt_field", "lte_field", "in_field", "field_param"):
            return builder.call(
                self.library("expr", name),
                builder.tuple(builder.string_constant(arguments[0]), self.field_use(arguments[1], arguments[2])),
            )
        raise ValueError(name)

    def frame(self, frame_spec):
        builder = self.builder
        if frame_spec is None:
            return builder.option_none(self.library("expr", "window_frame_type"))
        frame_type, start, end = frame_spec
        bound_type = self.library("expr", "frame_bound_type")
        return builder.option_some(
            self.library("expr", "window_frame_type"),
            builder.call(
                self.library("expr", "window_frame"),
                builder.tuple(
                    self.enum("frame_type", frame_type),
                    self.bound(start),
                    (
                        builder.option_none(bound_type)
                        if end is None
                        else builder.option_some(bound_type, self.bound(end))
                    ),
                ),
            ),
        )

    def window_spec_arguments(self, base, partition, order, frame_spec):
        return self.builder.tuple(
            self.option_string(base), self.exprs(partition), self.order_pairs(order), self.frame(frame_spec)
        )

    def query_expr(self, spec):
        builder, module_builder = self.builder, self.module_builder
        kind = spec[0]

        def expr_call(name, argument):
            return builder.call(self.library("expr", name), argument)

        if kind == "anyfloat":
            return expr_call("lit_any_float", module_builder.as_(builder.number(spec[1]), builder.types_double()))
        if kind == "u64":
            return expr_call("lit_u64", self.long_(spec[1] - (1 << 64) if spec[1] >= 1 << 63 else spec[1]))
        if kind == "datetime":
            return expr_call("lit_datetime", self.long_(spec[1]))
        if kind == "field":
            return expr_call("expr_field", self.field_use(spec[1], spec[2]))
        if kind == "fref":
            return expr_call(
                "expr_field_ref", builder.tuple(builder.string_constant(spec[1]), builder.string_constant(spec[2]))
            )
        if kind == "param":
            return expr_call("expr_param", builder.tuple(builder.string_constant(spec[1]), self.type_(spec[2])))
        if kind == "plist":
            return expr_call("expr_param_list", builder.tuple(builder.string_constant(spec[1]), self.types(spec[2])))
        if kind == "bin":
            return expr_call(
                "expr_bin_op", builder.tuple(self.expr(spec[2]), self.enum("bin_op", spec[1]), self.expr(spec[3]))
            )
        if kind == "chain":
            return expr_call("expr_bin_op_chain", builder.tuple(self.enum("bin_op", spec[1]), self.exprs(spec[2])))
        if kind == "prefix":
            return expr_call("expr_prefix_op", builder.tuple(self.enum("prefix_op", spec[1]), self.expr(spec[2])))
        if kind == "array":
            return expr_call("lit_array", self.exprs(spec[1]))
        if kind == "paren":
            return expr_call("expr_paren", self.expr(spec[1]))
        if kind == "star":
            return expr_call("expr_star", builder.tuple())
        if kind == "between":
            return expr_call(
                "expr_between",
                builder.tuple(self.expr(spec[1]), self.boolean(spec[2]), self.expr(spec[3]), self.expr(spec[4])),
            )
        if kind == "like":
            return expr_call(
                "expr_like",
                builder.tuple(self.expr(spec[1]), self.boolean(spec[2]), self.expr(spec[3]), self.option_expr(spec[4])),
            )
        if kind == "case":
            expr_type = self.library("expr", "type")
            conditions = builder.list_new(
                builder.tuple(expr_type, expr_type),
                *[builder.tuple(self.expr(condition), self.expr(result)) for condition, result in spec[2]],
            )
            return expr_call(
                "expr_case", builder.tuple(self.option_expr(spec[1]), conditions, self.option_expr(spec[3]))
            )
        if kind == "cast":
            uint_type = module_builder.builtin("types", "uint")
            return expr_call(
                "expr_cast",
                builder.tuple(
                    self.expr(spec[1]),
                    self.type_(spec[2]),
                    builder.list_new(
                        uint_type,
                        *[
                            module_builder.as_(builder.number(argument_number), uint_type)
                            for argument_number in spec[3]
                        ],
                    ),
                ),
            )
        if kind == "collate":
            return expr_call("expr_collate", builder.tuple(self.expr(spec[1]), builder.string_constant(spec[2])))
        if kind in ("exists", "subsel"):
            return expr_call("expr_exists" if kind == "exists" else "expr_select", self.select_value(spec[1]))
        if kind == "extract":
            return expr_call("expr_extract", builder.tuple(builder.string_constant(spec[1]), self.expr(spec[2])))
        if kind == "interval":
            return expr_call("expr_interval", builder.tuple(self.expr(spec[1]), builder.string_constant(spec[2])))
        if kind == "group_concat":
            _, distinct, arguments, orders, separator, limit = spec
            return expr_call(
                "expr_group_concat",
                builder.tuple(
                    self.boolean(distinct),
                    self.exprs(arguments),
                    self.order_pairs(orders),
                    self.option_string(separator),
                    self.option_expr(limit),
                ),
            )
        if kind == "trim":
            trim_where_type = self.library("expr", "trim_where_type")
            trim_where = (
                builder.option_none(trim_where_type)
                if spec[1] is None
                else builder.option_some(trim_where_type, self.enum("trim_where", spec[1]))
            )
            return expr_call("expr_trim", builder.tuple(trim_where, self.option_expr(spec[2]), self.expr(spec[3])))
        if kind == "window":
            over = spec[2]
            if over[0] == "named":
                over_value = expr_call("window_over_named", builder.string_constant(over[1]))
            else:
                over_value = expr_call("window_over_spec", self.window_spec_arguments(*over[1:]))
            return expr_call("expr_window", builder.tuple(self.expr(spec[1]), over_value))
        if kind == "call":
            _, function_name, arguments, result_type, distinct = spec
            return expr_call(
                "expr_call",
                builder.tuple(
                    builder.string_constant(function_name),
                    self.exprs(arguments),
                    expr_call("compute_type_const", self.type_(result_type)),
                    self.boolean(distinct),
                ),
            )
        if kind == "fn":
            return self.function(spec[1], spec[2:])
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
        elif kind == "subsel":
            join_source = builder.call(self.library("source", "subsel"), self.select_value(source_spec[1]))
        elif kind == "unnest":
            _, name, types, with_ordinality, columns = source_spec
            join_source = builder.call(
                self.library("source", "unnest"),
                builder.tuple(
                    builder.string_constant(name),
                    self.types(types),
                    self.boolean(with_ordinality),
                    self.strings(columns),
                ),
            )
        else:
            raise ValueError(source_spec)
        return builder.call(self.library("source", "named"), builder.tuple(join_source, self.option_string(alias)))

    def join_value(self, join):
        builder = self.builder
        join_type, join_source_spec, join_alias, condition_spec = join
        condition_type = self.library("join_condition", "type")
        if condition_spec is None:
            condition = builder.option_none(condition_type)
        elif condition_spec[0] == "on":
            condition = builder.option_some(
                condition_type, builder.call(self.library("join_condition", "on"), self.expr(condition_spec[1]))
            )
        elif condition_spec[0] == "using":
            condition = builder.option_some(
                condition_type, builder.call(self.library("join_condition", "using"), self.strings(condition_spec[1]))
            )
        else:
            condition = builder.option_some(
                condition_type, builder.call(self.library("join_condition", "natural"), builder.tuple())
            )
        return builder.call(
            self.library("source", "join"),
            builder.tuple(
                builder.call(self.library("join_type", join_type), builder.tuple()),
                self.source(join_source_spec, join_alias),
                condition,
            ),
        )

    def common_clauses(self, query, clauses):
        """returns, where, joins, group, having, order, limit, offset, distinct, junctions (select and select body)"""
        builder = self.builder
        statements = self.returns(query, clauses.get("returns", []))
        if "where" in clauses:
            statements.append(builder.call_method(query, "where_", self.expr(clauses["where"])))
        for join_spec in clauses.get("joins", []):
            statements.append(builder.call_method(query, "join", self.join_value(join_spec)))
        if "group" in clauses:
            statements.append(builder.call_method(query, "group", self.exprs(clauses["group"])))
        if "having" in clauses:
            statements.append(builder.call_method(query, "having", self.expr(clauses["having"])))
        for ordered, direction in clauses.get("order", []):
            statements.append(
                builder.call_method(query, "order", builder.tuple(self.expr(ordered), self.enum("order", direction)))
            )
        if "limit" in clauses:
            statements.append(builder.call_method(query, "limit", self.expr(clauses["limit"])))
        if "offset" in clauses:
            statements.append(builder.call_method(query, "offset", self.expr(clauses["offset"])))
        if clauses.get("distinct"):
            statements.append(builder.call_method(query, "distinct", self.boolean(True)))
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
        if "fetch" in clauses:
            qty, ties = clauses["fetch"]
            statements.append(
                builder.call_method(
                    query,
                    "fetch",
                    builder.call(
                        self.library("select", "fetch"), builder.tuple(self.option_expr(qty), self.boolean(ties))
                    ),
                )
            )
        if "lock" in clauses:
            statements.append(
                builder.call_method(
                    query, "lock", builder.call(self.library("select", "lock", clauses["lock"]), builder.tuple())
                )
            )
        if "first" in clauses:
            statements.append(builder.call_method(query, "first", self.select_value(clauses["first"])))
        for name, base, part, order, frame_spec in clauses.get("windows", []):
            statements.append(
                builder.call_method(
                    query,
                    "window",
                    builder.tuple(
                        builder.string_constant(name),
                        builder.call(
                            self.library("expr", "window_spec"),
                            self.window_spec_arguments(base, part, order, frame_spec),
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
        """A query record."""
        builder = self.builder
        kind = spec[0]
        name = builder.string_constant("q")
        if kind == "update":
            return builder.call(self.library("update", "build_query"), builder.tuple(self.write_value(spec), name))
        result_count = builder.call(self.library("res_count", spec[-1]), builder.tuple())
        clauses = spec[2] if kind == "select" else spec[-2]
        built = self.select_value(spec[:3]) if kind == "select" else self.write_value(spec)
        if "res_name" in clauses:
            return builder.call(
                self.library(kind, "build_query_named_res"),
                builder.tuple(built, name, result_count, builder.string_constant(clauses["res_name"])),
            )
        return builder.call(self.library(kind, "build_query"), builder.tuple(built, name, result_count))

    def write_value(self, spec):
        """An insert/update/delete object (a labeled block making it)."""
        builder = self.builder
        kind = spec[0]
        query_name = self.fresh("write")
        query = builder.use(query_name)
        statements = []
        if kind in ("insert", "update"):
            _, table, values, clauses = spec[:4]
            statements.append(
                builder.let(
                    query_name,
                    builder.call(
                        self.library(kind, "new"),
                        builder.tuple(builder.use("table_" + table), self.set_values(table, values)),
                    ),
                )
            )
        elif kind == "delete":
            _, table, clauses = spec[:3]
            statements.append(
                builder.let(query_name, builder.call(self.library("delete", "new"), builder.use("table_" + table)))
            )
        else:
            raise ValueError(spec)
        statements += test_common.insert_sources(self, query, table, clauses)
        if clauses.get("ignore"):
            statements.append(builder.call_method(query, "ignore", builder.tuple()))
        if clauses.get("replace"):
            statements.append(builder.call_method(query, "replace", builder.tuple()))
        if "dku" in clauses:
            statements.append(
                builder.call_method(query, "on_duplicate_key_update", self.set_values(table, clauses["dku"]))
            )
        if "alias" in clauses:
            statements.append(builder.call_method(query, "alias", builder.string_constant(clauses["alias"])))
        for join_spec in clauses.get("joins", []):
            statements.append(builder.call_method(query, "join", self.join_value(join_spec)))
        for target in clauses.get("targets", []):
            statements.append(builder.call_method(query, "target", builder.string_constant(target)))
        if "where" in clauses:
            statements.append(builder.call_method(query, "where_", self.expr(clauses["where"])))
        for ordered, direction in clauses.get("order", []):
            statements.append(
                builder.call_method(query, "order", builder.tuple(self.expr(ordered), self.enum("order", direction)))
            )
        if "limit" in clauses:
            statements.append(builder.call_method(query, "limit", self.expr(clauses["limit"])))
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

        def line(*parts):
            return self.log(builder.concatenate(*parts))

        def type_debug(type_expression):
            return builder.call(self.library("type_debug"), type_expression)

        part = builder.match_of(
            builder.use("part"),
            "part_value",
            None,
            ("text", line(builder.string_constant("sql: "), builder.use("part_value"))),
            (
                "arg",
                builder.match_of(
                    builder.use("part_value"),
                    "sql_argument",
                    None,
                    ("single", line(builder.string_constant("sql arg: "), builder.use("sql_argument"))),
                    (
                        "list",
                        line(
                            builder.string_constant("sql list: "),
                            builder.field(builder.use("sql_argument"), "name"),
                            builder.string_constant(" "),
                            builder.field(builder.use("sql_argument"), "template"),
                            builder.string_constant(" "),
                            builder.to_string(builder.field(builder.use("sql_argument"), "width")),
                        ),
                    ),
                    (
                        "table",
                        builder.sequence(
                            line(
                                builder.string_constant("sql table: "),
                                builder.field(builder.use("sql_argument"), "name"),
                                builder.string_constant(" "),
                                builder.if_else(
                                    builder.field(builder.use("sql_argument"), "with_ordinality"),
                                    builder.string_constant("true"),
                                    builder.string_constant("false"),
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("sql_argument"), "templates"),
                                "template",
                                line(builder.string_constant("sql table template: "), builder.use("template")),
                            ),
                            builder.foreach(
                                builder.field(builder.use("sql_argument"), "names"),
                                "table_name",
                                line(builder.string_constant("sql table name: "), builder.use("table_name")),
                            ),
                        ),
                    ),
                ),
            ),
        )
        argument = builder.if_else(
            builder.field(builder.use("argument"), "list"),
            builder.sequence(
                line(builder.string_constant("arg list: "), builder.field(builder.use("argument"), "name")),
                builder.foreach(
                    builder.field(builder.use("argument"), "types"),
                    "argument_type",
                    line(builder.string_constant("arg list type: "), type_debug(builder.use("argument_type"))),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("argument"), "types"),
                "argument_type",
                line(
                    builder.string_constant("arg: "),
                    builder.field(builder.use("argument"), "name"),
                    builder.string_constant(": "),
                    type_debug(builder.use("argument_type")),
                ),
            ),
        )
        out.append(
            builder.match_of(
                builder.use("query_result"),
                "result",
                None,
                (
                    "ok",
                    builder.sequence(
                        builder.foreach(builder.field(builder.use("result"), "parts"), "part", part),
                        builder.foreach(builder.field(builder.use("result"), "args"), "argument", argument),
                        builder.foreach(
                            builder.field(builder.use("result"), "returns"),
                            "returned",
                            line(
                                builder.string_constant("ret: "),
                                builder.field(builder.use("returned"), "name"),
                                builder.string_constant(": "),
                                type_debug(builder.field(builder.use("returned"), "type")),
                            ),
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
    return test_common.module(builder, Case(builder), mariadb.FILE, spec)
