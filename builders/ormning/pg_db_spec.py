"""The crate's postgres integration tests (good-ormning `source/integration_tests`: `build_pg.rs` and `tests/pg.rs`),
ported as data for good_ormning_pg_db_<case>.atz (pg_db_test.py), which runs each case on a real database through the
async postgres client and good_ormning_pg_uv.atz's typed query functions.

A case is `{name, database, versions, steps}`:
- `name`: the test's name without `test_`.
- `database`: the crate's database name (`db_name` of build_pg.rs, the `good_module!` name).
- `versions`: `[(number, ops), ...]`, consecutive numbers in migration order, `ops` a version as in pg_spec.py (the
  version builder ops: `custom`, `table`, `field`, `index`, `pk`, `fk`), in build_pg.rs's builder call order.
- `steps`, run in order on a fresh database:
  - `("migrate", callbacks)`: the crate's `migrate(db, callback)` (always to the latest version): `callbacks` is
    `{version: [query step, ...]}`, the callback's arm for that version (`dbm::Db<Name>Versions::V<n>`): its query steps
    run on the migration's transaction right after that version's statements and version number (`{}` is `None`).
  - `("query", version, query, parameters, expect)`: `query` built against version `version` (the macro's version
    argument, else the latest), then run with `parameters`, its result checked by `expect`.
    `query` is a pg_spec.py query (`("select", source, clauses, res_count)`, `("insert", table, values, clauses,
    res_count)`, `("update", table, values, clauses, res_count)`, `("delete", table, clauses, res_count)`) whose
    res_count is the macro's: `good_query!` none, `good_query_opt!` maybe_one, `good_query_one!` one,
    `good_query_many!` many.
    `parameters` is `[(name, type, value), ...]` in the macro's parameter order (the order of the generated function's
    arguments): every `("param", name, type)` of the query once, `type` its pg_spec.py type (`(primitive or
    "ct:<custom id>", modifiers...)`, modifiers `"opt"`, `"arr"`; the macro's `string` is `str`, `utctime_s_chrono`
    `utctime_s`, a custom type name `ct:<name>`), `value` the value the test passes.
    `expect`:
    - `("ok",)`: the query succeeds, its result unchecked;
    - `("fail",)`: the query fails (the test's `.is_err()`);
    - `("eq", result, types)`: the result is exactly `result`: none: never (`("ok",)` instead), maybe_one: None (no
      row) or the row, one: the row, many: the list of rows in order;
    - `("some",)`: a maybe_one query returns a row (`.is_some()`), its values unchecked (`("some", types)` were the
      row's type asserted: no test does);
    - `("len", n)`: a many query returns `n` rows (`.len()`), their values unchecked;
    - `("unordered", rows, types)`: a many query returns `rows` in some order (the test sorts the result before
      comparing);
    - `("partial", [checks, ...], types)`: the query returns exactly `len(checks)` rows (one: its single row) and row
      `i`'s outputs named in `checks[i]` (`{output: check}`) pass their check: `("eq", value)` or `("after",
      milliseconds)` (a time later than `milliseconds`); the other outputs are unchecked.
    A row is its value when the query has one output (the crate's generated function returns the value itself), else
    `{output name: value}`.
    `types`, the last element of an expectation reading outputs, is the expected type of every compared output (the
    driver asserts the built query's output types): a bare type when the query has one output, else `{output name:
    type}` naming exactly the compared outputs (`eq`: all of them; `partial`: the checked ones; an output the test
    never compares has no entry), None when no output is compared (`("eq", None, None)`, a maybe_one without row). A
    type is written like a parameter's: `(primitive or "ct:<custom id>", modifiers...)` (`("i64",)`, `("i32", "opt")`,
    `("str", "opt")`, `("ct:MyI64",)`), the primitive one of PRIMITIVES. The types are the Rust test's assertions: the
    literal's suffix (`1i64`, `4000000000u32`, `5.0f64`), `Some(..)` against a plain value (an optional output; a
    maybe_one's `Some(row)` is the row's presence, not an option output), `String`/`&str` str, `true` bool, a float
    literal f64, a compared variable's or struct field's declared type (`ref_date`, `MyI64(7)`, `x_0`), an unsuffixed
    int literal the i32 of the compared field (the queries' fields are declared i32 in build_pg.rs) except where
    postgres fixes the result type and the test's tokio-postgres decoding is strict about it (`count(..)` i64 like the
    `1i64` assertions on `count(*)`, `with ordinality` i64, `generate_series(int, int)` and a `1` literal i32), an
    `is_none()`/`None` on a one query the field's declared optional type.
  - `("sql", text)`: the statement `text` run as is on the connection (the test's raw `db.0.execute(text, &[])`).
Values (parameters and results), by the type of the parameter or output: integers (i16, i32, i64, u32, auto) int,
f32/f64 float, bool bool, str str, bytes bytes, None NULL (an opt value, a maybe_one without row), a list an arr value,
a utctime (utctime_s, utctime_ms, any_time) int milliseconds since the epoch (UTC), a fixed offset time `(milliseconds,
offset minutes)`, a custom type its base type's value (the test's Rust newtype unwrapped).

Queries are what the crate's query macro (macros/src/convert/pg.rs) makes of each test's SQL:
- a column reference is `("fref", table, field)` (`Expr::Field`; table "" for a bare `"field"`);
- a number literal is `("anyint", n)` if it parses as an i64 else `("anyfloat", x)`, a string `("str", text)`, `true`/
  `false` `("bool", b)`, `null` (also of `is [not] null`) `("null", "any_null")` (type AnyNull, which pg_spec.py's
  `("null", primitive)` can't name: the driver renders it); `-1` is `("prefix", "minus", ("anyint", 1))`, `(x)`
  `("paren", x)`, `(a, b)` and `in (a, b)`'s list `("tuple", [...])`, `array[..]` `("array", [...])`, `x = any(y)`
  `("bin", "in", x, y)`, `x in (select ..)` `("bin", "in", x, ("subsel", select))`;
- `count(*)` is `("fn", "count", ("i32", 1))`, `count(distinct x)` `("fn", "count_distinct", x)`, the macro's known
  functions their helpers.rs helper (`("fn", ...)` of pg_spec.py: `fn_fixed` with its return primitive and opt, ...);
  `filter (where c)` and an in-argument `order by` make `("agg", call, filter or None, [(x, order), ...])` (the call
  `call` with its filter and order by set, which pg_spec.py can't express: the driver renders it, like
  sqlite_db_test.py's);
- every table source is `("table_id", t)` (`JoinSource::Table`, also for a CTE name) aliased by its alias, else by the
  table name (the macro names every table source); `returning *` / `select *` are the tables' fields sorted by id,
  each `("named", field, ("fref", alias, field))`; a select item without `as` is `("expr", x)`;
- `$N` and `${type = value}` are the parameters `pN`; a single-row `values` is the insert's values, several rows its
  `rows` source; `with` is the select's (or delete's) `with_` clause, CTE columns `(name, None)` (inferred, from the
  column list or else the select's output names); `union`/`intersect all`/... are junctions on the first arm, the
  statement's `order by`/`limit`/`offset` on the first arm too.

Port differences from the Rust tests:
- good_query_combinations runs two databases (pg_gen_default and pg_gen_base_insert): here two cases,
  good_query_combinations and good_query_combinations_custom.
- The chrono/jiff variants of a time type are one type (pg_spec.py has no Rust time library, both are `timestamp with
  time zone`): param_custom's MyUtctimeJiff is a `utctime_s` custom type like MyUtctimeChrono, and pg_gen_fixes'
  `default_time_library` is dropped. build_pg.rs's pg_gen_param_utctime_jiff database is used by no test (not here).
- Values are library-neutral: chrono/jiff times are milliseconds since the epoch, custom newtypes their base value;
  the tests' Rust-only details (the `MyString`/`MyI64` wrappers, `&mut client` borrowing in fixes_pg, `into()`
  conversions) have no counterpart.
- The test's sorting (`res.sort()`) is `("unordered", ...)`, its field-by-field assertions on a row are `("eq", ...)`
  when every output is asserted and `("partial", ...)` else (returning_wildcard, the `select *` join and the `now()`
  row of fixes_pg, whose `r.t > 2020-01-01` is `("after", 1577836800000)`).
- build_pg.rs's pg_gen_select_cte builds a `CteBuilder` and drops it (no effect on the schema): not ported.
- The tests' server (pglite through tokio-postgres) is the driver's: a postgres cluster per case.
"""

