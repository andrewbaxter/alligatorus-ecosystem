"""good-ormning-sqlite-db-<case>.atz: one of the crate's sqlite integration tests (sqlite_db_spec.py, `case_name`) on a
real database, an llvm app over sqlite-3.51.atz (tests/ormning/good-ormning-sqlite-db-<case>.att runs it). At compile
time good-ormning-sqlite.atz builds each case's versions and queries; the migration statements (one text per version,
run with `exec`) and the query texts become constant texts of the app, and each parameter is bound by its placeholder
name (`?N`, from the built query's parameters). At run time every case runs on a fresh in-memory database; a failed
check prints `fail <case>: <check>` and counts, an SQLite failure prints `fail <case>: threw` and counts (a query
expected to fail is run in its own catch). The exit status is the number of failures.
Each case's connection has sqlite-rarray-3.51.atz's `rarray` module registered, and an array parameter value is an
array of its elements (built as a `values`, then shared with `new`) bound with `bind_array`, as the crate binds its
`Rc<Vec<Value>>` arrays.
"""

from ..llvm.app import module_function, llvm_setup, main_function
from ..root_mode import APP, root_mode_finish
from ..sqlite.sqlite import FILE as SQLITE_FILE
from ..sqlite.sqlite_rarray import FILE as RARRAY_FILE
from . import sqlite
from . import sqlite_db_spec as spec
from ..source_builder import entry
from .sqlite_test import Case


class CaseDb(Case):
    """sqlite_test.py's case renderer, plus the query macro's forms the spec cases need: `("null", "any_null")` (the
    macro's `null`, of type AnyNull) and `("agg", call, cond or None, [(x, order)...])` (the function call `call`
    with the aggregate clauses `filter (where cond)` and the in-argument `order by`)."""

    def expr(self, spec):
        if spec == ("null", "any_null"):
            builder, module_builder = self.builder, self.module_builder
            simple = builder.record(
                entry("custom", builder.option_none(module_builder.types_string())),
                entry("type", builder.call(self.library("primitives", "any_null"), builder.tuple())),
            )
            false_constant = module_builder.as_(builder.boolean(False), module_builder.types_bool())
            any_null = module_builder.as_(
                builder.record(entry("arr", false_constant), entry("opt", false_constant), entry("type", simple)),
                self.library("types", "type"),
            )
            return builder.call(self.library("expr", "lit_null"), any_null)
        if spec[0] == "agg":
            builder, module_builder = self.builder, self.module_builder
            _, call, filter_, order = spec

            def call_field(key):
                return builder.field(builder.use("call"), key)

            expr_type = self.library("expr", "type")
            order_by = builder.list_new(
                self.library("expr", "order_by_type"),
                *[
                    module_builder.as_(
                        builder.record(
                            entry("expr", self.expr(ordered)),
                            entry("order", builder.call(self.library("order", direction), builder.tuple())),
                        ),
                        self.library("expr", "order_by_type"),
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
                            builder.option_none(expr_type)
                            if filter_ is None
                            else builder.option_some(expr_type, self.expr(filter_))
                        ),
                    ),
                    entry("order_by", order_by),
                ),
                self.library("expr", "call_type"),
            )
            return builder.match_of(
                builder.call_method_no_argument(self.expr(call), "view"),
                "call",
                builder.module_builder.panic(builder.string_constant("aggregate clauses on a non-call")),
                ("call", builder.call(self.library("expr", "call"), changed)),
            )
        return Case.expr(self, spec)


def _parameters(spec, out):
    """The parameter names of the spec expression/query `spec`, in first-appearance order, into `out`."""
    if isinstance(spec, tuple):
        # a parameter, or the array parameter of an `rarray` source
        if len(spec) == 3 and spec[0] in ("param", "rarray", "grarray") and isinstance(spec[1], str):
            if spec[1] not in out:
                out.append(spec[1])
            return
        for item in spec:
            _parameters(item, out)
    elif isinstance(spec, list):
        for item in spec:
            _parameters(item, out)
    elif isinstance(spec, dict):
        for item in spec.values():
            _parameters(item, out)


class Texts:
    """The case's host texts: each gets an index in the host list `texts_<case>` and a constant text binding."""

    def __init__(self, case):
        self.case = case
        self.count = 0

    def add(self):
        i = self.count
        self.count += 1
        return i

    def binding(self, i):
        return "text_" + self.case + "_" + str(i)


