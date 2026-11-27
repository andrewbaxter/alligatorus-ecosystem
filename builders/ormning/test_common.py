"""Spec-to-call helpers shared by the good-ormning-<dialect>-test.atz builders. Each is a method of the dialects' `Case`
(bound as a class attribute: `self` is the dialect's case, providing `builder`, `module_builder` and the
dialect-specific methods the helpers use: `expr`, `source`, `select_value`, `write_value`, `frame_bound`,
`field_modifier`, `migration_version_log`, `operation_<kind>` for the version op kinds). The library module is bound as
`library`; a table `t` as `table_<t>`, its field `f` as `field_<t>_<f>`, a custom type `c` as `custom_<c>`."""

from ..source_builder import entry


def table_variable(table):
    return "table_" + table


def field_variable(table, field):
    return "field_" + table + "_" + field


def library(self, *keys):
    """The library's member `keys`: a member of a library group (`library.<group>.<name>`) by the module-level alias
    `<group>_<name>`, a member of the library itself by its name (`alias`); lowered inside the module's function
    bodies (`lowered`)."""
    builder = self.builder
    if self.lowered:
        return builder.lower(builder.field(builder.use("library"), *keys))
    depth = min(len(keys), 2)
    member = self.alias("_".join(keys[:depth]), lambda: builder.field(builder.use("library"), *keys[:depth]))
    return builder.field(member, *keys[depth:])


def alias(self, name, make):
    """The module-level binding `name` of the expression `make()` (bound once, before the module's other
    statements: `aliases`, `module_aliases`); inside a function body (`lowered`) the expression itself."""
    if self.lowered:
        return make()
    value = make()
    if name not in self.aliases:
        self.aliases[name] = value
    elif _shape(self.aliases[name]) != _shape(value):
        raise ValueError("the alias " + name + " names two expressions")
    return self.builder.use(name)


def _shape(node):
    """`node` without its ids."""
    if isinstance(node, dict):
        return {key: _shape(value) for key, value in node.items() if key != "id"}
    if isinstance(node, list):
        return [_shape(value) for value in node]
    return node


def text(self, value):
    """The string constant `value`."""
    return self.module_builder.as_(self.builder.string(value), string_type(self))


def string_type(self):
    return self.alias("string", self.module_builder.types_string)


def container_type(self, container, element_type, make):
    """The container type `make()` of `element_type` (`list`, `option`): of an aliased type `t` by the alias
    `<container>_<t>`, else the expression."""
    literal = element_type["variant"].get("scope_use", {}).get("variant", {}).get("literal")
    if literal is None:
        return make()
    return self.alias(container + "_" + literal["str"], make)


def list_new(self, element_type, *elements):
    builder = self.builder
    list_type = container_type(self, "list", element_type, lambda: builder.list_type(element_type))
    return builder.call_method(list_type, "new", builder.tuple(*elements))


def option_type(self, element_type):
    builder = self.builder
    return container_type(
        self, "option", element_type, lambda: builder.call(self.module_builder.types_option(), element_type)
    )


def option_some(self, element_type, value):
    return self.builder.call_method(option_type(self, element_type), "some", value)


def option_none(self, element_type):
    return self.builder.call_method(option_type(self, element_type), "none", self.builder.tuple())