# the primitives of parameter and output types (the docstring's value kinds)
PRIMITIVES = [
    "i16",
    "i32",
    "i64",
    "u32",
    "auto",
    "f32",
    "f64",
    "bool",
    "str",
    "bytes",
    "utctime_s",
    "utctime_ms",
    "any_time",
]
CUSTOMS = [
    ("MyBool", "bool"),
    ("MyI32", "i32"),
    ("MyI64", "i64"),
    ("MyU32", "u32"),
    ("MyF32", "f32"),
    ("MyF64", "f64"),
    ("MyBytes", "bytes"),
    ("MyString", "str"),
    ("MyUtctimeChrono", "utctime_s"),
    ("MyUtctimeJiff", "utctime_s"),
]
# param_custom's fields x_0.. (their custom types) and the values the test inserts
CUSTOM_FIELDS = [custom_name for custom_name, _ in CUSTOMS[:8]] + [
    "MyUtctimeChrono",
    "MyUtctimeChrono",
    "MyUtctimeJiff",
    "MyUtctimeJiff",
]
CUSTOM_VALUES = [
    True,
    13,
    -22,
    14,
    12.0,
    99.0,
    b"hi",
    "hogo",
    942541333000,  # 1999-11-14 01:02:13 UTC
    929355237000,  # 1999-06-14 10:13:57 UTC
    942541333000,
    929355237000,
]
# 1937-12-01 00:00:00 UTC (param_utctime_chrono), ms
DATE_MILLISECONDS = -1012521600000
# 2020-01-01 00:00:00 UTC (fixes_pg's `now()` lower bound), ms
YEAR_2020 = 1577836800000


def custom(custom_id):
    """The custom type `custom_id` of build_pg.rs (`rust_type("integration_tests::<custom_id>")`)."""
    return ("custom", custom_id, "integration_tests::" + custom_id, dict(CUSTOMS)[custom_id])


# ---- query trees


def parameter(name, primitive, *modifiers):
    return ("param", name, (primitive,) + modifiers)


def field_reference(table, field):
    """`"table"."field"` (table "" for a bare `"field"`)."""
    return ("fref", table, field)


def any_int(number):
    return ("anyint", number)


def any_float(number):
    return ("anyfloat", number)


def string(text):
    return ("str", text)


def boolean(value):
    return ("bool", value)


NULL = ("null", "any_null")


def named(name, tree):
    return ("named", name, tree)


def expression(tree):
    return ("expr", tree)


def returned_field(table, field):
    """`"table"."field" as "field"`."""
    return named(field, field_reference(table, field))


def binary(operator, left, right):
    return ("bin", operator, left, right)


def equals(left, right):
    return binary("equals", left, right)


def and_(left, right):
    return binary("and", left, right)


def negative(number):
    return ("prefix", "minus", any_int(number))


def table_id(table):
    return ("table_id", table)


COUNT = ("fn", "count", ("i32", 1))  # `count(*)`


def select_tree(source, **clauses):
    """A select (pg_spec.py's 3-tuple, for subselects, CTEs, junctions, insert sources): a table source is aliased by
    its table name unless `alias` is given, as the macro names every table source."""
    if source[0] == "table_id" and "alias" not in clauses:
        clauses["alias"] = source[1]
    return ("select", source, clauses)


def select(result_count, source, **clauses):
    return select_tree(source, **clauses) + (result_count,)


def get(result_count, table, *fields, **clauses):
    """`select "table"."field" as "field", ... from "table" ...`."""
    return select(result_count, table_id(table), returns=[returned_field(table, field) for field in fields], **clauses)


def count(table, where):
    """`select count(*) as "x" from "table" where ...` (one)."""
    return select("one", table_id(table), returns=[named("x", COUNT)], where=where)


def join(type_, table, on, alias=None):
    """A join of the table `table` (aliased by its name unless `alias`)."""
    return (type_, table_id(table), table if alias is None else alias, on)


def insert(table, values, result_count="none", **clauses):
    return ("insert", table, values, clauses, result_count)


def update(table, values, result_count="none", **clauses):
    return ("update", table, values, clauses, result_count)


def delete(table, result_count="none", **clauses):
    return ("delete", table, clauses, result_count)


def insert_literals(table, *pairs):
    """`insert into "table" ("field", ...) values (literal, ...)`, the pairs `(field, expr)`."""
    return query_step(insert(table, list(pairs)))


# ---- steps and expectations

OK = ("ok",)
FAIL = ("fail",)
SOME = ("some",)
MIGRATE = ("migrate", {})


def result_is(value, types=None):
    """The result is `value`, its compared outputs of the types `types` (None when none is compared)."""
    return ("eq", value, types)


def rows_length(count):
    return ("len", count)


def unordered(rows, types):
    return ("unordered", rows, types)


def partial(*rows, types):
    return (
        "partial",
        [
            {output: check if isinstance(check, tuple) else ("eq", check) for output, check in row.items()}
            for row in rows
        ],
        types,
    )


STR = ("str",)
STR_OPT = ("str", "opt")
I32 = ("i32",)
I64 = ("i64",)
I64_OPT = ("i64", "opt")


def parameter_types(tree, out):
    """Collects the `("param", name, type)` of the query tree `tree` into `out` (`{name: type}`)."""
    if isinstance(tree, tuple) and len(tree) == 3 and tree[0] == "param" and isinstance(tree[1], str):
        out.setdefault(tree[1], tree[2])
    elif isinstance(tree, (tuple, list)):
        for item in tree:
            parameter_types(item, out)
    elif isinstance(tree, dict):
        for item in tree.values():
            parameter_types(item, out)


def query_step(query, expect=OK, version=None, **parameters):
    """A query step; `parameters` the parameter values in the macro's order (their types from the query), `version` None
    for the latest version."""
    types = {}
    parameter_types(query, types)
    return ("query", version, query, [(name, types[name], value) for name, value in parameters.items()], expect)


def migrate(callbacks):
    return ("migrate", callbacks)


def resolve(step, latest):
    """`step` with the default query version (None) made the latest version `latest`."""
    if step[0] == "query" and step[1] is None:
        return ("query", latest) + step[2:]
    if step[0] == "migrate":
        return (
            "migrate",
            {
                version: [resolve(callback_step, latest) for callback_step in steps]
                for version, steps in step[1].items()
            },
        )
    return step


def case(name, database, steps):
    versions = SCHEMAS[database]
    latest = versions[-1][0]
    return {
        "name": name,
        "database": "pg_gen_" + database,
        "versions": versions,
        "steps": [resolve(step, latest) for step in steps],
    }


# ---- build_pg.rs's databases (the db name without `pg_gen_`)


def table(name, *fields):
    """A table and its fields `(name, type)`."""
    return [("table", name)] + [("field", name, field_name, field_type) for field_name, field_type in fields]


def one(*ops):
    """The single version 1."""
    return [(1, list(ops))]


def bananna(*type_):
    return one(*table("bananna", ("hizat", type_)))


STR_TWO = one(*table("bananna", ("hizat", ("str",)), ("two", ("i32",))))
I32_PAIR = table("bannanana", ("hizat", ("i32",)), ("hizat2", ("i32",)))

