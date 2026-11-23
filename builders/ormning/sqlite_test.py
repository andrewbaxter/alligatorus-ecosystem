"""good-ormning-sqlite-test.atz: the spec.py cases on good-ormning-sqlite.atz at compile time, logged in the oracle's
format; tests/ormning/good-ormning-sqlite-test.att compares the log with the crate's output."""

from . import sqlite
from . import sqlite_spec as spec
from . import test_common

PRIMITIVE_FUNCTIONS = {"str": "str"}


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
    body = test_common.body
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

    def literal(self, kind, number):
        builder, module_builder = self.builder, self.module_builder
        primitive_type = {
            "i16": module_builder.builtin("types", "short"),
            "i32": module_builder.types_int(),
            "i64": module_builder.types_long(),
            "u32": module_builder.builtin("types", "uint"),
            "auto": module_builder.types_long(),
            "anyint": module_builder.types_long(),
            "f32": builder.types_float(),
            "f64": builder.types_double(),
            "anyfloat": builder.types_double(),
        }[kind]
        name = {"anyint": "lit_any_int", "anyfloat": "lit_any_float"}.get(kind, "lit_" + kind)
        return builder.call(self.library("expr", name), module_builder.as_(builder.number(number), primitive_type))

    def frame_bound(self, kind):
        return self.library("frame_bound", kind)

    def operation_rowid(self, operation, bind):
        """`("rowid", table, sql name or None)`."""
        builder = self.builder
        _, table, sql_name = operation
        name_option = (
            builder.option_some(self.module_builder.types_string(), builder.string_constant(sql_name))
            if sql_name is not None
            else builder.option_none(self.module_builder.types_string())
        )
        return [
            builder.let(
                test_common.field_variable(table, "rowid"),
                builder.call(
                    self.library("table", "rowid_field"),
                    builder.tuple(builder.use(test_common.table_variable(table)), name_option),
                ),
            )
        ]

    def expr(self, spec):
        builder, module_builder = self.builder, self.module_builder
        kind = spec[0]

        def expr_call(name, argument):
            return builder.call(self.library("expr", name), argument)

        if kind in ("i16", "i32", "i64", "u32", "auto", "anyint", "f32", "f64", "anyfloat"):
            return self.literal(kind, spec[1])
        if kind == "str":
            return expr_call("lit_string", builder.string_constant(spec[1]))
        if kind == "utcs":
            return expr_call("lit_utctime_s", module_builder.as_(builder.number(spec[1]), module_builder.types_long()))
        if kind == "utcms":
            return expr_call("lit_utctime_ms", module_builder.as_(builder.number(spec[1]), module_builder.types_long()))
        if kind == "fot":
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
        if kind == "paren":
            return expr_call("paren", self.expr(spec[1]))
        if kind == "between":
            return expr_call(
                "between",
                builder.tuple(
                    self.expr(spec[1]),
                    module_builder.as_(builder.boolean(spec[2]), module_builder.types_bool()),
                    self.expr(spec[3]),
                    self.expr(spec[4]),
                ),
            )
        if kind == "like":
            return expr_call(
                "like",
                builder.tuple(
                    self.expr(spec[1]),
                    self.expr(spec[2]),
                    self.option_expr(spec[3]),
                    module_builder.as_(builder.boolean(spec[4]), module_builder.types_bool()),
                ),
            )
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
        if kind == "window":
            expr_type = self.library("expr", "type")
            orders = builder.list_new(
                builder.tuple(expr_type, self.library("order_type")),
                *[
                    builder.tuple(self.expr(ordered), builder.call(self.library("order", direction), builder.tuple()))
                    for ordered, direction in spec[3]
                ],
            )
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
            return expr_call("window", builder.tuple(self.expr(spec[1]), self.exprs(spec[2]), orders, frame))
        raise ValueError(spec)

    # ---- statements: each returns (statements, value)

    def source(self, source_spec, alias, hint=None):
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
        elif kind in ("rarray", "grarray"):
            join_source = builder.call(
                self.library("source", "func"),
                builder.tuple(
                    builder.string_constant("rarray" if kind == "rarray" else "__good_ormning_rarray"),
                    builder.list_new(
                        self.library("expr", "type"), self.expr(("param", source_spec[1], source_spec[2]))
                    ),
                ),
            )
        elif kind == "func":
            join_source = builder.call(
                self.library("source", "func"),
                builder.tuple(builder.string_constant(source_spec[1]), self.exprs(source_spec[2])),
            )
        elif kind == "nested":
            _, base, base_alias, joins = source_spec
            join_source = builder.call(
                self.library("source", "nested"),
                builder.tuple(
                    self.source(base, base_alias),
                    builder.list_new(
                        self.library("source", "join_type"),
                        *[
                            builder.call(
                                self.library("source", "join"),
                                builder.tuple(
                                    builder.call(self.library("join_type", join_type), builder.tuple()),
                                    self.source(joined_spec, joined_alias),
                                    self.option_expr(on),
                                ),
                            )
                            for join_type, joined_spec, joined_alias, on in joins
                        ],
                    ),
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
        hint_type = self.library("index_hint_type")
        hint = builder.option_none(hint_type) if hint is None else builder.option_some(hint_type, self.hint(hint))
        return builder.call(self.library("source", "named"), builder.tuple(join_source, alias_option, hint))

    def hint(self, hint_spec):
        builder = self.builder
        if hint_spec[0] == "indexed_by":
            return builder.call(self.library("index_hint", "indexed_by"), builder.string_constant(hint_spec[1]))
        return builder.call(self.library("index_hint", "not_indexed"), builder.tuple())

    def select_body_source(self, source_spec, alias):
        builder = self.builder
        if source_spec[0] == "table":
            join_source = builder.call(
                self.library("source", "select_body_table"), builder.use("table_" + source_spec[1])
            )
        elif source_spec[0] == "table_id":
            join_source = builder.call(
                self.library("source", "select_body_table_id"), builder.string_constant(source_spec[1])
            )
        elif source_spec[0] == "subsel":
            join_source = builder.call(
                self.library("source", "select_body_subsel"), self.select_body_value(source_spec[1])
            )
        else:
            raise ValueError(source_spec)
        string_type = self.module_builder.types_string()
        alias_option = (
            builder.option_none(string_type)
            if alias is None
            else builder.option_some(string_type, builder.string_constant(alias))
        )
        return builder.call(self.library("source", "select_body_named"), builder.tuple(join_source, alias_option))

    def select_body_value(self, spec):
        builder = self.builder
        _, source_spec, clauses = spec
        query_name = self.fresh("select_body")
        query = builder.use(query_name)
        statements = [
            builder.let(
                query_name,
                builder.call(
                    self.library("select_body", "new_from"), self.select_body_source(source_spec, clauses.get("alias"))
                ),
            )
        ]
        statements += self.returns(query, clauses.get("returns", []))
        if "where" in clauses:
            statements.append(builder.call_method(query, "where_", self.expr(clauses["where"])))
        for join_type, join_source_spec, join_alias, on in clauses.get("joins", []):
            statements.append(
                builder.call_method(
                    query,
                    "join",
                    builder.call(
                        self.library("source", "select_body_join"),
                        builder.tuple(
                            builder.call(self.library("join_type", join_type), builder.tuple()),
                            self.select_body_source(join_source_spec, join_alias),
                            self.option_expr(on),
                        ),
                    ),
                )
            )
        if "group" in clauses:
            statements.append(builder.call_method(query, "group", self.exprs(clauses["group"])))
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
        label = self.fresh("select_body_block")
        return self.module_builder.labeled(
            label, builder.sequence(*statements, self.module_builder.return_to(label, query))
        )

    def select_value(self, spec):
        """A select object (a labeled block making it)."""
        builder = self.builder
        _, source_spec, clauses = spec
        query_name = self.fresh("query")
        statements = [
            builder.let(
                query_name,
                builder.call(
                    self.library("select", "new_from"),
                    self.source(source_spec, clauses.get("alias"), clauses.get("hint")),
                ),
            )
        ]
        query = builder.use(query_name)
        statements += self.returns(query, clauses.get("returns", []))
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
        if "with" in clauses:
            statements += self.with_(query, clauses["with"])
        label = self.fresh("select_block")
        return self.module_builder.labeled(
            label, builder.sequence(*statements, self.module_builder.return_to(label, query))
        )

    def with_(self, query, with_spec):
        """The statements setting the `with` clause `with_spec` (`(recursive, [cte...])`) of the select or delete
        `query`."""
        builder = self.builder
        recursive, ctes = with_spec
        statements = []
        cte_values = []
        for cte_id, columns, body, junctions in ctes:
            cte_name = self.fresh("cte")
            statements.append(
                builder.let(
                    cte_name,
                    builder.call(
                        self.library("cte", "new"), builder.tuple(builder.string_constant(cte_id), self.body(body))
                    ),
                )
            )
            for column_name, column_type in columns:
                if column_type is None:
                    statements.append(
                        builder.call_method(
                            builder.use(cte_name), "column_inferred", builder.string_constant(column_name)
                        )
                    )
                else:
                    statements.append(
                        builder.call_method(
                            builder.use(cte_name),
                            "column",
                            builder.tuple(builder.string_constant(column_name), self.type_(column_type)),
                        )
                    )
            for junction_operator, junction_body in junctions:
                statements.append(
                    builder.call_method(
                        builder.use(cte_name),
                        "body_junction",
                        builder.call(
                            self.library("junction", "new"),
                            builder.tuple(
                                builder.call(self.library("junction", junction_operator), builder.tuple()),
                                self.body(junction_body),
                            ),
                        ),
                    )
                )
            cte_values.append(builder.use(cte_name))
        statements.append(
            builder.call_method(
                query,
                "with",
                builder.call(
                    self.library("with"),
                    builder.tuple(
                        builder.list_new(self.library("cte", "type"), *cte_values),
                        self.module_builder.as_(builder.boolean(recursive), self.module_builder.types_bool()),
                    ),
                ),
            )
        )
        return statements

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
            if "hint" in clauses:
                statements.append(builder.call_method(query, "index_hint", self.hint(clauses["hint"])))
        elif kind == "delete":
            _, table, clauses = spec[:3]
            statements.append(
                builder.let(query_name, builder.call(self.library("delete", "new"), builder.use("table_" + table)))
            )
            statements += test_common.alias_sources(self, query, clauses, "using")
            if "with" in clauses:
                statements += self.with_(query, clauses["with"])
        else:
            raise ValueError(spec)
        if "where" in clauses:
            statements.append(builder.call_method(query, "where_", self.expr(clauses["where"])))
        statements += self.returns(query, clauses.get("returns", []))
        label = self.fresh("query_block")
        return self.module_builder.labeled(
            label,
            builder.sequence(
                *statements,
                self.module_builder.return_to(
                    label, builder.call(self.library(kind, "build_query"), builder.tuple(query, name, result_count))
                ),
            ),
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
                            builder.field(builder.use("result"), "args"),
                            "argument",
                            self.log(
                                builder.concatenate(
                                    builder.string_constant("arg: "),
                                    builder.field(builder.use("argument"), "name"),
                                    builder.string_constant(": "),
                                    builder.call(
                                        self.library("type_debug"), builder.field(builder.use("argument"), "type")
                                    ),
                                )
                            ),
                        ),
                        builder.foreach(
                            builder.field(builder.use("result"), "returns"),
                            "returned",
                            self.log(
                                builder.concatenate(
                                    builder.string_constant("ret: "),
                                    builder.field(builder.use("returned"), "name"),
                                    builder.string_constant(": "),
                                    builder.call(
                                        self.library("type_debug"), builder.field(builder.use("returned"), "type")
                                    ),
                                )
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
    return test_common.module(builder, Case(builder), sqlite.FILE, spec)