def module_aliases(self, top):
    """The aliases bound (`alias`) followed by the statements `top`; an alias whose name another binding of `top`
    takes is refused."""
    names = set()

    def walk(node):
        if isinstance(node, dict):
            variant = node.get("variant")
            if isinstance(variant, dict) and "bind" in variant:
                literal = variant["bind"]["name"]["variant"].get("literal")
                if literal is not None:
                    names.add(literal["str"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(top)
    clashes = sorted(names & set(self.aliases))
    if clashes:
        raise ValueError("aliases bound again: " + ", ".join(clashes))
    return [self.builder.let(name, value) for name, value in self.aliases.items()] + top


def schema_use(self, name):
    """The version-building binding `name` (`version`, `table_<t>`, `field_<t>_<f>`, `custom_<c>`): a member of the
    schema constant the case runs on (`schema`), else the binding itself (while a version is built)."""
    schema = getattr(self, "schema", None)
    if schema is None:
        return self.builder.use(name)
    return self.builder.field(self.builder.use(schema), name)


def log(self, message):
    return self.builder.call(self.module_builder.log(), message)


def field_use(self, table, field):
    return self.schema_use(field_variable(table, field))


def exprs(self, specs):
    return self.list_new(self.library("expr", "type"), *[self.expr(spec) for spec in specs])


def option_expr(self, spec):
    if spec is None:
        return self.option_none(self.library("expr", "type"))
    return self.option_some(self.library("expr", "type"), self.expr(spec))


def fields(self, table, names):
    return self.list_new(self.library("field", "type"), *[self.field_use(table, field_name) for field_name in names])


def fresh(self, stem):
    self.fresh_count = getattr(self, "fresh_count", 0) + 1
    return stem + str(self.fresh_count)


def type_(self, spec):
    builder = self.builder
    if spec[0].startswith("ct:"):
        type_expression = builder.field(
            builder.call(self.library("custom_type", "field_type"), self.schema_use("custom_" + spec[0][3:])), "type"
        )
    else:
        type_expression = builder.call(self.library("types", spec[0]), builder.tuple())
    for modifier in spec[1:]:
        type_expression = builder.call(self.library("types", modifier), type_expression)
    return type_expression


def set_values(self, table, values):
    """`(field, expr)` pairs; a value `(_, param, field)` is the crate's `set_field(param, field)`."""
    builder = self.builder
    pair_type = builder.tuple(self.library("field", "type"), self.library("expr", "type"))
    out = []
    for value in values:
        if len(value) == 3:
            out.append(
                builder.call(
                    self.library("expr", "set_field"),
                    builder.tuple(self.text(value[1]), self.field_use(table, value[2])),
                )
            )
        else:
            out.append(builder.tuple(self.field_use(table, value[0]), self.expr(value[1])))
    return self.list_new(pair_type, *out)


def returns(self, query, specs):
    builder = self.builder
    out = []
    for spec in specs:
        if spec[0] == "field":
            out.append(builder.call_method(query, "return_field", self.field_use(spec[1], spec[2])))
        elif spec[0] == "fields":
            out.append(
                builder.call_method(
                    query,
                    "return_fields",
                    self.list_new(
                        self.library("field", "type"), *[self.field_use(spec[1], field_name) for field_name in spec[2]]
                    ),
                )
            )
        elif spec[0] == "expr":
            out.append(builder.call_method(query, "return_", self.expr(spec[1])))
        elif spec[0] == "named":
            out.append(
                builder.call_method(query, "return_named", builder.tuple(self.text(spec[1]), self.expr(spec[2])))
            )
        else:
            out.append(builder.call_method(query, "return_", self.expr(spec)))
    return out


def bound(self, frame_bound):
    """A window frame bound."""
    builder = self.builder
    if frame_bound[0] in ("preceding", "following"):
        return builder.call(self.frame_bound(frame_bound[0]), self.expr(frame_bound[1]))
    return builder.call(self.frame_bound(frame_bound[0]), builder.tuple())


def function(self, name, arguments):
    """A call of a helpers.rs function (sqlite, pg)."""
    builder = self.builder

    def helper():
        return self.library("fns", name)

    if name in ("max", "min", "sum", "avg", "count", "count_distinct", "length", "abs", "as_utc"):
        return builder.call(helper(), self.expr(arguments[0]))
    if name in ("row_number", "rank", "dense_rank"):
        return builder.call(helper(), builder.tuple())
    if name in ("and", "or"):
        return builder.call(self.library("expr", name), self.exprs(arguments[0]))
    if name == "coalesce":
        return builder.call(helper(), self.exprs(arguments[0]))
    if name == "nullif":
        return builder.call(helper(), builder.tuple(self.expr(arguments[0]), self.expr(arguments[1])))
    if name == "str_to_str":
        return builder.call(helper(), builder.tuple(self.text(arguments[0]), self.expr(arguments[1])))
    if name == "fixed":
        return builder.call(
            helper(),
            builder.tuple(
                self.text(arguments[0]),
                self.exprs(arguments[1]),
                builder.call(
                    self.library("primitives", {"str": "string"}.get(arguments[2], arguments[2])), builder.tuple()
                ),
                builder.call(self.library("fns", "opt", arguments[3]), builder.tuple()),
            ),
        )
    if name == "same_as_first":
        return builder.call(helper(), builder.tuple(self.text(arguments[0]), self.exprs(arguments[1])))
    if name in ("field_eq", "field_gt", "field_gte", "field_lt", "field_lte", "field_param"):
        return builder.call(
            self.library("expr", name),
            builder.tuple(self.text(arguments[0]), self.field_use(arguments[1], arguments[2])),
        )
    raise ValueError(name)


def select_body_value(self, spec):
    """A select body object (a labeled block making it), pg and mariadb."""
    builder = self.builder
    _, source, clauses = spec
    query_name = self.fresh("select_body")
    query = builder.use(query_name)
    if clauses.get("new"):
        made = builder.call(self.library("select_body", "new"), self.schema_use("table_" + source[1]))
    else:
        made = builder.call(self.library("select_body", "new_from"), self.source(source, clauses.get("alias")))
    statements = [builder.let(query_name, made)]
    statements += self.common_clauses(query, clauses)
    label = self.fresh("select_body_block")
    return self.module_builder.labeled(
        label, builder.sequence(*statements, self.module_builder.return_to(label, query))
    )


def body(self, spec):
    """A query body of a select, select body or statement spec."""
    builder = self.builder
    if spec[0] == "select_body":
        return builder.call(self.library("select_body", "body"), self.select_body_value(spec))
    if spec[0] in ("insert", "update", "delete"):
        return builder.call(self.library(spec[0], "body"), self.write_value(spec))
    return builder.call(self.library("select", "body"), self.select_value(spec))


def with_value(self, with_clause):
    """The statements making the CTEs of `w` and the `with` value over them."""
    builder = self.builder
    recursive, ctes = with_clause
    statements = []
    cte_values = []
    for cte_id, columns, body in ctes:
        cte_name = self.fresh("cte")
        statements.append(
            builder.let(
                cte_name,
                builder.call(self.library("cte", "new"), builder.tuple(self.text(cte_id), self.body(body))),
            )
        )
        for column_name, column_type in columns:
            if column_type is None:
                statements.append(builder.call_method(builder.use(cte_name), "column_inferred", self.text(column_name)))
            else:
                statements.append(
                    builder.call_method(
                        builder.use(cte_name),
                        "column",
                        builder.tuple(self.text(column_name), self.type_(column_type)),
                    )
                )
        cte_values.append(builder.use(cte_name))
    with_clause = builder.call(
        self.library("with"),
        builder.tuple(
            self.list_new(self.library("cte", "type"), *cte_values),
            self.module_builder.as_(builder.boolean(recursive), self.module_builder.types_bool()),
        ),
    )
    return statements, with_clause


def insert_sources(self, query, table, clauses):
    """The insert `query`'s "rows" and "select" sources (into the table `table`)."""
    builder = self.builder
    statements = []
    if "rows" in clauses:
        columns, rows = clauses["rows"]
        expr_type = self.library("expr", "type")
        statements.append(
            builder.call_method(
                query,
                "source",
                builder.call(
                    self.library("insert_source", "rows"),
                    builder.tuple(
                        self.fields(table, columns),
                        self.list_new(builder.list_type(expr_type), *[self.exprs(row) for row in rows]),
                    ),
                ),
            )
        )
    if "select" in clauses:
        columns, select = clauses["select"]
        statements.append(
            builder.call_method(
                query,
                "source",
                builder.call(
                    self.library("insert_source", "select"),
                    builder.tuple(self.fields(table, columns), self.select_value(select)),
                ),
            )
        )
    return statements


def alias_sources(self, query, clauses, key):
    """The update/delete `query`'s "alias" and its `key` ("from" or "using") sources."""
    builder = self.builder
    statements = []
    if "alias" in clauses:
        statements.append(builder.call_method(query, "alias", self.text(clauses["alias"])))
    for source, alias in clauses.get(key, []):
        statements.append(builder.call_method(query, key, self.source(source, alias)))
    return statements


def insert_conflict(self, query, table, clauses):
    """The insert `query`'s "conflict" clause (sqlite, pg): `do_update`, `do_nothing`, `do_nothing_on` or another
    field-less `insert_conflict` constructor."""
    builder = self.builder
    if "conflict" not in clauses:
        return []
    conflict = clauses["conflict"]
    if conflict[0] == "do_update":
        return [
            builder.call_method(
                query,
                "on_conflict_do_update",
                builder.tuple(self.fields(table, conflict[1]), self.set_values(table, conflict[2])),
            )
        ]
    if conflict[0] == "do_nothing":
        return [builder.call_method(query, "on_conflict_do_nothing", builder.tuple())]
    if conflict[0] == "do_nothing_on":
        return [
            builder.call_method(
                query,
                "on_conflict",
                builder.call(self.library("insert_conflict", "do_nothing_on"), self.fields(table, conflict[1])),
            )
        ]
    return [
        builder.call_method(
            query, "on_conflict", builder.call(self.library("insert_conflict", conflict[0]), builder.tuple())
        )
    ]


# ---- versions and migrations


def version(self, ops, bind):
    """The statements making the version `bind` of the ops (each by the case's `operation_<kind>(operation, bind)`)."""
    builder = self.builder
    out = [builder.let(bind, builder.call(self.library("version", "new"), builder.tuple()))]
    for operation in ops:
        out += getattr(self, "operation_" + operation[0])(operation, bind)
    out.append(builder.call(self.library("version", "build"), builder.use(bind)))
    return out


def operation_custom(self, operation, bind):
    """`("custom", id, rust name, base[, renamed from])` (sqlite, pg)."""
    builder = self.builder
    custom_id, rust_name, base = operation[1:4]
    out = [
        builder.let(
            "custom_" + custom_id,
            builder.call(
                self.library("version", "custom_type"),
                builder.tuple(
                    builder.use(bind),
                    self.text(custom_id),
                    self.text(rust_name),
                    builder.call(self.library("types", base), builder.tuple()),
                ),
            ),
        )
    ]
    if len(operation) > 4:
        out.append(
            builder.call(
                self.library("custom_type", "renamed_from"),
                builder.tuple(self.schema_use("custom_" + custom_id), self.text(operation[4])),
            )
        )
    return out


def operation_table(self, operation, bind):
    builder = self.builder
    out = [
        builder.let(
            table_variable(operation[1]),
            builder.call(
                self.library("version", "table"),
                builder.tuple(builder.use(bind), self.text(operation[1])),
            ),
        )
    ]
    if len(operation) > 2:
        out.append(
            builder.call(
                self.library("table", "renamed_from"),
                builder.tuple(self.schema_use(table_variable(operation[1])), self.text(operation[2])),
            )
        )
    return out


def operation_field(self, operation, bind):
    """`("field", table, name, (prim or "ct:<custom>", mods...))`: each mod but `("renamed", from)` applied by the
    case's `field_modifier(field_type, modifier)`."""
    builder = self.builder
    _, table, name, type_ = operation
    if type_[0].startswith("ct:"):
        field_type = builder.call(self.library("custom_type", "field_type"), self.schema_use("custom_" + type_[0][3:]))
    else:
        field_type = builder.call(self.library("fields", type_[0]), builder.tuple())
    renamed = None
    for modifier in type_[1:]:
        if modifier[0] == "renamed":
            renamed = modifier[1]
        else:
            field_type = self.field_modifier(field_type, modifier)
    out = [
        builder.let(
            field_variable(table, name),
            builder.call(
                self.library("table", "field"),
                builder.tuple(self.schema_use(table_variable(table)), self.text(name), field_type),
            ),
        )
    ]
    if renamed is not None:
        out.append(
            builder.call(
                self.library("field", "renamed_from"),
                builder.tuple(self.schema_use(field_variable(table, name)), self.text(renamed)),
            )
        )
    return out


def field_modifier(self, field_type, modifier):
    """sqlite, pg: `"opt"` or `("fill", expr)`."""
    builder = self.builder
    if modifier == "opt":
        return builder.call(self.library("fields", "opt"), field_type)
    if modifier[0] == "fill":
        return builder.call(self.library("fields", "migrate_fill"), builder.tuple(field_type, self.expr(modifier[1])))
    raise ValueError(modifier)


def field_vars(self, table, names):
    """The list of the fields `names` of the table `t`."""
    return self.list_new(
        self.library("field", "type"), *[self.schema_use(field_variable(table, field_name)) for field_name in names]
    )


def renamed(self, kind, var, renamed_from):
    """`<kind>.renamed_from(var, renamed_from)` when `renamed_from`."""
    builder = self.builder
    return (
        [
            builder.call(
                self.library(kind, "renamed_from"),
                builder.tuple(builder.use(var), self.text(renamed_from)),
            )
        ]
        if renamed_from
        else []
    )


def table_fields_let(self, var, method, table, name, fields_, kind, renamed_from):
    """`let var = table.<method>(table, name, fields)`, then `<kind>.renamed_from(var, renamed_from)` when
    `renamed_from`."""
    builder = self.builder
    field_list = field_vars(self, table, fields_)
    return [
        builder.let(
            var,
            builder.call(
                self.library("table", method),
                builder.tuple(self.schema_use(table_variable(table)), self.text(name), field_list),
            ),
        ),
        *renamed(self, kind, var, renamed_from),
    ]


def operation_index(self, operation, bind):
    _, table, name, fields_, unique, renamed_from = operation
    return table_fields_let(
        self, "index", "unique_index" if unique else "index", table, name, fields_, "index", renamed_from
    )


def operation_pk(self, operation, bind):
    """`("pk", table, name, fields, renamed from)` (sqlite, pg)."""
    _, table, name, fields_, renamed_from = operation
    return table_fields_let(self, "constraint", "primary_key", table, name, fields_, "constraint", renamed_from)


def foreign_key_let(self, table, name, remote, pairs):
    """`let constraint = table.foreign_key(...)` of the `(local, remote)` field name pairs."""
    builder = self.builder
    field_type = self.library("field", "type")
    field_pairs = self.list_new(
        builder.tuple(field_type, field_type),
        *[
            builder.tuple(
                self.schema_use(field_variable(table, local_field)),
                self.schema_use(field_variable(remote, remote_field)),
            )
            for local_field, remote_field in pairs
        ],
    )
    return builder.let(
        "constraint",
        builder.call(
            self.library("table", "foreign_key"),
            builder.tuple(self.schema_use(table_variable(table)), self.text(name), field_pairs),
        ),
    )


def operation_fk(self, operation, bind):
    """`("fk", table, name, remote table, field pairs, renamed from)` (sqlite, pg)."""
    _, table, name, remote, pairs, renamed_from = operation
    return [foreign_key_let(self, table, name, remote, pairs), *renamed(self, "constraint", "constraint", renamed_from)]


def migration_statement_logs(self, migrated_version):
    """A log line per statement of the migrated version `migrated_version` (the expr of the variable)."""
    builder = self.builder
    return builder.foreach(
        builder.field(migrated_version(), "statements"),
        "statement",
        self.log(
            builder.concatenate(
                self.text("v"),
                builder.to_string(builder.field(migrated_version(), "version")),
                self.text(": "),
                builder.use("statement"),
            )
        ),
    )


def migration(self, name, versions):
    """Migrate through the versions, logging each version's statements (`migration_version_log`) or the errors."""
    builder = self.builder
    out = [self.log(self.text("== " + name))]
    out.append(builder.let("versions", builder.call_method(versions_type(self), "new", builder.tuple())))
    for i, ops in enumerate(versions):
        out.append(
            builder.sequence(
                *self.version(ops, "version"),
                builder.push(
                    builder.use("versions"),
                    builder.tuple(
                        self.module_builder.as_(builder.number(i), self.module_builder.types_long()),
                        builder.use("version"),
                    ),
                ),
            )
        )
    out.append(builder.call(builder.field(builder.use("report"), "report_migration"), builder.use("versions")))
    return builder.sequence(*out)


def versions_type(self):
    """The type of a migration's versions: (number, version) pairs."""
    builder = self.builder
    return self.alias(
        "versions_type",
        lambda: builder.list_type(builder.tuple(self.module_builder.types_long(), self.library("version", "type"))),
    )


def report_migration_body(self, versions):
    """Migrate through `versions`, logging each migrated version (`migration_version_log`) or the errors."""
    builder = self.builder
    return builder.match_of(
        builder.call(self.library("migrate"), versions),
        "result",
        None,
        (
            "ok",
            builder.foreach(
                builder.field(builder.use("result"), "versions"),
                "migrated_version",
                self.migration_version_log(lambda: builder.use("migrated_version")),
            ),
        ),
        ("err", log_errors(self, builder.use("result"))),
    )


def log_errors(self, errors):
    """A log line per error of the list `errors`."""
    builder = self.builder
    return builder.foreach(errors, "error", self.log(builder.concatenate(self.text("err: "), builder.use("error"))))


def query_case(self, name, ops, spec):
    """Logs the case `name`, then builds its query on the schema constant of its version ops and reports the
    result (`report_query`)."""
    builder = self.builder
    self.schema = self.schemas[repr(ops)]
    out = builder.sequence(
        self.log(self.text("== " + name)),
        builder.call(
            builder.field(builder.use("report"), "report_query"),
            builder.call(self.library("build_query"), builder.tuple(self.schema_use("version"), self.query(spec))),
        ),
    )
    self.schema = None
    return out


def schema_let(self, ops, bind):
    """`let bind = {...}`: the version of `ops`, built, with its tables, fields and custom types (the record a case's
    query reads them from)."""
    builder = self.builder
    statements = self.version(ops, "version")
    names = []
    for statement in statements:
        variant = statement["variant"]
        if "bind" in variant:
            bound = variant["bind"]["name"]["variant"]["literal"]["str"]
            if bound == "version" or bound.startswith(("table_", "field_", "custom_")):
                names.append(bound)
    return builder.let(
        bind,
        builder.sequence(
            *statements, builder.return_(builder.record(*[entry(name, builder.use(name)) for name in names]))
        ),
    )


def functions(self, functions):
    """The module's own functions, each `(name, argument type, result type or None, exception type or None, body)`:
    declared in the definition set `functions_definer` (the module's name qualifying them), `body(argument)` the body
    over the argument, staged (the library lowered into it: `lowered`), each bound as `name` after the set is
    finished."""
    builder, module_builder = self.builder, self.module_builder
    prefix = builder.project + "." + builder.builder_module + "."
    out = [builder.let("functions_definer", builder.define())]
    for name, argument_type, result_type, exception_type, body in functions:
        out.append(
            builder.let(name + "_definition", builder.define_function(builder.use("functions_definer"), prefix + name))
        )
        self.lowered = True
        staged = builder.stage(body(builder.use("arg")))
        self.lowered = False
        out.append(
            builder.function_implementation(
                builder.use(name + "_definition"),
                argument_type,
                (
                    module_builder.option_none_type()
                    if result_type is None
                    else module_builder.option_some_type(result_type)
                ),
                (
                    module_builder.option_none_type()
                    if exception_type is None
                    else module_builder.option_some_type(exception_type)
                ),
                staged,
            )
        )
    out.append(builder.finish(builder.use("functions_definer")))
    for name, *_ in functions:
        out.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))
    return out