SCHEMAS = {
    "base_insert": one(*table("bannanana", ("hizat", ("str",)), ("hizat2", ("i32", "opt")))),
    "param_i32": bananna("i32"),
    "param_utctime_chrono": bananna("utctime_s"),
    "query_like": bananna("str"),
    "query_is_null": bananna("str", "opt"),
    "query_concat": bananna("str"),
    "query_row_number": bananna("str"),
    "param_opt_i32": bananna("i32", "opt"),
    "param_opt_i32_null": bananna("i32", "opt"),
    "param_custom": one(
        *[custom(custom_name) for custom_name, _ in CUSTOMS],
        ("table", "bananna"),
        *[("field", "bananna", "x_" + str(i), ("ct:" + custom_name,)) for i, custom_name in enumerate(CUSTOM_FIELDS)],
    ),
    "param_opt_custom": one(custom("MyString"), *table("bananna", ("hizat", ("ct:MyString", "opt")))),
    "insert_on_conflict_do_nothing": one(
        *table("bannanana", ("hizat", ("str",))), ("index", "bannanana", "all", ["hizat"], True, None)
    ),
    "insert_on_conflict_update": one(
        *table("bannanana", ("hizat", ("str",)), ("two", ("i32",))),
        ("index", "bannanana", "all", ["hizat"], True, None),
    ),
    "update": bananna("str"),
    "update_where": one(*table("ban", ("hizat", ("str",)))),
    "update_returning": one(*table("b", ("hizat", ("str",)))),
    "delete": one(*table("b", ("hizat", ("str",)))),
    "delete_cte": one(*table("b", ("hizat", ("str",)))),
    "query_correlated_subquery": one(*table("b", ("hizat", ("str",))), *table("snap", ("hizat", ("str",)))),
    "delete_where": one(*table("ba", ("hizat", ("str",)))),
    "delete_returning": one(*table("b", ("hizat", ("str",)))),
    "select_join": one(
        *table("b", ("hizat", ("str",)), ("three", ("i32",))),
        *table("select_join_two", ("hizat", ("str",)), ("two", ("str",))),
    ),
    "select_limit": one(*table("bannanana", ("hizat", ("str",)))),
    "select_offset": one(*table("bannanana", ("hizat", ("i32",)))),
    "select_order": one(*table("bannanana", ("hizat", ("i32",)))),
    "select_group_by": one(*I32_PAIR),
    "migrate_add_field": [
        (0, table("bannna", ("hizat", ("str",)))),
        (
            1,
            [
                *table("bannna", ("hizat", ("str",)), ("zomzom", ("bool", ("fill", ("bool", True))))),
                custom("MyI64"),
                ("field", "bannna", "zamzam", ("ct:MyI64", ("fill", ("cast", ("i64", 7), ("ct:MyI64",))))),
                ("field", "bannna", "zemzem", ("ct:MyI64", ("fill", ("i64", 5)))),
            ],
        ),
    ],
    "migrate_rename_field": [
        (0, table("bannna", ("hozot", ("str",)))),
        (1, table("bannna", ("hizat", ("str", ("renamed", "hozot"))))),
    ],
    "migrate_remove_field": [
        (0, table("bnanaa", ("hizat", ("str",)), ("zomzom", ("bool", "opt")))),
        (1, table("bnanaa", ("hizat", ("str",)))),
    ],
    "migrate_constraints": [
        (
            0,
            [
                *table("aapeel", ("bananna_hizat", ("str",))),
                *table("bananna", ("hizat", ("str",)), ("zomzom", ("i32",))),
                ("pk", "bananna", "bananna_pk", ["hizat"], None),
                ("fk", "aapeel", "aapeel_bananna", "bananna", [("bananna_hizat", "hizat")], None),
                *table("peel", ("bananna_hizat", ("str",)), ("bananna_zomzom", ("i32",))),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None),
            ],
        ),
        (
            1,
            [
                ("table", "banana", "bananna"),
                ("field", "banana", "hizat2", ("str", ("renamed", "hizat"))),
                ("field", "banana", "zomzom", ("i32",)),
                ("pk", "banana", "banana_pk", ["hizat2"], "bananna_pk"),
                *table("peel", ("bananna_hizat", ("str",)), ("bananna_zomzom", ("i32",))),
                ("fk", "peel", "peel_bananna", "banana", [("bananna_hizat", "hizat2")], None),
            ],
        ),
        (
            2,
            [
                *table("banana", ("hizat2", ("str",)), ("zomzom", ("i32",))),
                ("pk", "banana", "banana_pk", ["zomzom"], None),
                *table("peel", ("bananna_hizat", ("str",)), ("bananna_zomzom", ("i32",))),
                ("fk", "peel", "peel_bananna", "banana", [("bananna_zomzom", "zomzom")], None),
            ],
        ),
        (3, table("other", ("other", ("i32",)))),
        (
            4,
            [
                *table("banana", ("zomzom", ("i32",))),
                ("pk", "banana", "banana_pk", ["zomzom"], None),
                *table("peel", ("bananna_zomzom", ("i32",))),
                ("fk", "peel", "peel_bananna", "banana", [("bananna_zomzom", "zomzom")], None),
            ],
        ),
    ],
    "migrate_indices": [
        (0, table("bananna", ("hizat", ("str",))) + [("index", "bananna", "bananna_hizat", ["hizat"], False, None)]),
        (
            1,
            [
                ("table", "banana", "bananna"),
                ("field", "banana", "hizat2", ("str", ("renamed", "hizat"))),
                ("index", "banana", "banana_hizat2", ["hizat2"], False, "bananna_hizat"),
            ],
        ),
        (2, table("banana", ("hizat2", ("str",))) + [("index", "banana", "banana_hizat2", ["hizat2"], True, None)]),
    ],
    "migrate_add_table": [
        (0, table("bnanana", ("hizat", ("str",)))),
        (1, table("bnanana", ("hizat", ("str",))) + table("migrate_add_table_two", ("two", ("i32",)))),
    ],
    "migrate_rename_table": [
        (0, table("migrate_rename_table_bnanana", ("hizat", ("str",)))),
        (1, [("table", "bana", "migrate_rename_table_bnanana"), ("field", "bana", "hizat", ("str",))]),
    ],
    "migrate_remove_table": [
        (0, table("bananana", ("hizat", ("str",))) + table("migrate_remove_table_two", ("two", ("i32",)))),
        (1, table("bananana", ("hizat", ("str",)))),
    ],
    "select_cte": one(*table("select_cte_bannanana", ("hizat", ("i32",)), ("hizat2", ("i32",)))),
    "select_window": one(*table("select_window_bannanana", ("hizat", ("i32",)), ("hizat2", ("i32",)))),
    "migrate_pre_migration": [
        (
            0,
            table("migrate_pre_migration_v0_banana", ("hizat", ("str",)))
            + table("migrate_pre_migration_v0_two", ("two", ("i32",))),
        ),
        (1, table("migrate_pre_migration_v0_banana", ("hizat", ("str",)))),
    ],
    "migrate_make_field_optional": [
        (0, table("migrate_make_field_optional_bannna", ("hizat", ("str",)))),
        (1, table("migrate_make_field_optional_bannna", ("hizat", ("str", "opt")))),
    ],
    "query_filter": STR_TWO,
    "query_window_frame": STR_TWO,
    "query_collate": bananna("str"),
    "query_is_distinct_from": bananna("str", "opt"),
    "query_having": STR_TWO,
    "query_cte_subquery": bananna("str"),
    "query_like_escape": bananna("str"),
    "repeated_param": one(
        *table(
            "genrerank",
            ("date", ("i32",)),
            ("genre", ("str",)),
            ("secondary", ("str",)),
            ("sort", ("i32",)),
            ("rank", ("i32",)),
            ("track", ("str",)),
        ),
        ("index", "genrerank", "conflict_idx", ["genre", "secondary", "sort", "track"], True, None),
    ),
    "inline_param_i32": bananna("i32"),
    "inline_param_i32_common": bananna("i32"),
    "set_ops_all": one(*table("b", ("hizat", ("str",)))),
    "nested_paren": one(*table("t", ("val", ("i32",)), ("a", ("bool",)), ("b", ("bool",)))),
    "fixes": one(
        ("table", "t"),
        ("field", "t", "id", ("auto",)),
        ("pk", "t", "t_pk", ["id"], None),
        ("field", "t", "name", ("str",)),
        ("field", "t", "n", ("i32",)),
        ("field", "t", "f", ("f64",)),
        ("field", "t", "x", ("i64", "opt")),
        ("field", "t", "u", ("u32",)),
        ("index", "t", "t_name", ["name"], True, None),
        *table("u", ("uname", ("str",)), ("t_id", ("i64", "opt"))),
    ),
    "default": [
        (0, table("default_table", ("id", ("i32",)))),
        (1, table("default_table", ("id", ("i32",))) + table("default_table_v1", ("id", ("i32",)))),
    ],
}


# ---- the tests


def join_case(name, join_type, result_count, b_rows, two_rows, expect):
    """A select_join test: `b` and `select_join_two` rows inserted by the migrate callback (version 1), then
    `select "b"."three" as "three", "select_join_two"."two" as "two" from "b" <join_type> join "select_join_two" on
    ("b"."hizat"::text) = "select_join_two"."hizat"` (no `on` for a cross join)."""
    on = (
        None
        if join_type == "cross"
        else equals(
            ("paren", ("cast", field_reference("b", "hizat"), ("str",))), field_reference("select_join_two", "hizat")
        )
    )
    callback = [
        insert_literals("b", ("hizat", string(hizat)), ("three", any_int(value))) for hizat, value in b_rows
    ] + [
        insert_literals("select_join_two", ("hizat", string(hizat)), ("two", string(value)))
        for hizat, value in two_rows
    ]
    return case(
        name,
        "select_join",
        [
            migrate({1: callback}),
            query_step(
                select(
                    result_count,
                    table_id("b"),
                    returns=[returned_field("b", "three"), returned_field("select_join_two", "two")],
                    joins=[join(join_type, "select_join_two", on)],
                ),
                expect,
            ),
        ],
    )


def pairs(table_, *rows):
    """Inserts of `($1, $2)` (i32) into `table_`'s `hizat`, `hizat2`."""
    return [
        query_step(
            insert(table_, [("hizat", parameter("p1", "i32")), ("hizat2", parameter("p2", "i32"))]), p1=hizat, p2=hizat2
        )
        for hizat, hizat2 in rows
    ]


def tuples_insert():
    return ("sql", "insert into bannanana (hizat, hizat2) values ('a', 1), ('b', 2), ('c', 3)")


TABLE_T_NAME = expression(field_reference("t", "name"))  # `"t"."name"`
NAME_A = equals(field_reference("t", "name"), string("a"))  # `"t"."name" = 'a'`
BY_NAME = [(field_reference("t", "name"), "asc")]


def table_t_names(**clauses):
    """`select "t"."name" from "t" ...` (many)."""
    return select("many", table_id("t"), returns=[TABLE_T_NAME], **clauses)


def string_agg(*args):
    return ("fn", "fixed", "string_agg", list(args), "str", "always")