def _host(builder, renderer, case, texts):
    """Top-level statements building the case's versions and queries and filling `texts_<case>`; returns the per-step
    text indices: {("query", step index): (sql index, {param: index})} and the migration indices."""
    name = case["name"]
    texts_list = "texts_" + name
    versions_list = "versions_" + name
    out = [
        builder.let(texts_list, builder.list_new(builder.module_builder.types_string())),
        builder.let(
            versions_list,
            builder.list_new(builder.tuple(builder.module_builder.types_long(), renderer.library("version", "type"))),
        ),
    ]
    queries = {}
    for number, ops in case["versions"]:
        block = renderer.version(ops, "version")
        block.append(
            builder.push(
                builder.use(versions_list),
                builder.tuple(
                    builder.module_builder.as_(builder.number(number), builder.module_builder.types_long()),
                    builder.use("version"),
                ),
            )
        )
        for step_index, step in enumerate(case["steps"]):
            if step[0] != "query" or step[1] != number:
                continue
            names = []
            _parameters(step[2], names)
            sql_index = texts.add()
            parameter_indices = {parameter_name: texts.add() for parameter_name in names}
            queries[step_index] = (sql_index, parameter_indices)
            block.append(
                builder.let(
                    "query_result",
                    builder.call(
                        renderer.library("build_query"), builder.tuple(builder.use("version"), renderer.query(step[2]))
                    ),
                )
            )
            ok_statements = [builder.push(builder.use(texts_list), builder.field(builder.use("result"), "sql"))]
            for parameter_name in names:
                ok_statements.append(
                    builder.push(
                        builder.use(texts_list),
                        builder.module_builder.labeled(
                            "parameter_index",
                            builder.sequence(
                                builder.let(
                                    "parameter_counter", builder.record(builder.entry("value", builder.int_of(1)))
                                ),
                                builder.foreach(
                                    builder.field(builder.use("result"), "args"),
                                    "argument",
                                    builder.sequence(
                                        builder.if_only(
                                            builder.equal(
                                                builder.field(builder.use("argument"), "name"),
                                                builder.string_constant(parameter_name),
                                            ),
                                            builder.module_builder.return_to(
                                                "parameter_index",
                                                builder.concatenate(
                                                    builder.string_constant("?"),
                                                    builder.to_string(
                                                        builder.field(builder.use("parameter_counter"), "value")
                                                    ),
                                                ),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("parameter_counter"), "value")),
                                    ),
                                ),
                                builder.module_builder.panic(
                                    builder.string_constant(name + ": no parameter " + parameter_name)
                                ),
                            ),
                        ),
                    )
                )
            block.append(
                builder.match_of(
                    builder.use("query_result"),
                    "result",
                    None,
                    ("ok", builder.sequence(*ok_statements)),
                    (
                        "err",
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string_constant(name + ": "), builder.join(builder.use("result"), "\n")
                            )
                        ),
                    ),
                )
            )
        out.append(builder.sequence(*block))
    migration_indices = {"init": texts.add(), "set": texts.add(), "get": texts.add()}
    for number, _ in case["versions"]:
        migration_indices[number] = texts.add()

    def script(statements):
        return builder.join(statements, ";\n")

    ok_statements = [
        builder.push(builder.use(texts_list), script(builder.field(builder.use("migration"), "initialize"))),
        builder.push(builder.use(texts_list), builder.field(builder.use("migration"), "set_version")),
        builder.push(builder.use(texts_list), builder.field(builder.use("migration"), "get_version")),
        builder.foreach(
            builder.field(builder.use("migration"), "versions"),
            "migrated_version",
            builder.push(builder.use(texts_list), script(builder.field(builder.use("migrated_version"), "statements"))),
        ),
    ]
    out.append(
        builder.match_of(
            builder.call(renderer.library("migrate"), builder.use(versions_list)),
            "migration",
            None,
            ("ok", builder.sequence(*ok_statements)),
            (
                "err",
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string_constant(name + ": "), builder.join(builder.use("migration"), "\n")
                    )
                ),
            ),
        )
    )
    for i in range(texts.count):
        out.append(
            builder.let(
                texts.binding(i),
                builder.call(
                    builder.field(builder.use("llvm"), "c_string_dependency"),
                    builder.record(
                        builder.entry("name", builder.string(texts.binding(i))),
                        builder.entry("text", builder.call_method(builder.use(texts_list), "get", builder.int_of(i))),
                    ),
                ),
            )
        )
    return out, queries, migration_indices