def report_functions(self, library_file):
    """`report = {report_query, report_migration}`: `report_query` (a built query's parts or errors,
    `report_query_body`) and `report_migration` (`report_migration_body`), defined in a block one stage up (a function
    is called one stage above its definition; the block imports the library itself)."""
    builder = self.builder
    module_builder = self.module_builder
    query_type = builder.field(builder.use("library"), "query_res", "type")
    version_type = builder.field(builder.use("library"), "version", "type")
    versions = builder.list_type(builder.tuple(module_builder.types_long(), version_type))
    names = ["report_query", "report_migration"]
    block = functions(
        self,
        [
            ("report_query", query_type, None, None, self.report_query_body),
            ("report_migration", versions, None, None, self.report_migration_body),
        ],
    )
    return builder.let(
        "report",
        builder.lower(
            builder.sequence(
                builder.let("library", builder.import_local("library", library_file)),
                *block,
                builder.return_(builder.record(*[entry(name, builder.use(name)) for name in names])),
            )
        ),
    )


def module(builder, case, library_file, spec):
    """The test module: the library as `library`, the report functions, then the spec's migrations, a schema constant
    per distinct version of its queries, and the queries on the case `case`."""
    top = [builder.let("library", builder.import_local("library", library_file))]
    top.append(case.report_functions(library_file))
    for name, versions in spec.migrations():
        top.append(case.migration(name, versions))
    case.schemas = {}
    for _, ops, _ in spec.QUERIES:
        if repr(ops) not in case.schemas:
            case.schemas[repr(ops)] = "schema_" + str(len(case.schemas) + 1)
            top.append(case.schema_let(ops, case.schemas[repr(ops)]))
    for name, ops, query in spec.QUERIES:
        top.append(case.query_case(name, ops, query))
    return top[:1] + case.module_aliases(top[1:])