def array_to_string(*args):
    return ("fn", "fixed", "array_to_string", list(args), "str", "always")


def is_json(tree, negated, kind, unique_keys):
    return ("is_json", tree, negated, kind, unique_keys)


NULLIF_N = ("fn", "nullif", field_reference("t", "n"), any_int(2))  # `nullif("t"."n", 2)`

FIXES = [
    MIGRATE,
    query_step(
        insert(
            "t",
            [],
            rows=(
                ["name", "n", "f", "u"],
                [
                    [string("a"), any_int(1), any_float(1.5), any_int(4000000000)],
                    [string("b"), any_int(2), any_float(2.5), any_int(1)],
                    [string("c"), any_int(2), any_float(3.5), any_int(2)],
                ],
            ),
        )
    ),
    query_step(
        table_t_names(
            where=and_(
                binary("greater_than_equal_to", field_reference("t", "n"), parameter("p2", "i32")),
                binary("less_than_equal_to", field_reference("t", "n"), parameter("p1", "i32")),
            ),
            order=BY_NAME,
        ),
        result_is(["a"], STR),
        p1=1,
        p2=0,
    ),
    query_step(
        table_t_names(
            where=and_(
                equals(field_reference("t", "n"), parameter("p2", "i32")),
                binary("not_equals", field_reference("t", "name"), parameter("p1", "str")),
            ),
            order=BY_NAME,
        ),
        result_is(["c"], STR),
        p1="b",
        p2=2,
    ),
    query_step(
        insert(
            "t",
            [("name", string("a")), ("n", any_int(9)), ("f", any_float(9.5)), ("u", parameter("p1", "u32"))],
            conflict=("do_nothing_on", ["name"]),
        ),
        p1=7,
    ),
    query_step(
        select("one", table_id("t"), returns=[named("c", ("fn", "count", field_reference("t", "id")))]),
        result_is(3, I64),
    ),
    query_step(
        select("one", table_id("t"), returns=[expression(field_reference("t", "u"))], where=NAME_A),
        result_is(4000000000, ("u32",)),
    ),
    query_step(insert("u", [("uname", parameter("p1", "str")), ("t_id", parameter("p2", "i64", "opt"))]), p1="x", p2=1),
    query_step(
        select("one", table_id("t"), returns=[named("c", ("fn", "count_distinct", field_reference("t", "n")))]),
        result_is(2, I64),
    ),
    query_step(
        select(
            "one",
            ("empty",),
            returns=[
                named(
                    "x",
                    (
                        "subsel",
                        select_tree(
                            table_id("t"), returns=[TABLE_T_NAME], where=equals(field_reference("t", "n"), any_int(99))
                        ),
                    ),
                )
            ],
        ),
        result_is(None, STR_OPT),
    ),
    query_step(
        select(
            "many",
            table_id("t"),
            returns=[named("h", field_reference("t", "name"))],
            junctions=[("union", select_tree(table_id("u"), returns=[named("h", field_reference("u", "uname"))]))],
            order=[(field_reference("", "h"), "desc")],
            limit=any_int(2),
        ),
        result_is(["x", "c"], STR),
    ),
    # `select *`: t's then u's fields, each sorted by id
    query_step(
        select(
            "many",
            table_id("t"),
            returns=[returned_field("t", field_name) for field_name in ["f", "id", "n", "name", "u", "x"]]
            + [returned_field("u", field_name) for field_name in ["t_id", "uname"]],
            joins=[join("inner", "u", equals(field_reference("u", "t_id"), field_reference("t", "id")))],
        ),
        partial({"name": "a", "uname": "x", "t_id": 1}, types={"name": STR, "uname": STR, "t_id": I64_OPT}),
    ),
    query_step(
        table_t_names(
            where=binary("in", field_reference("t", "n"), ("tuple", [parameter("p1", "i32", "arr")])), order=BY_NAME
        ),
        result_is(["b", "c"], STR),
        p1=[2, 3],
    ),
    query_step(
        table_t_names(where=binary("in", field_reference("t", "name"), parameter("p1", "str", "arr")), order=BY_NAME),
        result_is(["a", "c"], STR),
        p1=["a", "c"],
    ),
    query_step(
        select(
            "many",
            table_id("t"),
            alias="a",
            returns=[named("an", field_reference("a", "name"))],
            joins=[
                join(
                    "inner",
                    "t",
                    and_(
                        equals(field_reference("a", "n"), field_reference("b", "n")),
                        binary("not_equals", field_reference("a", "id"), field_reference("b", "id")),
                    ),
                    "b",
                )
            ],
        ),
        rows_length(2),
    ),
    query_step(
        select(
            "many",
            ("subsel", select_tree(table_id("t"), returns=[TABLE_T_NAME])),
            alias="s",
            returns=[named("nm", field_reference("s", "name"))],
            order=[(field_reference("", "nm"), "asc")],
        ),
        rows_length(3),
    ),
    query_step(
        select(
            "many",
            table_id("c"),
            returns=[expression(field_reference("c", "n"))],
            with_=(
                True,
                [
                    (
                        "c",
                        [("n", None)],
                        select_tree(
                            ("empty",),
                            returns=[expression(any_int(1))],
                            junctions=[
                                (
                                    "union_all",
                                    select_tree(
                                        table_id("c"),
                                        returns=[expression(binary("plus", field_reference("c", "n"), any_int(1)))],
                                        where=binary("less_than", field_reference("c", "n"), any_int(3)),
                                    ),
                                )
                            ],
                        ),
                    )
                ],
            ),
        ),
        result_is([1, 2, 3], I32),
    ),
    query_step(
        select(
            "many",
            table_id("c"),
            returns=[expression(field_reference("c", "name"))],
            order=[(field_reference("c", "name"), "asc")],
            with_=(False, [("c", [("name", None)], select_tree(table_id("t"), returns=[TABLE_T_NAME]))]),
        ),
        rows_length(3),
    ),
    query_step(
        select(
            "many",
            table_id("t"),
            returns=[
                named("v", ("fn", "coalesce", [field_reference("t", "x"), any_int(0)])),
                named("s", ("cast", field_reference("t", "n"), ("str",))),
                named("up", ("fn", "str_to_str", "upper", field_reference("t", "name"))),
                named("l", ("fn", "length", field_reference("t", "name"))),
                named("a", ("fn", "abs", binary("multiply", field_reference("t", "f"), any_int(2)))),
            ],
            where=and_(
                binary("greater_than", field_reference("t", "f"), any_float(1.5)),
                binary("less_than", field_reference("t", "f"), any_int(10)),
            ),
            order=BY_NAME,
        ),
        result_is(
            [{"v": 0, "s": "2", "up": "B", "l": 1, "a": 5.0}, {"v": 0, "s": "2", "up": "C", "l": 1, "a": 7.0}],
            {"v": I64, "s": STR, "up": STR, "l": I32, "a": ("f64",)},
        ),
    ),
    query_step(
        insert(
            "t",
            [("name", string("a")), ("n", any_int(5)), ("f", any_float(5.5)), ("u", any_int(5))],
            conflict=("do_update", ["name"], [("n", field_reference("excluded", "n"))]),
        )
    ),
    query_step(
        select("one", table_id("t"), returns=[expression(field_reference("t", "n"))], where=NAME_A), result_is(5, I32)
    ),
    query_step(
        table_t_names(
            distinct_on=[field_reference("t", "n")],
            order=[(field_reference("t", "n"), "asc"), (field_reference("t", "name"), "asc")],
        ),
        result_is(["b", "a"], STR),
    ),
    query_step(
        table_t_names(
            joins=[join("cross", "u", None)], where=equals(field_reference("u", "t_id"), field_reference("t", "id"))
        ),
        rows_length(1),
    ),
    # `join "t" as "b" using ("n")`
    query_step(
        select(
            "many",
            table_id("t"),
            alias="a",
            returns=[named("an", field_reference("a", "name"))],
            joins=[join("inner", "t", equals(field_reference("a", "n"), field_reference("b", "n")), "b")],
            where=binary("not_equals", field_reference("a", "id"), field_reference("b", "id")),
        ),
        rows_length(2),
    ),
    query_step(
        update(
            "t",
            [("n", any_int(7))],
            alias="a",
            where=equals(field_reference("u", "t_id"), field_reference("a", "id")),
            **{"from": [(table_id("u"), "u")]},
        )
    ),
    query_step(
        select("one", table_id("t"), returns=[expression(field_reference("t", "n"))], where=NAME_A), result_is(7, I32)
    ),
    query_step(
        delete(
            "u",
            alias="x",
            using=[(table_id("t"), "t")],
            where=and_(
                equals(field_reference("t", "id"), field_reference("x", "t_id")),
                equals(field_reference("t", "n"), any_int(7)),
            ),
        )
    ),
    query_step(
        select(
            "one",
            table_id("t"),
            returns=[
                named(
                    "s",
                    ("fn", "fixed", "substr", [field_reference("t", "name"), any_int(1), any_int(1)], "str", "any_arg"),
                ),
                named("r", ("fn", "same_as_first", "floor", [field_reference("t", "f")])),
                named("c", ("fn", "fixed", "concat", [field_reference("t", "name"), string("!")], "str", "any_arg")),
                named("t", ("fn", "fixed", "now", [], "any_time", "never")),
            ],
            where=NAME_A,
        ),
        partial(
            {"s": "a", "r": 1.0, "c": "a!", "t": ("after", YEAR_2020)},
            types={"s": STR, "r": ("f64",), "c": STR, "t": ("any_time",)},
        ),
    ),
    query_step(
        select(
            "one",
            table_id("t"),
            returns=[named("g", string_agg(field_reference("t", "name"), string(",")))],
            where=NAME_A,
        ),
        result_is("a", STR_OPT),
    ),
    query_step(
        table_t_names(order=[(NULLIF_N, "asc_nulls_first"), (field_reference("t", "name"), "asc")]),
        result_is(["b", "c", "a"], STR),
    ),
    query_step(
        table_t_names(order=[(NULLIF_N, "desc_nulls_last"), (field_reference("t", "name"), "asc")]),
        result_is(["a", "b", "c"], STR),
    ),
    query_step(
        select(
            "one",
            table_id("t"),
            returns=[
                named(
                    "g",
                    (
                        "agg",
                        string_agg(field_reference("t", "name"), string(",")),
                        None,
                        [(NULLIF_N, "asc_nulls_first"), (field_reference("t", "name"), "desc")],
                    ),
                )
            ],
        ),
        result_is("c,b,a", STR_OPT),
    ),
    query_step(
        select(
            "many",
            table_id("t"),
            alias="x",
            returns=[expression(field_reference("x", "name")), expression(field_reference("l", "c"))],
            joins=[
                (
                    "cross",
                    (
                        "lateral",
                        select_tree(
                            table_id("t"),
                            alias="y",
                            returns=[named("c", COUNT)],
                            where=equals(field_reference("y", "n"), field_reference("x", "n")),
                        ),
                    ),
                    "l",
                    None,
                )
            ],
            order=[(field_reference("x", "name"), "asc")],
        ),
        result_is([{"name": "a", "c": 1}, {"name": "b", "c": 2}, {"name": "c", "c": 2}], {"name": STR, "c": I64}),
    ),
    query_step(
        select(
            "many",
            table_id("t"),
            alias="x",
            returns=[expression(field_reference("x", "name")), expression(field_reference("g", "i"))],
            joins=[
                ("cross", ("func", "generate_series", [any_int(1), field_reference("x", "n")], False, ["i"]), "g", None)
            ],
            where=equals(field_reference("x", "name"), string("b")),
            order=[(field_reference("g", "i"), "asc")],
        ),
        result_is([{"name": "b", "i": 1}, {"name": "b", "i": 2}], {"name": STR, "i": I32}),
    ),
    query_step(
        select(
            "many",
            ("func", "unnest", [("array", [string("x"), string("y")])], True, ["v", "i"]),
            alias="u",
            returns=[expression(field_reference("u", "v")), expression(field_reference("u", "i"))],
            order=[(field_reference("u", "i"), "asc")],
        ),
        result_is([{"v": "x", "i": 1}, {"v": "y", "i": 2}], {"v": STR, "i": I64}),
    ),
    query_step(
        select(
            "many",
            ("func", "generate_series", [any_int(5), any_int(6)], True, []),
            alias="g",
            returns=[expression(field_reference("g", "g")), expression(field_reference("g", "ordinality"))],
            order=[(field_reference("g", "g"), "asc")],
        ),
        result_is([{"g": 5, "ordinality": 1}, {"g": 6, "ordinality": 2}], {"g": I32, "ordinality": I64}),
    ),
    query_step(
        table_t_names(
            where=binary(
                "or",
                binary(
                    "in",
                    field_reference("t", "name"),
                    (
                        "subsel",
                        select_tree(
                            ("empty",),
                            returns=[named("s", array_to_string(("array", [string("a"), string("x")]), string("")))],
                        ),
                    ),
                ),
                equals(field_reference("t", "name"), array_to_string(("array", [string("b")]), string(""))),
            ),
            order=BY_NAME,
        ),
        result_is(["b"], STR),
    ),
    query_step(
        table_t_names(
            where=binary("in", field_reference("t", "n"), ("array", [any_int(2), any_int(9)])), order=BY_NAME
        ),
        result_is(["b", "c"], STR),
    ),
    query_step(
        select(
            "one",
            table_id("t"),
            returns=[
                named("a", is_json(string('{"a": 1}'), False, "object", None)),
                named("b", is_json(string("[1]"), False, "object", None)),
                named("c", is_json(string("x"), True, None, None)),
                named("d", is_json(string('{"a": 1, "a": 2}'), False, None, True)),
                named("e", is_json(field_reference("t", "name"), False, "scalar", None)),
            ],
            where=NAME_A,
        ),
        result_is(
            {"a": True, "b": False, "c": True, "d": False, "e": False}, {output: ("bool",) for output in "abcde"}
        ),
    ),
    query_step(
        select(
            "one",
            table_id("t"),
            returns=[
                named(
                    "g",
                    (
                        "agg",
                        string_agg(field_reference("t", "name"), string(",")),
                        None,
                        [(field_reference("t", "name"), "desc")],
                    ),
                )
            ],
        ),
        result_is("c,b,a", STR_OPT),
    ),
    query_step(table_t_names(order=BY_NAME, offset=any_int(1), fetch=(any_int(1), False)), result_is(["b"], STR)),
    query_step(
        table_t_names(order=[(field_reference("t", "n"), "asc")], fetch=(any_int(1), True)), unordered(["b", "c"], STR)
    ),
    query_step(table_t_names(where=NAME_A, locks=[("update", [], "wait")]), result_is(["a"], STR)),
    query_step(
        select(
            "many",
            table_id("t"),
            alias="x",
            returns=[expression(field_reference("x", "name"))],
            where=equals(field_reference("x", "name"), string("a")),
            locks=[("share", ["x"], "skip_locked")],
        ),
        result_is(["a"], STR),
    ),
    query_step(table_t_names(where=NAME_A, locks=[("update", ["t"], "nowait")]), result_is(["a"], STR)),
    # one with several rows is an error
    query_step(select("one", table_id("t"), returns=[TABLE_T_NAME]), FAIL),
]