def module(builder, case_name):
    renderer = CaseDb(builder)
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sqlite", builder.import_local("sqlite", SQLITE_FILE)))
    top.append(builder.let("library", builder.import_local("library", sqlite.FILE)))
    top.append(builder.let("rarray", builder.import_local("sqlite", RARRAY_FILE)))
    top.append(
        builder.let(
            "rarray_module", builder.call(builder.field(builder.use("rarray"), "module"), builder.use("llvm_module"))
        )
    )
    top.append(builder.let("type_i64", builder.field(builder.use("llvm"), "i64")))
    top.append(
        builder.let(
            "case_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    literals = {}

    def literal(text):
        """A constant text of the spec (labels, bound text values)."""
        if text not in literals:
            binding = "literal_" + str(len(literals))
            literals[text] = binding
            top.append(
                builder.let(
                    binding,
                    builder.call(
                        builder.field(builder.use("llvm"), "c_string_dependency"),
                        builder.record(
                            builder.entry("name", builder.string(binding)), builder.entry("text", builder.string(text))
                        ),
                    ),
                )
            )
        return literals[text]

    def lowered(name):
        return builder.lower(builder.use(name))

    def sqlite_function(name):
        return builder.lower(builder.field(builder.use("sqlite"), name))

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lowered("type_i32"))

    def i64(number):
        return builder.module_builder.as_(builder.number(number), lowered("type_i64"))

    def text(name):
        return builder.module_builder.as_(builder.call(lowered(name), builder.tuple()), sqlite_function("bytes_of"))

    def call(name, *arguments):
        return builder.call(sqlite_function(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def rarray_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(builder.use("rarray"), name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def rarray_module_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(builder.use("rarray_module"), name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    puts = builder.lower(builder.field(builder.use("libc"), "puts"))

    case_names = []
    for case in [candidate for candidate in spec.CASES if candidate["name"] == case_name]:
        name = case["name"]
        texts = Texts(name)
        host, queries, migration_indices = _host(builder, renderer, case, texts)
        top += host

        def failed(what, name=name):
            """Prints `fail <case>: <what>` and counts it."""
            return builder.sequence(
                builder.call(
                    puts,
                    builder.module_builder.field(
                        builder.call(lowered(literal("fail " + name + ": " + what)), builder.tuple()), builder.number(0)
                    ),
                ),
                builder.module_builder.set(
                    builder.use("fails"), builder.module_builder.operator_add(builder.use("fails"), builder.number(1))
                ),
            )

        def check(condition, what):
            return builder.if_only(builder.not_(condition), failed(what))

        def column(statement, column_index, value, where):
            if value is None:
                return [
                    check(
                        builder.equal(call("column_type", statement, i32(column_index)), sqlite_function("type_null")),
                        where + " null",
                    )
                ]
            if isinstance(value, bool) or isinstance(value, int):
                return [
                    check(
                        builder.equal(call("column_int64", statement, i32(column_index)), builder.number(int(value))),
                        where + " = " + str(value),
                    )
                ]
            if isinstance(value, float):
                return [
                    check(
                        builder.equal(call("column_double", statement, i32(column_index)), builder.number(value)),
                        where + " = " + repr(value),
                    )
                ]
            is_blob = isinstance(value, tuple)
            raw = (value[1] if is_blob else value).encode()
            got = "column_" + str(column_index)
            out = [builder.let(got, call("column_blob" if is_blob else "column_text", statement, i32(column_index)))]
            out.append(
                check(
                    builder.equal(builder.field(builder.use(got), "len"), builder.number(len(raw))),
                    where + " length " + str(len(raw)),
                )
            )
            for byte_index, byte in enumerate(raw):
                out.append(
                    check(
                        builder.equal(
                            builder.call(builder.field(builder.use(got), "at"), builder.number(byte_index)),
                            builder.number(byte),
                        ),
                        where + " byte " + str(byte_index),
                    )
                )
            return out

        def push(array, value):
            """Appends `value` (a spec value) to the array elements `array`."""
            if value is None:
                return rarray_call("push_null", array)
            if isinstance(value, bool) or isinstance(value, int):
                return rarray_call("push_int64", array, i64(int(value)))
            if isinstance(value, float):
                return rarray_call(
                    "push_double",
                    array,
                    builder.module_builder.as_(
                        builder.number(value), builder.field(builder.lower(builder.use("llvm")), "f64")
                    ),
                )
            if isinstance(value, tuple):
                return rarray_call("push_blob", array, text(literal(value[1])))
            return rarray_call("push_text", array, text(literal(value)))

        def bind(statement, index, value, array_name):
            """Statements binding `value` (a spec value; an array made as `array_name`) to the parameter `index`."""
            if value is None:
                return [call("bind_null", statement, index)]
            if isinstance(value, bool) or isinstance(value, int):
                return [call("bind_int64", statement, index, i64(int(value)))]
            if isinstance(value, float):
                return [
                    call(
                        "bind_double",
                        statement,
                        index,
                        builder.module_builder.as_(
                            builder.number(value), builder.field(builder.lower(builder.use("llvm")), "f64")
                        ),
                    )
                ]
            if isinstance(value, tuple) and value[0] == "array":
                return [
                    builder.let(array_name + "_values", rarray_call("values_new", builder.tuple())),
                    *[push(builder.use(array_name + "_values"), element) for element in value[1]],
                    builder.let(
                        array_name,
                        rarray_call(
                            "new",
                            builder.call(builder.field(builder.use(array_name + "_values"), "move"), builder.tuple()),
                        ),
                    ),
                    rarray_module_call("bind_array", statement, index, builder.use(array_name)),
                ]
            if isinstance(value, tuple):
                return [call("bind_blob", statement, index, text(literal(value[1])))]
            return [call("bind_text", statement, index, text(literal(value)))]

        statements = [
            builder.let("database", call("open", text(literal(":memory:")), sqlite_function("open_readwrite"))),
            rarray_module_call("register", builder.use("database")),
        ]
        applied = []
        for step_index, step in enumerate(case["steps"]):
            kind = step[0]
            if kind == "migrate":
                if not applied:
                    statements.append(
                        call("exec", builder.use("database"), text(texts.binding(migration_indices["init"])))
                    )
                for number, _ in case["versions"]:
                    if number in applied:
                        continue
                    statements.append(
                        call("exec", builder.use("database"), text(texts.binding(migration_indices[number])))
                    )
                    set_version = "set_version_" + str(step_index) + "_" + str(number)
                    statements.append(
                        builder.let(
                            set_version,
                            call("prepare", builder.use("database"), text(texts.binding(migration_indices["set"]))),
                        )
                    )
                    statements.append(call("bind_int64", builder.use(set_version), i32(1), i64(number)))
                    statements.append(
                        check(builder.not_(call("step", builder.use(set_version))), "store version " + str(number))
                    )
                    applied.append(number)
                    if number == step[1]:
                        break
            elif kind == "version":
                get_version = "get_version_" + str(step_index)
                stored = -1 if step[1] is None else step[1]
                statements.append(call("exec", builder.use("database"), text(texts.binding(migration_indices["init"]))))
                statements.append(
                    builder.let(
                        get_version,
                        call("prepare", builder.use("database"), text(texts.binding(migration_indices["get"]))),
                    )
                )
                statements.append(check(call("step", builder.use(get_version)), "version row"))
                statements.append(
                    check(
                        builder.equal(call("column_int64", builder.use(get_version), i32(0)), builder.number(stored)),
                        "version " + str(stored),
                    )
                )
            elif kind == "query":
                _, number, _, parameters, expect = step
                sql_index, parameter_indices = queries[step_index]
                statement_name = "statement_" + str(step_index)
                where = "step " + str(step_index)
                statements.append(
                    builder.let(
                        statement_name, call("prepare", builder.use("database"), text(texts.binding(sql_index)))
                    )
                )
                for parameter_name, parameter_text_index in parameter_indices.items():
                    index_name = "index_" + str(step_index) + "_" + parameter_name
                    statements.append(
                        builder.let(
                            index_name,
                            call(
                                "bind_parameter_index",
                                builder.use(statement_name),
                                text(texts.binding(parameter_text_index)),
                            ),
                        )
                    )
                    statements.append(
                        check(
                            builder.not_(builder.equal(builder.use(index_name), builder.number(0))),
                            where + " param " + parameter_name,
                        )
                    )
                    statements += bind(
                        builder.use(statement_name),
                        builder.use(index_name),
                        parameters[parameter_name],
                        "array_" + str(step_index) + "_" + parameter_name,
                    )
                if expect == "fail":
                    statements.append(
                        builder.module_builder.try_catch_finally(
                            builder.sequence(call("step", builder.use(statement_name)), failed(where + " succeeded")),
                            ("err", lowered("type_i32"), builder.sequence()),
                            None,
                        )
                    )
                    continue
                rows = [None] * expect if isinstance(expect, int) else expect or []
                for row_index, row in enumerate(rows):
                    statements.append(
                        check(call("step", builder.use(statement_name)), where + " row " + str(row_index))
                    )
                    for column_index, value in enumerate(row or []):
                        statements += column(
                            builder.use(statement_name),
                            column_index,
                            value,
                            where + " row " + str(row_index) + " col " + str(column_index),
                        )
                statements.append(
                    check(builder.not_(call("step", builder.use(statement_name))), where + " no more rows")
                )
            else:
                raise ValueError(step)
        body = builder.sequence(
            builder.let("fails", i32(0)),
            builder.module_builder.try_catch_finally(
                builder.sequence(*statements),
                (
                    "err",
                    lowered("type_i32"),
                    failed("threw"),
                ),
                None,
            ),
            builder.return_(builder.use("fails")),
        )
        function_name = "case_" + name
        top.append(module_function(builder, "llvm", "llvm_module", function_name, [], "case_function_type", body))
        case_names.append(function_name)
    main_body = builder.sequence(
        builder.let("fails", i32(0)),
        *[
            builder.module_builder.set(
                builder.use("fails"),
                builder.module_builder.operator_add(
                    builder.use("fails"), builder.call(lowered(function_name), builder.tuple())
                ),
            )
            for function_name in case_names
        ],
        builder.return_(builder.use("fails")),
    )
    top.append(main_function(builder, "llvm_module", "case_function_type", main_body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