def macro_expr(renderer, spec, base):
    """The query macro's forms the db cases (sqlite_db_spec.py, pg_db_spec.py) need beyond the dialect's `Case.expr`
    (`base`, rendering every other form): `("null", "any_null")` (the macro's `null`, of type AnyNull) and `("agg",
    call, condition or None, [(expression, order)...])` (the function call `call` with the aggregate clauses `filter
    (where condition)` and the in-argument `order by`)."""
    if spec == ("null", "any_null"):
        builder, module_builder = renderer.builder, renderer.module_builder
        simple = builder.record(
            entry("custom", renderer.option_none(renderer.string_type())),
            entry("type", builder.call(renderer.library("primitives", "any_null"), builder.tuple())),
        )
        false_constant = module_builder.as_(builder.boolean(False), module_builder.types_bool())
        any_null = module_builder.as_(
            builder.record(entry("arr", false_constant), entry("opt", false_constant), entry("type", simple)),
            renderer.library("types", "type"),
        )
        return builder.call(renderer.library("expr", "lit_null"), any_null)
    if spec[0] == "agg":
        builder, module_builder = renderer.builder, renderer.module_builder
        _, call, filter_, order = spec

        def call_field(key):
            return builder.field(builder.use("call"), key)

        expr_type = renderer.library("expr", "type")
        order_by = renderer.list_new(
            renderer.library("expr", "order_by_type"),
            *[
                module_builder.as_(
                    builder.record(
                        entry("expr", renderer.expr(ordered)),
                        entry("order", builder.call(renderer.library("order", direction), builder.tuple())),
                    ),
                    renderer.library("expr", "order_by_type"),
                )
                for ordered, direction in order
            ],
        )
        changed = module_builder.as_(
            builder.record(
                *[entry(key, call_field(key)) for key in ["func", "args", "compute_type", "distinct"]],
                entry(
                    "filter",
                    (
                        renderer.option_none(expr_type)
                        if filter_ is None
                        else renderer.option_some(expr_type, renderer.expr(filter_))
                    ),
                ),
                entry("order_by", order_by),
            ),
            renderer.library("expr", "call_type"),
        )
        return builder.match_of(
            builder.call_method_no_argument(renderer.expr(call), "view"),
            "call",
            builder.module_builder.panic(renderer.text("aggregate clauses on a non-call")),
            ("call", builder.call(renderer.library("expr", "call"), changed)),
        )
    return base(renderer, spec)