HIBBO_WITH = (
    False,
    [("hibbo", [("zathi", None)], select_tree(table_id("b"), returns=[named("zathi", field_reference("b", "hizat"))]))],
)

CASES = [
    case(
        "base_insert",
        "base_insert",
        [
            MIGRATE,
            query_step(insert("bannanana", [("hizat", parameter("p1", "str"))]), p1="soy"),
            query_step(get("one", "bannanana", "hizat"), result_is("soy", STR)),
        ],
    ),
    case(
        "delete",
        "delete",
        [
            MIGRATE,
            insert_literals("b", ("hizat", string("seeon"))),
            query_step(get("maybe_one", "b", "hizat"), result_is("seeon", STR)),
            query_step(delete("b")),
            query_step(get("maybe_one", "b", "hizat"), result_is(None)),
        ],
    ),
    case(
        "delete_cte_macro",
        "delete_cte",
        [
            MIGRATE,
            insert_literals("b", ("hizat", string("seeon"))),
            query_step(
                delete(
                    "b",
                    with_=HIBBO_WITH,
                    where=(
                        "exists",
                        select_tree(
                            table_id("hibbo"),
                            returns=[returned_field("hibbo", "zathi")],
                            where=equals(field_reference("hibbo", "zathi"), field_reference("b", "hizat")),
                        ),
                    ),
                )
            ),
            query_step(get("maybe_one", "b", "hizat"), result_is(None)),
        ],
    ),
    case(
        "delete_returning",
        "delete_returning",
        [
            MIGRATE,
            insert_literals("b", ("hizat", string("seeon"))),
            query_step(get("maybe_one", "b", "hizat"), SOME),
            query_step(delete("b", where=equals(field_reference("b", "hizat"), parameter("p1", "str"))), p1="seeon"),
            query_step(get("maybe_one", "b", "hizat"), result_is(None)),
        ],
    ),
    case(
        "delete_where",
        "delete_where",
        [
            MIGRATE,
            insert_literals("ba", ("hizat", string("seeon"))),
            query_step(delete("ba", where=equals(field_reference("ba", "hizat"), parameter("p1", "str"))), p1="nozo"),
            query_step(get("maybe_one", "ba", "hizat"), result_is("seeon", STR)),
            query_step(delete("ba", where=equals(field_reference("ba", "hizat"), parameter("p1", "str"))), p1="seeon"),
            query_step(get("maybe_one", "ba", "hizat"), result_is(None)),
        ],
    ),
    # good_query_combinations' two databases: steps 1 and 3 (pg_gen_default), 2 and 4 (pg_gen_base_insert)
    case(
        "good_query_combinations",
        "default",
        [
            MIGRATE,
            insert_literals("default_table", ("id", any_int(1))),
            query_step(insert("default_table", [("id", any_int(2))]), version=0),
        ],
    ),
    case(
        "good_query_combinations_custom",
        "base_insert",
        [
            MIGRATE,
            insert_literals("bannanana", ("hizat", string("test"))),
            query_step(insert("bannanana", [("hizat", string("test2"))]), version=1),
        ],
    ),
    *[
        case(
            name,
            database,
            [
                MIGRATE,
                query_step(insert("bananna", [("hizat", parameter("p1", "i32"))]), p1=22),
                query_step(
                    get(
                        "one",
                        "bananna",
                        "hizat",
                        where=equals(field_reference("bananna", "hizat"), parameter("p1", "i32")),
                    ),
                    result_is(22, I32),
                    p1=22,
                ),
            ],
        )
        for name, database in [
            ("inline_param_i32", "inline_param_i32"),
            ("inline_param_i32_common_syntax", "inline_param_i32_common"),
        ]
    ],
    case(
        "insert_on_conflict_do_nothing",
        "insert_on_conflict_do_nothing",
        [MIGRATE]
        + [
            query_step(
                insert(
                    "bannanana",
                    [("hizat", parameter("p1", "str"))],
                    "maybe_one",
                    conflict=("do_nothing",),
                    returns=[named("one", any_int(1))],
                ),
                expect,
                p1="soy",
            )
            for expect in [SOME, result_is(None)]
        ],
    ),
    case(
        "insert_on_conflict_update",
        "insert_on_conflict_update",
        [MIGRATE]
        + [
            query_step(
                insert(
                    "bannanana",
                    [("hizat", parameter("p1", "str")), ("two", parameter("p2", "i32"))],
                    "one",
                    conflict=(
                        "do_update",
                        ["hizat"],
                        [("two", binary("plus", field_reference("bannanana", "two"), any_int(1)))],
                    ),
                    returns=[returned_field("bannanana", "two")],
                ),
                result_is(want, I32),
                p1=hizat,
                p2=two,
            )
            for hizat, two, want in [("soy", 33, 33), ("soy", 7, 34), ("yyyy", 7, 7)]
        ],
    ),
    case(
        "migrate_add_field",
        "migrate_add_field",
        [
            migrate({0: [query_step(insert("bannna", [("hizat", string("nizoot"))]), version=0)]}),
            query_step(
                get("maybe_one", "bannna", "hizat", "zomzom", "zamzam", "zemzem"),
                result_is(
                    {"hizat": "nizoot", "zomzom": True, "zamzam": 7, "zemzem": 5},
                    {"hizat": STR, "zomzom": ("bool",), "zamzam": ("ct:MyI64",), "zemzem": ("ct:MyI64",)},
                ),
            ),
            query_step(update("bannna", [("zamzam", negative(9)), ("zemzem", ("paren", any_int(4)))])),
            insert_literals(
                "bannna",
                ("hizat", string("b")),
                ("zomzom", boolean(False)),
                ("zamzam", negative(1)),
                ("zemzem", any_int(2)),
            ),
            query_step(
                get("many", "bannna", "hizat", "zamzam", "zemzem", order=[(field_reference("bannna", "hizat"), "asc")]),
                result_is(
                    [
                        {"hizat": "b", "zamzam": -1, "zemzem": 2},
                        {"hizat": "nizoot", "zamzam": -9, "zemzem": 4},
                    ],
                    {"hizat": STR, "zamzam": ("ct:MyI64",), "zemzem": ("ct:MyI64",)},
                ),
            ),
        ],
    ),
    case(
        "migrate_constraints",
        "migrate_constraints",
        [
            migrate(
                {
                    0: [
                        query_step(insert("bananna", [("hizat", string("a")), ("zomzom", any_int(1))]), version=0),
                        query_step(
                            insert("peel", [("bananna_hizat", string("a")), ("bananna_zomzom", any_int(1))]), version=0
                        ),
                    ],
                    2: [
                        query_step(
                            insert("peel", [("bananna_hizat", string("a")), ("bananna_zomzom", any_int(1))]), version=2
                        )
                    ],
                }
            ),
            insert_literals("banana", ("zomzom", any_int(2))),
            insert_literals("peel", ("bananna_zomzom", any_int(2))),
            # the foreign key is enforced
            query_step(insert("peel", [("bananna_zomzom", any_int(3))]), FAIL),
        ],
    ),
    case(
        "migrate_indices",
        "migrate_indices",
        [
            MIGRATE,
            insert_literals("banana", ("hizat2", string("a"))),
            # the index is unique
            query_step(insert("banana", [("hizat2", string("a"))]), FAIL),
        ],
    ),
    case(
        "migrate_add_table",
        "migrate_add_table",
        [MIGRATE, query_step(insert("migrate_add_table_two", [("two", parameter("p1", "i32"))]), p1=23)],
    ),
    case("migrate_make_field_optional", "migrate_make_field_optional", [MIGRATE]),
    case(
        "migrate_pre_migration",
        "migrate_pre_migration",
        [migrate({0: [query_step(insert("migrate_pre_migration_v0_two", [("two", any_int(7))]), version=0)]})],
    ),
    case(
        "migrate_remove_field",
        "migrate_remove_field",
        [MIGRATE, query_step(insert("bnanaa", [("hizat", parameter("p1", "str"))]), p1="yordol")],
    ),
    case("migrate_remove_table", "migrate_remove_table", [MIGRATE]),
    case(
        "migrate_rename_field",
        "migrate_rename_field",
        [MIGRATE, insert_literals("bannna", ("hizat", string("nizoot")))],
    ),
    case(
        "migrate_rename_table",
        "migrate_rename_table",
        [
            migrate(
                {0: [query_step(insert("migrate_rename_table_bnanana", [("hizat", string("survives"))]), version=0)]}
            ),
            query_step(get("maybe_one", "bana", "hizat"), result_is("survives", STR)),
        ],
    ),
    case(
        "nested_paren",
        "nested_paren",
        [MIGRATE]
        + [
            query_step(
                insert(
                    "t",
                    [("val", parameter("p1", "i32")), ("a", parameter("p2", "bool")), ("b", parameter("p3", "bool"))],
                ),
                p1=value,
                p2=a_value,
                p3=b_value,
            )
            for value, a_value, b_value in [(1, False, True), (2, True, False), (3, False, False)]
        ]
        + [
            query_step(
                get(
                    "many",
                    "t",
                    "val",
                    where=and_(
                        binary("greater_than", field_reference("t", "val"), parameter("p1", "i32")),
                        ("paren", binary("or", field_reference("t", "a"), field_reference("t", "b"))),
                    ),
                ),
                result_is([2], I32),
                p1=1,
            )
        ],
    ),
    case(
        "param_custom",
        "param_custom",
        [
            MIGRATE,
            query_step(
                insert(
                    "bananna",
                    [
                        ("x_" + str(i), parameter("p" + str(i + 1), "ct:" + custom_name))
                        for i, custom_name in enumerate(CUSTOM_FIELDS)
                    ],
                ),
                **{"p" + str(i + 1): value for i, value in enumerate(CUSTOM_VALUES)},
            ),
            query_step(
                get("one", "bananna", *["x_" + str(i) for i in range(len(CUSTOM_FIELDS))]),
                result_is(
                    {"x_" + str(i): value for i, value in enumerate(CUSTOM_VALUES)},
                    {"x_" + str(i): ("ct:" + custom_name,) for i, custom_name in enumerate(CUSTOM_FIELDS)},
                ),
            ),
        ],
    ),
    case(
        "param_i32",
        "param_i32",
        [
            MIGRATE,
            query_step(insert("bananna", [("hizat", parameter("p1", "i32"))]), p1=22),
            query_step(get("one", "bananna", "hizat"), result_is(22, I32)),
        ],
    ),
    case(
        "param_opt_custom",
        "param_opt_custom",
        [
            MIGRATE,
            query_step(insert("bananna", [("hizat", parameter("p1", "ct:MyString", "opt"))]), p1="higgins"),
            query_step(get("one", "bananna", "hizat"), result_is("higgins", ("ct:MyString", "opt"))),
        ],
    ),
    case(
        "param_opt_i32",
        "param_opt_i32",
        [
            MIGRATE,
            query_step(insert("bananna", [("hizat", parameter("p1", "i32", "opt"))]), p1=47),
            query_step(get("one", "bananna", "hizat"), result_is(47, ("i32", "opt"))),
        ],
    ),
    case(
        "param_opt_i32_null",
        "param_opt_i32_null",
        [
            MIGRATE,
            insert_literals("bananna", ("hizat", NULL)),
            query_step(get("one", "bananna", "hizat"), result_is(None, ("i32", "opt"))),
        ],
    ),
    case(
        "param_utctime_chrono",
        "param_utctime_chrono",
        [
            MIGRATE,
            query_step(insert("bananna", [("hizat", parameter("p1", "utctime_s"))]), p1=DATE_MILLISECONDS),
            query_step(get("one", "bananna", "hizat"), result_is(DATE_MILLISECONDS, ("utctime_s",))),
        ],
    ),
    case(
        "query_between",
        "base_insert",
        [
            MIGRATE,
            insert_literals("bannanana", ("hizat", string("a")), ("hizat2", any_int(5))),
            query_step(
                count("bannanana", ("between", field_reference("", "hizat2"), False, any_int(1), any_int(10))),
                result_is(1, I64),
            ),
        ],
    ),
    case(
        "query_case",
        "base_insert",
        [
            MIGRATE,
            insert_literals("bannanana", ("hizat", string("a")), ("hizat2", any_int(5))),
            query_step(
                select(
                    "one",
                    table_id("bannanana"),
                    returns=[
                        named(
                            "res",
                            (
                                "case",
                                None,
                                [
                                    (
                                        binary("greater_than", field_reference("", "hizat2"), any_int(0)),
                                        string("positive"),
                                    )
                                ],
                                string("non-positive"),
                            ),
                        )
                    ],
                ),
                result_is("positive", STR),
            ),
        ],
    ),
    case(
        "query_collate",
        "query_collate",
        [
            MIGRATE,
            insert_literals("bananna", ("hizat", string("abc"))),
            query_step(
                select(
                    "one",
                    table_id("bananna"),
                    returns=[named("x", field_reference("", "hizat"))],
                    where=equals(("collate", field_reference("", "hizat"), "C"), string("abc")),
                ),
                result_is("abc", STR),
            ),
        ],
    ),
    case(
        "query_concat",
        "query_concat",
        [
            MIGRATE,
            query_step(insert("bananna", [("hizat", parameter("p1", "str"))]), p1="hello"),
            query_step(
                select(
                    "one",
                    table_id("bananna"),
                    returns=[
                        named("out", binary("string_concat", field_reference("bananna", "hizat"), string(" world")))
                    ],
                ),
                result_is("hello world", STR),
            ),
        ],
    ),
    case(
        "query_correlated_subquery",
        "query_correlated_subquery",
        [
            MIGRATE,
            insert_literals("b", ("hizat", string("seeon"))),
            insert_literals("snap", ("hizat", string("seeon"))),
            query_step(
                delete(
                    "b",
                    where=(
                        "exists",
                        select_tree(
                            table_id("snap"),
                            returns=[expression(any_int(1))],
                            where=equals(field_reference("b", "hizat"), field_reference("snap", "hizat")),
                        ),
                    ),
                )
            ),
            query_step(get("maybe_one", "b", "hizat"), result_is(None)),
        ],
    ),
    case(
        "query_cte_subquery",
        "query_cte_subquery",
        [
            MIGRATE,
            insert_literals("bananna", ("hizat", string("a"))),
            query_step(
                select(
                    "one",
                    ("empty",),
                    returns=[
                        named(
                            "x",
                            (
                                "subsel",
                                select_tree(
                                    table_id("t"),
                                    returns=[expression(field_reference("", "v"))],
                                    with_=(
                                        False,
                                        [
                                            (
                                                "t",
                                                [("v", None)],
                                                select_tree(("empty",), returns=[named("v", any_int(1))]),
                                            )
                                        ],
                                    ),
                                ),
                            ),
                        )
                    ],
                ),
                result_is(1, ("i32", "opt")),
            ),
        ],
    ),
    case(
        "query_filter",
        "query_filter",
        [MIGRATE]
        + [
            query_step(
                insert("bananna", [("hizat", parameter("p1", "str")), ("two", parameter("p2", "i32"))]),
                p1=hizat,
                p2=two,
            )
            for hizat, two in [("a", 10), ("b", 20)]
        ]
        + [
            query_step(
                select(
                    "one",
                    table_id("bananna"),
                    returns=[
                        named(
                            "x",
                            (
                                "agg",
                                ("fn", "sum", field_reference("", "two")),
                                equals(field_reference("", "hizat"), string("a")),
                                [],
                            ),
                        )
                    ],
                ),
                result_is(10, I64_OPT),
            )
        ],
    ),
    case(
        "query_having",
        "query_having",
        [
            MIGRATE,
            insert_literals("bananna", ("hizat", string("a")), ("two", any_int(10))),
            insert_literals("bananna", ("hizat", string("b")), ("two", any_int(20))),
            query_step(
                select(
                    "many",
                    table_id("bananna"),
                    returns=[named("x", field_reference("", "hizat"))],
                    group=[field_reference("", "hizat")],
                    having=binary("greater_than", ("fn", "sum", field_reference("", "two")), any_int(15)),
                ),
                result_is(["b"], STR),
            ),
        ],
    ),
    case(
        "query_is_distinct_from",
        "query_is_distinct_from",
        [
            MIGRATE,
            insert_literals("bananna", ("hizat", NULL)),
            query_step(
                count("bananna", binary("is_distinct_from", field_reference("", "hizat"), string("abc"))),
                result_is(1, I64),
            ),
            query_step(
                count("bananna", binary("is_not_distinct_from", field_reference("", "hizat"), NULL)), result_is(1, I64)
            ),
        ],
    ),
    case(
        "query_is_null",
        "query_is_null",
        [
            MIGRATE,
            query_step(insert("bananna", [("hizat", parameter("p1", "str"))]), p1="not null"),
            query_step(
                select(
                    "one",
                    table_id("bananna"),
                    returns=[named("count", COUNT)],
                    where=binary("is_not", field_reference("bananna", "hizat"), NULL),
                ),
                result_is(1, I64),
            ),
        ],
    ),
    case(
        "query_like",
        "query_like",
        [
            MIGRATE,
            query_step(insert("bananna", [("hizat", parameter("p1", "str"))]), p1="apple pie"),
            query_step(
                get(
                    "one",
                    "bananna",
                    "hizat",
                    where=("like", field_reference("bananna", "hizat"), parameter("p1", "str"), None, False),
                ),
                result_is("apple pie", STR),
                p1="apple%",
            ),
        ],
    ),
    case(
        "query_like_escape",
        "query_like_escape",
        [
            MIGRATE,
            insert_literals("bananna", ("hizat", string("a%b"))),
            query_step(
                count("bananna", ("like", field_reference("", "hizat"), string("a!%b"), string("!"), False)),
                result_is(1, I64),
            ),
        ],
    ),
    case(
        "query_row_number",
        "query_row_number",
        [MIGRATE]
        + [query_step(insert("bananna", [("hizat", parameter("p1", "str"))]), p1=value) for value in ["a", "b"]]
        + [
            query_step(
                select(
                    "many",
                    table_id("bananna"),
                    returns=[
                        returned_field("bananna", "hizat"),
                        named(
                            "row_num",
                            ("window", ("fn", "row_number"), [], [(field_reference("bananna", "hizat"), "asc")], None),
                        ),
                    ],
                ),
                result_is([{"hizat": "a", "row_num": 1}, {"hizat": "b", "row_num": 2}], {"hizat": STR, "row_num": I64}),
            )
        ],
    ),
    case(
        "query_tuple_cmp",
        "base_insert",
        [
            MIGRATE,
            tuples_insert(),
            query_step(
                select(
                    "many",
                    table_id("bannanana"),
                    returns=[expression(field_reference("", "hizat"))],
                    where=binary(
                        "less_than",
                        ("tuple", [field_reference("", "hizat"), field_reference("", "hizat2")]),
                        ("tuple", [string("b"), any_int(3)]),
                    ),
                    order=[(field_reference("", "hizat"), "asc")],
                ),
                result_is(["a", "b"], STR),
            ),
            query_step(
                select(
                    "many",
                    table_id("bannanana"),
                    returns=[expression(field_reference("", "hizat"))],
                    where=equals(
                        ("tuple", [field_reference("", "hizat"), field_reference("", "hizat2")]),
                        ("tuple", [string("b"), any_int(2)]),
                    ),
                ),
                result_is(["b"], STR),
            ),
        ],
    ),
    case(
        "query_tuple_in",
        "base_insert",
        [
            MIGRATE,
            tuples_insert(),
            query_step(
                select(
                    "many",
                    table_id("bannanana"),
                    returns=[expression(field_reference("", "hizat"))],
                    where=binary(
                        "in",
                        ("tuple", [field_reference("", "hizat"), field_reference("", "hizat2")]),
                        ("tuple", [("tuple", [string("a"), any_int(1)]), ("tuple", [string("c"), any_int(3)])]),
                    ),
                    order=[(field_reference("", "hizat"), "asc")],
                ),
                result_is(["a", "c"], STR),
            ),
        ],
    ),
    case(
        "query_union",
        "base_insert",
        [
            MIGRATE,
            query_step(
                select(
                    "many",
                    table_id("bannanana"),
                    returns=[named("hizat", field_reference("", "hizat"))],
                    junctions=[
                        (
                            "union",
                            select_tree(table_id("bannanana"), returns=[named("hizat", field_reference("", "hizat"))]),
                        )
                    ],
                )
            ),
        ],
    ),
    case(
        "query_window_frame",
        "query_window_frame",
        [MIGRATE]
        + [
            query_step(insert("bananna", [("hizat", string("key")), ("two", parameter("p1", "i32"))]), p1=i)
            for i in [1, 2, 3]
        ]
        + [
            query_step(
                select(
                    "many",
                    table_id("bananna"),
                    returns=[
                        named(
                            "x",
                            (
                                "window",
                                ("fn", "sum", field_reference("", "two")),
                                [],
                                [(field_reference("", "two"), "asc")],
                                ("rows", ("unbounded_preceding",), ("current_row",), None),
                            ),
                        )
                    ],
                ),
                result_is([1, 3, 6], I64_OPT),
            )
        ],
    ),
    case(
        "repeated_param",
        "repeated_param",
        [MIGRATE]
        + [
            query_step(
                insert(
                    "genrerank",
                    [
                        ("date", parameter("p1", "i32")),
                        ("genre", parameter("p2", "str")),
                        ("secondary", parameter("p3", "str")),
                        ("sort", parameter("p4", "i32")),
                        ("rank", parameter("p5", "i32")),
                        ("track", parameter("p6", "str")),
                    ],
                    conflict=(
                        "do_update",
                        ["genre", "secondary", "sort", "track"],
                        [("date", parameter("p1", "i32")), ("rank", parameter("p5", "i32"))],
                    ),
                ),
                p1=date,
                p2="rock",
                p3="classic",
                p4=1,
                p5=rank,
                p6="song1",
            )
            for date, rank in [(20260501, 10), (20260502, 5)]
        ]
        + [
            query_step(get("one", "genrerank", "date"), result_is(20260502, I32)),
            query_step(get("one", "genrerank", "rank"), result_is(5, I32)),
        ],
    ),
    case(
        "returning_wildcard",
        "base_insert",
        [
            MIGRATE,
            query_step(
                insert(
                    "bannanana",
                    [("hizat", string("hi"))],
                    "one",
                    returns=[returned_field("bannanana", "hizat"), returned_field("bannanana", "hizat2")],
                ),
                partial({"hizat": "hi"}, types={"hizat": STR}),
            ),
        ],
    ),
    case(
        "select_cte",
        "select_cte",
        [MIGRATE]
        + pairs("select_cte_bannanana", (1, 7), (1, 99))
        + [
            query_step(
                select(
                    "many",
                    table_id("hibbo"),
                    returns=[returned_field("hibbo", "zathi")],
                    with_=(
                        False,
                        [
                            (
                                "hibbo",
                                [("zathi", None)],
                                select_tree(
                                    table_id("select_cte_bannanana"),
                                    returns=[returned_field("select_cte_bannanana", "hizat2")],
                                ),
                            )
                        ],
                    ),
                ),
                unordered([7, 99], I32),
            )
        ],
    ),
    case(
        "select_group_by",
        "select_group_by",
        [MIGRATE]
        + pairs("bannanana", (1, 7), (1, 99), (2, 3), (2, 10))
        + [
            query_step(
                select(
                    "many",
                    table_id("bannanana"),
                    returns=[named("hizat2", ("fn", "sum", field_reference("bannanana", "hizat2")))],
                    group=[field_reference("bannanana", "hizat")],
                ),
                unordered([13, 106], I64_OPT),
            )
        ],
    ),
    join_case(
        "select_join",
        "left",
        "one",
        [("key", 33)],
        [("key", "no")],
        result_is({"three": 33, "two": "no"}, {"three": I32, "two": STR_OPT}),
    ),
    join_case("select_join_cross", "cross", "many", [("a", 1), ("b", 2)], [("x", "y"), ("z", "w")], rows_length(4)),
    join_case(
        "select_join_full",
        "full",
        "many",
        [("key", 33), ("lonely", 44)],
        [("key", "yes"), ("orphan", "no")],
        rows_length(3),
    ),
    join_case(
        "select_join_inner",
        "inner",
        "many",
        [("key", 33), ("nomatch", 44)],
        [("key", "yes")],
        result_is([{"three": 33, "two": "yes"}], {"three": I32, "two": STR}),
    ),
    join_case(
        "select_join_right", "right", "many", [("key", 33)], [("key", "yes"), ("nomatch", "orphan")], rows_length(2)
    ),
    case(
        "select_limit",
        "select_limit",
        [MIGRATE]
        + [query_step(insert("bannanana", [("hizat", parameter("p1", "str"))]), p1="soy")] * 3
        + [query_step(get("many", "bannanana", "hizat", limit=any_int(2)), rows_length(2))],
    ),
    case(
        "select_offset",
        "select_offset",
        [MIGRATE]
        + [query_step(insert("bannanana", [("hizat", parameter("p1", "i32"))]), p1=value) for value in range(5)]
        + [
            query_step(
                get(
                    "many",
                    "bannanana",
                    "hizat",
                    order=[(field_reference("bannanana", "hizat"), "asc")],
                    limit=any_int(2),
                    offset=parameter("p1", "i64"),
                ),
                result_is(want, I32),
                p1=offset,
            )
            for offset, want in [(2, [2, 3]), (4, [4])]
        ],
    ),
    case(
        "select_order",
        "select_order",
        [MIGRATE]
        + [query_step(insert("bannanana", [("hizat", parameter("p1", "i32"))]), p1=value) for value in [0, 12, 9]]
        + [
            query_step(
                get("many", "bannanana", "hizat", order=[(field_reference("bannanana", "hizat"), "asc")]),
                result_is([0, 9, 12], I32),
            )
        ],
    ),
    case(
        "select_window",
        "select_window",
        [MIGRATE]
        + pairs("select_window_bannanana", (1, 7), (1, 99), (2, 3), (2, 10))
        + [
            query_step(
                select(
                    "many",
                    table_id("select_window_bannanana"),
                    returns=[
                        named(
                            "hizat2",
                            (
                                "window",
                                ("fn", "sum", field_reference("select_window_bannanana", "hizat2")),
                                [field_reference("select_window_bannanana", "hizat")],
                                [],
                                None,
                            ),
                        )
                    ],
                ),
                unordered([13, 13, 106, 106], I64_OPT),
            )
        ],
    ),
    case(
        "set_ops_all",
        "set_ops_all",
        [MIGRATE]
        + [insert_literals("b", ("hizat", string(value))) for value in ["a", "a", "b"]]
        + [
            query_step(
                select(
                    "many",
                    ("empty",),
                    returns=[named("h", string("a"))],
                    junctions=[
                        (
                            "intersect_all",
                            select_tree(table_id("b"), returns=[named("h", field_reference("b", "hizat"))]),
                        )
                    ],
                ),
                rows_length(1),
            ),
            query_step(
                select(
                    "many",
                    table_id("b"),
                    returns=[named("h", field_reference("b", "hizat"))],
                    junctions=[("except_all", select_tree(("empty",), returns=[named("h", string("a"))]))],
                ),
                rows_length(2),
            ),
        ],
    ),
    case(
        "update",
        "update",
        [
            MIGRATE,
            insert_literals("bananna", ("hizat", string("yog"))),
            query_step(get("one", "bananna", "hizat"), result_is("yog", STR)),
            query_step(update("bananna", [("hizat", string("tep"))])),
            query_step(get("one", "bananna", "hizat"), result_is("tep", STR)),
        ],
    ),
    case(
        "update_returning",
        "update_returning",
        [
            MIGRATE,
            insert_literals("b", ("hizat", string("yog"))),
            query_step(
                update("b", [("hizat", string("tep"))], "maybe_one", returns=[returned_field("b", "hizat")]),
                result_is("tep", STR),
            ),
        ],
    ),
    case(
        "update_where",
        "update_where",
        [
            MIGRATE,
            insert_literals("ban", ("hizat", string("yog"))),
            query_step(get("one", "ban", "hizat"), result_is("yog", STR)),
        ]
        + [
            step
            for where, want in [("yog2", "yog"), ("yog", "tep")]
            for step in [
                query_step(
                    update(
                        "ban",
                        [("hizat", parameter("p1", "str"))],
                        where=equals(field_reference("ban", "hizat"), parameter("p2", "str")),
                    ),
                    p1="tep",
                    p2=where,
                ),
                query_step(get("one", "ban", "hizat"), result_is(want, STR)),
            ]
        ],
    ),
    case("fixes_pg", "fixes", FIXES),
]


def file_of(name):
    """The module file of the case `name`."""
    return "good_ormning_pg_db_" + name + ".atz"


def registry_entries():
    """The registry entries of the cases' modules (registry.py)."""
    return [(file_of(case_entry["name"]), "pg_db_test", (case_entry["name"],)) for case_entry in CASES]
