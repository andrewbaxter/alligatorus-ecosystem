"""The crate's postgres integration tests (good-ormning `source/integration_tests`: `build_pg.rs` and `tests/pg.rs`),
ported as data for good-ormning-pg-db-<case>.atz (pg_db_test.py), which runs each case on a real database through the
async postgres client and good-ormning-pg-uv.atz's typed query functions.

A case is `{name, db, versions, steps}`:
- `name`: the test's name without `test_`.
- `db`: the crate's database name (`db_name` of build_pg.rs, the `good_module!` name).
- `versions`: `[(number, ops), ...]`, consecutive numbers in migration order, `ops` a version as in pg_spec.py (the
  version builder ops: `custom`, `table`, `field`, `index`, `pk`, `fk`), in build_pg.rs's builder call order.
- `steps`, run in order on a fresh database:
  - `("migrate", callbacks)`: the crate's `migrate(db, callback)` (always to the latest version): `callbacks` is
    `{version: [query step, ...]}`, the callback's arm for that version (`dbm::Db<Name>Versions::V<n>`): its query steps
    run on the migration's transaction right after that version's statements and version number (`{}` is `None`).
  - `("query", version, query, params, expect)`: `query` built against version `version` (the macro's version argument,
    else the latest), then run with `params`, its result checked by `expect`.
    `query` is a pg_spec.py query (`("select", source, clauses, res_count)`, `("insert", table, values, clauses,
    res_count)`, `("update", table, values, clauses, res_count)`, `("delete", table, clauses, res_count)`) whose
    res_count is the macro's: `good_query!` none, `good_query_opt!` maybe_one, `good_query_one!` one,
    `good_query_many!` many.
    `params` is `[(name, type, value), ...]` in the macro's parameter order (the order of the generated function's
    arguments): every `("param", name, type)` of the query once, `type` its pg_spec.py type (`(prim or "ct:<custom
    id>", mods...)`, mods `"opt"`, `"arr"`; the macro's `string` is `str`, `utctime_s_chrono` `utctime_s`, a custom
    type name `ct:<name>`), `value` the value the test passes.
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
      `i`'s outputs named in `checks[i]` (`{output: check}`) pass their check: `("eq", value)` or `("after", ms)` (a
      time later than `ms`); the other outputs are unchecked.
    A row is its value when the query has one output (the crate's generated function returns the value itself), else
    `{output name: value}`.
    `types`, the last element of an expectation reading outputs, is the expected type of every compared output (the
    driver asserts the built query's output types): a bare type when the query has one output, else `{output name:
    type}` naming exactly the compared outputs (`eq`: all of them; `partial`: the checked ones; an output the test
    never compares has no entry), None when no output is compared (`("eq", None, None)`, a maybe_one without row). A
    type is written like a parameter's: `(prim or "ct:<custom id>", mods...)` (`("i64",)`, `("i32", "opt")`,
    `("str", "opt")`, `("ct:MyI64",)`), the prim one of PRIMS. The types are the Rust test's assertions: the literal's
    suffix (`1i64`, `4000000000u32`, `5.0f64`), `Some(..)` against a plain value (an optional output; a maybe_one's
    `Some(row)` is the row's presence, not an option output), `String`/`&str` str, `true` bool, a float literal f64,
    a compared variable's or struct field's declared type (`ref_date`, `MyI64(7)`, `x_0`), an unsuffixed int literal
    the i32 of the compared field (the queries' fields are declared i32 in build_pg.rs) except where postgres fixes
    the result type and the test's tokio-postgres decoding is strict about it (`count(..)` i64 like the `1i64`
    assertions on `count(*)`, `with ordinality` i64, `generate_series(int, int)` and a `1` literal i32), an
    `is_none()`/`None` on a one query the field's declared optional type.
  - `("sql", text)`: the statement `text` run as is on the connection (the test's raw `db.0.execute(text, &[])`).
Values (parameters and results), by the type of the parameter or output: integers (i16, i32, i64, u32, auto) int,
f32/f64 float, bool bool, str str, bytes bytes, None NULL (an opt value, a maybe_one without row), a list an arr value,
a utctime (utctime_s, utctime_ms, any_time) int milliseconds since the epoch (UTC), a fixed offset time `(ms, offset
minutes)`, a custom type its base type's value (the test's Rust newtype unwrapped).

Queries are what the crate's query macro (macros/src/convert/pg.rs) makes of each test's SQL:
- a column reference is `("fref", table, field)` (`Expr::Field`; table "" for a bare `"field"`);
- a number literal is `("anyint", n)` if it parses as an i64 else `("anyfloat", x)`, a string `("str", text)`, `true`/
  `false` `("bool", b)`, `null` (also of `is [not] null`) `("null", "any_null")` (type AnyNull, which pg_spec.py's
  `("null", prim)` can't name: the driver renders it); `-1` is `("prefix", "minus", ("anyint", 1))`, `(x)` `("paren",
  x)`, `(a, b)` and `in (a, b)`'s list `("tuple", [...])`, `array[..]` `("array", [...])`, `x = any(y)` `("bin", "in",
  x, y)`, `x in (select ..)` `("bin", "in", x, ("subsel", select))`;
- `count(*)` is `("fn", "count", ("i32", 1))`, `count(distinct x)` `("fn", "count_distinct", x)`, the macro's known
  functions their helpers.rs helper (`("fn", ...)` of pg_spec.py: `fn_fixed` with its return prim and opt, ...);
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

# the prims of parameter and output types (the docstring's value kinds)
PRIMS = [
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
CUSTOM_FIELDS = [c for c, _ in CUSTOMS[:8]] + ["MyUtctimeChrono", "MyUtctimeChrono", "MyUtctimeJiff", "MyUtctimeJiff"]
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
DATE = -1012521600000
# 2020-01-01 00:00:00 UTC (fixes_pg's `now()` lower bound), ms
Y2020 = 1577836800000


def custom(cid):
    """The custom type `cid` of build_pg.rs (`rust_type("integration_tests::<cid>")`)."""
    return ("custom", cid, "integration_tests::" + cid, dict(CUSTOMS)[cid])


# ---- query trees


def p(name, prim, *mods):
    return ("param", name, (prim,) + mods)


def f(table, field):
    """`"table"."field"` (table "" for a bare `"field"`)."""
    return ("fref", table, field)


def ai(n):
    return ("anyint", n)


def af(x):
    return ("anyfloat", x)


def s(text):
    return ("str", text)


def bl(b):
    return ("bool", b)


NULL = ("null", "any_null")


def nm(name, x):
    return ("named", name, x)


def ex(x):
    return ("expr", x)


def rf(table, field):
    """`"table"."field" as "field"`."""
    return nm(field, f(table, field))


def bn(op, a, b):
    return ("bin", op, a, b)


def eq(a, b):
    return bn("equals", a, b)


def and_(a, b):
    return bn("and", a, b)


def neg(n):
    return ("prefix", "minus", ai(n))


def tid(table):
    return ("table_id", table)


COUNT = ("fn", "count", ("i32", 1))  # `count(*)`


def sel(source, **clauses):
    """A select (pg_spec.py's 3-tuple, for subselects, CTEs, junctions, insert sources): a table source is aliased by
    its table name unless `alias` is given, as the macro names every table source."""
    if source[0] == "table_id" and "alias" not in clauses:
        clauses["alias"] = source[1]
    return ("select", source, clauses)


def select(rc, source, **clauses):
    return sel(source, **clauses) + (rc,)


def get(rc, table, *fields, **clauses):
    """`select "table"."field" as "field", ... from "table" ...`."""
    return select(rc, tid(table), returns=[rf(table, x) for x in fields], **clauses)


def count(table, where):
    """`select count(*) as "x" from "table" where ...` (one)."""
    return select("one", tid(table), returns=[nm("x", COUNT)], where=where)


def join(type_, table, on, alias=None):
    """A join of the table `table` (aliased by its name unless `alias`)."""
    return (type_, tid(table), table if alias is None else alias, on)


def insert(table, values, rc="none", **clauses):
    return ("insert", table, values, clauses, rc)


def update(table, values, rc="none", **clauses):
    return ("update", table, values, clauses, rc)


def delete(table, rc="none", **clauses):
    return ("delete", table, clauses, rc)


def insert_lits(table, *pairs):
    """`insert into "table" ("field", ...) values (literal, ...)`, the pairs `(field, expr)`."""
    return q(insert(table, list(pairs)))


# ---- steps and expectations

OK = ("ok",)
FAIL = ("fail",)
SOME = ("some",)
MIGRATE = ("migrate", {})


def res(value, types=None):
    """The result is `value`, its compared outputs of the types `types` (None when none is compared)."""
    return ("eq", value, types)


def rows_len(n):
    return ("len", n)


def unordered(rows, types):
    return ("unordered", rows, types)


def partial(*rows, types):
    return (
        "partial",
        [{k: v if isinstance(v, tuple) else ("eq", v) for k, v in r.items()} for r in rows],
        types,
    )


STR = ("str",)
STR_OPT = ("str", "opt")
I32 = ("i32",)
I64 = ("i64",)
I64_OPT = ("i64", "opt")


def param_types(x, out):
    """Collects the `("param", name, type)` of the query tree `x` into `out` (`{name: type}`)."""
    if isinstance(x, tuple) and len(x) == 3 and x[0] == "param" and isinstance(x[1], str):
        out.setdefault(x[1], x[2])
    elif isinstance(x, (tuple, list)):
        for y in x:
            param_types(y, out)
    elif isinstance(x, dict):
        for y in x.values():
            param_types(y, out)


def q(query, expect=OK, version=None, **params):
    """A query step; `params` the parameter values in the macro's order (their types from the query), `version` None
    for the latest version."""
    types = {}
    param_types(query, types)
    return ("query", version, query, [(n, types[n], v) for n, v in params.items()], expect)


def migrate(callbacks):
    return ("migrate", callbacks)


def resolve(step, latest):
    """`step` with the default query version (None) made the latest version `latest`."""
    if step[0] == "query" and step[1] is None:
        return ("query", latest) + step[2:]
    if step[0] == "migrate":
        return ("migrate", {v: [resolve(x, latest) for x in xs] for v, xs in step[1].items()})
    return step


def case(name, db, steps):
    versions = SCHEMAS[db]
    latest = versions[-1][0]
    return {"name": name, "db": "pg_gen_" + db, "versions": versions, "steps": [resolve(x, latest) for x in steps]}


# ---- build_pg.rs's databases (the db name without `pg_gen_`)


def table(name, *fields):
    """A table and its fields `(name, type)`."""
    return [("table", name)] + [("field", name, fn, ft) for fn, ft in fields]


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
        *[custom(c) for c, _ in CUSTOMS],
        ("table", "bananna"),
        *[("field", "bananna", "x_" + str(i), ("ct:" + c,)) for i, c in enumerate(CUSTOM_FIELDS)],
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


def join_case(name, join_type, rc, b_rows, two_rows, expect):
    """A select_join test: `b` and `select_join_two` rows inserted by the migrate callback (version 1), then
    `select "b"."three" as "three", "select_join_two"."two" as "two" from "b" <join_type> join "select_join_two" on
    ("b"."hizat"::text) = "select_join_two"."hizat"` (no `on` for a cross join)."""
    on = (
        None
        if join_type == "cross"
        else eq(("paren", ("cast", f("b", "hizat"), ("str",))), f("select_join_two", "hizat"))
    )
    callback = [insert_lits("b", ("hizat", s(h)), ("three", ai(t))) for h, t in b_rows] + [
        insert_lits("select_join_two", ("hizat", s(h)), ("two", s(t))) for h, t in two_rows
    ]
    return case(
        name,
        "select_join",
        [
            migrate({1: callback}),
            q(
                select(
                    rc,
                    tid("b"),
                    returns=[rf("b", "three"), rf("select_join_two", "two")],
                    joins=[join(join_type, "select_join_two", on)],
                ),
                expect,
            ),
        ],
    )


def pairs(table_, *rows):
    """Inserts of `($1, $2)` (i32) into `table_`'s `hizat`, `hizat2`."""
    return [q(insert(table_, [("hizat", p("p1", "i32")), ("hizat2", p("p2", "i32"))]), p1=a, p2=b_) for a, b_ in rows]


def tuples_insert():
    return ("sql", "insert into bannanana (hizat, hizat2) values ('a', 1), ('b', 2), ('c', 3)")


T_NAME = ex(f("t", "name"))  # `"t"."name"`
NAME_A = eq(f("t", "name"), s("a"))  # `"t"."name" = 'a'`
BY_NAME = [(f("t", "name"), "asc")]


def t_names(**clauses):
    """`select "t"."name" from "t" ...` (many)."""
    return select("many", tid("t"), returns=[T_NAME], **clauses)


def string_agg(*args):
    return ("fn", "fixed", "string_agg", list(args), "str", "always")


def array_to_string(*args):
    return ("fn", "fixed", "array_to_string", list(args), "str", "always")


def is_json(x, negated, kind, unique_keys):
    return ("is_json", x, negated, kind, unique_keys)


NULLIF_N = ("fn", "nullif", f("t", "n"), ai(2))  # `nullif("t"."n", 2)`

FIXES = [
    MIGRATE,
    q(
        insert(
            "t",
            [],
            rows=(
                ["name", "n", "f", "u"],
                [
                    [s("a"), ai(1), af(1.5), ai(4000000000)],
                    [s("b"), ai(2), af(2.5), ai(1)],
                    [s("c"), ai(2), af(3.5), ai(2)],
                ],
            ),
        )
    ),
    q(
        t_names(
            where=and_(
                bn("greater_than_equal_to", f("t", "n"), p("p2", "i32")),
                bn("less_than_equal_to", f("t", "n"), p("p1", "i32")),
            ),
            order=BY_NAME,
        ),
        res(["a"], STR),
        p1=1,
        p2=0,
    ),
    q(
        t_names(
            where=and_(eq(f("t", "n"), p("p2", "i32")), bn("not_equals", f("t", "name"), p("p1", "str"))), order=BY_NAME
        ),
        res(["c"], STR),
        p1="b",
        p2=2,
    ),
    q(
        insert(
            "t",
            [("name", s("a")), ("n", ai(9)), ("f", af(9.5)), ("u", p("p1", "u32"))],
            conflict=("do_nothing_on", ["name"]),
        ),
        p1=7,
    ),
    q(select("one", tid("t"), returns=[nm("c", ("fn", "count", f("t", "id")))]), res(3, I64)),
    q(select("one", tid("t"), returns=[ex(f("t", "u"))], where=NAME_A), res(4000000000, ("u32",))),
    q(insert("u", [("uname", p("p1", "str")), ("t_id", p("p2", "i64", "opt"))]), p1="x", p2=1),
    q(select("one", tid("t"), returns=[nm("c", ("fn", "count_distinct", f("t", "n")))]), res(2, I64)),
    q(
        select(
            "one",
            ("empty",),
            returns=[nm("x", ("subsel", sel(tid("t"), returns=[T_NAME], where=eq(f("t", "n"), ai(99)))))],
        ),
        res(None, STR_OPT),
    ),
    q(
        select(
            "many",
            tid("t"),
            returns=[nm("h", f("t", "name"))],
            junctions=[("union", sel(tid("u"), returns=[nm("h", f("u", "uname"))]))],
            order=[(f("", "h"), "desc")],
            limit=ai(2),
        ),
        res(["x", "c"], STR),
    ),
    # `select *`: t's then u's fields, each sorted by id
    q(
        select(
            "many",
            tid("t"),
            returns=[rf("t", c) for c in ["f", "id", "n", "name", "u", "x"]] + [rf("u", c) for c in ["t_id", "uname"]],
            joins=[join("inner", "u", eq(f("u", "t_id"), f("t", "id")))],
        ),
        partial({"name": "a", "uname": "x", "t_id": 1}, types={"name": STR, "uname": STR, "t_id": I64_OPT}),
    ),
    q(
        t_names(where=bn("in", f("t", "n"), ("tuple", [p("p1", "i32", "arr")])), order=BY_NAME),
        res(["b", "c"], STR),
        p1=[2, 3],
    ),
    q(
        t_names(where=bn("in", f("t", "name"), p("p1", "str", "arr")), order=BY_NAME),
        res(["a", "c"], STR),
        p1=["a", "c"],
    ),
    q(
        select(
            "many",
            tid("t"),
            alias="a",
            returns=[nm("an", f("a", "name"))],
            joins=[
                join(
                    "inner", "t", and_(eq(f("a", "n"), f("b", "n")), bn("not_equals", f("a", "id"), f("b", "id"))), "b"
                )
            ],
        ),
        rows_len(2),
    ),
    q(
        select(
            "many",
            ("subsel", sel(tid("t"), returns=[T_NAME])),
            alias="s",
            returns=[nm("nm", f("s", "name"))],
            order=[(f("", "nm"), "asc")],
        ),
        rows_len(3),
    ),
    q(
        select(
            "many",
            tid("c"),
            returns=[ex(f("c", "n"))],
            with_=(
                True,
                [
                    (
                        "c",
                        [("n", None)],
                        sel(
                            ("empty",),
                            returns=[ex(ai(1))],
                            junctions=[
                                (
                                    "union_all",
                                    sel(
                                        tid("c"),
                                        returns=[ex(bn("plus", f("c", "n"), ai(1)))],
                                        where=bn("less_than", f("c", "n"), ai(3)),
                                    ),
                                )
                            ],
                        ),
                    )
                ],
            ),
        ),
        res([1, 2, 3], I32),
    ),
    q(
        select(
            "many",
            tid("c"),
            returns=[ex(f("c", "name"))],
            order=[(f("c", "name"), "asc")],
            with_=(False, [("c", [("name", None)], sel(tid("t"), returns=[T_NAME]))]),
        ),
        rows_len(3),
    ),
    q(
        select(
            "many",
            tid("t"),
            returns=[
                nm("v", ("fn", "coalesce", [f("t", "x"), ai(0)])),
                nm("s", ("cast", f("t", "n"), ("str",))),
                nm("up", ("fn", "str_to_str", "upper", f("t", "name"))),
                nm("l", ("fn", "length", f("t", "name"))),
                nm("a", ("fn", "abs", bn("multiply", f("t", "f"), ai(2)))),
            ],
            where=and_(bn("greater_than", f("t", "f"), af(1.5)), bn("less_than", f("t", "f"), ai(10))),
            order=BY_NAME,
        ),
        res(
            [{"v": 0, "s": "2", "up": "B", "l": 1, "a": 5.0}, {"v": 0, "s": "2", "up": "C", "l": 1, "a": 7.0}],
            {"v": I64, "s": STR, "up": STR, "l": I32, "a": ("f64",)},
        ),
    ),
    q(
        insert(
            "t",
            [("name", s("a")), ("n", ai(5)), ("f", af(5.5)), ("u", ai(5))],
            conflict=("do_update", ["name"], [("n", f("excluded", "n"))]),
        )
    ),
    q(select("one", tid("t"), returns=[ex(f("t", "n"))], where=NAME_A), res(5, I32)),
    q(t_names(distinct_on=[f("t", "n")], order=[(f("t", "n"), "asc"), (f("t", "name"), "asc")]), res(["b", "a"], STR)),
    q(t_names(joins=[join("cross", "u", None)], where=eq(f("u", "t_id"), f("t", "id"))), rows_len(1)),
    # `join "t" as "b" using ("n")`
    q(
        select(
            "many",
            tid("t"),
            alias="a",
            returns=[nm("an", f("a", "name"))],
            joins=[join("inner", "t", eq(f("a", "n"), f("b", "n")), "b")],
            where=bn("not_equals", f("a", "id"), f("b", "id")),
        ),
        rows_len(2),
    ),
    q(update("t", [("n", ai(7))], alias="a", where=eq(f("u", "t_id"), f("a", "id")), **{"from": [(tid("u"), "u")]})),
    q(select("one", tid("t"), returns=[ex(f("t", "n"))], where=NAME_A), res(7, I32)),
    q(
        delete(
            "u",
            alias="x",
            using=[(tid("t"), "t")],
            where=and_(eq(f("t", "id"), f("x", "t_id")), eq(f("t", "n"), ai(7))),
        )
    ),
    q(
        select(
            "one",
            tid("t"),
            returns=[
                nm("s", ("fn", "fixed", "substr", [f("t", "name"), ai(1), ai(1)], "str", "any_arg")),
                nm("r", ("fn", "same_as_first", "floor", [f("t", "f")])),
                nm("c", ("fn", "fixed", "concat", [f("t", "name"), s("!")], "str", "any_arg")),
                nm("t", ("fn", "fixed", "now", [], "any_time", "never")),
            ],
            where=NAME_A,
        ),
        partial(
            {"s": "a", "r": 1.0, "c": "a!", "t": ("after", Y2020)},
            types={"s": STR, "r": ("f64",), "c": STR, "t": ("any_time",)},
        ),
    ),
    q(select("one", tid("t"), returns=[nm("g", string_agg(f("t", "name"), s(",")))], where=NAME_A), res("a", STR_OPT)),
    q(t_names(order=[(NULLIF_N, "asc_nulls_first"), (f("t", "name"), "asc")]), res(["b", "c", "a"], STR)),
    q(t_names(order=[(NULLIF_N, "desc_nulls_last"), (f("t", "name"), "asc")]), res(["a", "b", "c"], STR)),
    q(
        select(
            "one",
            tid("t"),
            returns=[
                nm(
                    "g",
                    (
                        "agg",
                        string_agg(f("t", "name"), s(",")),
                        None,
                        [(NULLIF_N, "asc_nulls_first"), (f("t", "name"), "desc")],
                    ),
                )
            ],
        ),
        res("c,b,a", STR_OPT),
    ),
    q(
        select(
            "many",
            tid("t"),
            alias="x",
            returns=[ex(f("x", "name")), ex(f("l", "c"))],
            joins=[
                (
                    "cross",
                    ("lateral", sel(tid("t"), alias="y", returns=[nm("c", COUNT)], where=eq(f("y", "n"), f("x", "n")))),
                    "l",
                    None,
                )
            ],
            order=[(f("x", "name"), "asc")],
        ),
        res([{"name": "a", "c": 1}, {"name": "b", "c": 2}, {"name": "c", "c": 2}], {"name": STR, "c": I64}),
    ),
    q(
        select(
            "many",
            tid("t"),
            alias="x",
            returns=[ex(f("x", "name")), ex(f("g", "i"))],
            joins=[("cross", ("func", "generate_series", [ai(1), f("x", "n")], False, ["i"]), "g", None)],
            where=eq(f("x", "name"), s("b")),
            order=[(f("g", "i"), "asc")],
        ),
        res([{"name": "b", "i": 1}, {"name": "b", "i": 2}], {"name": STR, "i": I32}),
    ),
    q(
        select(
            "many",
            ("func", "unnest", [("array", [s("x"), s("y")])], True, ["v", "i"]),
            alias="u",
            returns=[ex(f("u", "v")), ex(f("u", "i"))],
            order=[(f("u", "i"), "asc")],
        ),
        res([{"v": "x", "i": 1}, {"v": "y", "i": 2}], {"v": STR, "i": I64}),
    ),
    q(
        select(
            "many",
            ("func", "generate_series", [ai(5), ai(6)], True, []),
            alias="g",
            returns=[ex(f("g", "g")), ex(f("g", "ordinality"))],
            order=[(f("g", "g"), "asc")],
        ),
        res([{"g": 5, "ordinality": 1}, {"g": 6, "ordinality": 2}], {"g": I32, "ordinality": I64}),
    ),
    q(
        t_names(
            where=bn(
                "or",
                bn(
                    "in",
                    f("t", "name"),
                    ("subsel", sel(("empty",), returns=[nm("s", array_to_string(("array", [s("a"), s("x")]), s("")))])),
                ),
                eq(f("t", "name"), array_to_string(("array", [s("b")]), s(""))),
            ),
            order=BY_NAME,
        ),
        res(["b"], STR),
    ),
    q(t_names(where=bn("in", f("t", "n"), ("array", [ai(2), ai(9)])), order=BY_NAME), res(["b", "c"], STR)),
    q(
        select(
            "one",
            tid("t"),
            returns=[
                nm("a", is_json(s('{"a": 1}'), False, "object", None)),
                nm("b", is_json(s("[1]"), False, "object", None)),
                nm("c", is_json(s("x"), True, None, None)),
                nm("d", is_json(s('{"a": 1, "a": 2}'), False, None, True)),
                nm("e", is_json(f("t", "name"), False, "scalar", None)),
            ],
            where=NAME_A,
        ),
        res({"a": True, "b": False, "c": True, "d": False, "e": False}, {k: ("bool",) for k in "abcde"}),
    ),
    q(
        select(
            "one",
            tid("t"),
            returns=[nm("g", ("agg", string_agg(f("t", "name"), s(",")), None, [(f("t", "name"), "desc")]))],
        ),
        res("c,b,a", STR_OPT),
    ),
    q(t_names(order=BY_NAME, offset=ai(1), fetch=(ai(1), False)), res(["b"], STR)),
    q(t_names(order=[(f("t", "n"), "asc")], fetch=(ai(1), True)), unordered(["b", "c"], STR)),
    q(t_names(where=NAME_A, locks=[("update", [], "wait")]), res(["a"], STR)),
    q(
        select(
            "many",
            tid("t"),
            alias="x",
            returns=[ex(f("x", "name"))],
            where=eq(f("x", "name"), s("a")),
            locks=[("share", ["x"], "skip_locked")],
        ),
        res(["a"], STR),
    ),
    q(t_names(where=NAME_A, locks=[("update", ["t"], "nowait")]), res(["a"], STR)),
    # one with several rows is an error
    q(select("one", tid("t"), returns=[T_NAME]), FAIL),
]

HIBBO_WITH = (False, [("hibbo", [("zathi", None)], sel(tid("b"), returns=[nm("zathi", f("b", "hizat"))]))])

CASES = [
    case(
        "base_insert",
        "base_insert",
        [
            MIGRATE,
            q(insert("bannanana", [("hizat", p("p1", "str"))]), p1="soy"),
            q(get("one", "bannanana", "hizat"), res("soy", STR)),
        ],
    ),
    case(
        "delete",
        "delete",
        [
            MIGRATE,
            insert_lits("b", ("hizat", s("seeon"))),
            q(get("maybe_one", "b", "hizat"), res("seeon", STR)),
            q(delete("b")),
            q(get("maybe_one", "b", "hizat"), res(None)),
        ],
    ),
    case(
        "delete_cte_macro",
        "delete_cte",
        [
            MIGRATE,
            insert_lits("b", ("hizat", s("seeon"))),
            q(
                delete(
                    "b",
                    with_=HIBBO_WITH,
                    where=(
                        "exists",
                        sel(
                            tid("hibbo"),
                            returns=[rf("hibbo", "zathi")],
                            where=eq(f("hibbo", "zathi"), f("b", "hizat")),
                        ),
                    ),
                )
            ),
            q(get("maybe_one", "b", "hizat"), res(None)),
        ],
    ),
    case(
        "delete_returning",
        "delete_returning",
        [
            MIGRATE,
            insert_lits("b", ("hizat", s("seeon"))),
            q(get("maybe_one", "b", "hizat"), SOME),
            q(delete("b", where=eq(f("b", "hizat"), p("p1", "str"))), p1="seeon"),
            q(get("maybe_one", "b", "hizat"), res(None)),
        ],
    ),
    case(
        "delete_where",
        "delete_where",
        [
            MIGRATE,
            insert_lits("ba", ("hizat", s("seeon"))),
            q(delete("ba", where=eq(f("ba", "hizat"), p("p1", "str"))), p1="nozo"),
            q(get("maybe_one", "ba", "hizat"), res("seeon", STR)),
            q(delete("ba", where=eq(f("ba", "hizat"), p("p1", "str"))), p1="seeon"),
            q(get("maybe_one", "ba", "hizat"), res(None)),
        ],
    ),
    # good_query_combinations' two databases: steps 1 and 3 (pg_gen_default), 2 and 4 (pg_gen_base_insert)
    case(
        "good_query_combinations",
        "default",
        [MIGRATE, insert_lits("default_table", ("id", ai(1))), q(insert("default_table", [("id", ai(2))]), version=0)],
    ),
    case(
        "good_query_combinations_custom",
        "base_insert",
        [
            MIGRATE,
            insert_lits("bannanana", ("hizat", s("test"))),
            q(insert("bannanana", [("hizat", s("test2"))]), version=1),
        ],
    ),
    *[
        case(
            name,
            db,
            [
                MIGRATE,
                q(insert("bananna", [("hizat", p("p1", "i32"))]), p1=22),
                q(get("one", "bananna", "hizat", where=eq(f("bananna", "hizat"), p("p1", "i32"))), res(22, I32), p1=22),
            ],
        )
        for name, db in [
            ("inline_param_i32", "inline_param_i32"),
            ("inline_param_i32_common_syntax", "inline_param_i32_common"),
        ]
    ],
    case(
        "insert_on_conflict_do_nothing",
        "insert_on_conflict_do_nothing",
        [MIGRATE]
        + [
            q(
                insert(
                    "bannanana",
                    [("hizat", p("p1", "str"))],
                    "maybe_one",
                    conflict=("do_nothing",),
                    returns=[nm("one", ai(1))],
                ),
                expect,
                p1="soy",
            )
            for expect in [SOME, res(None)]
        ],
    ),
    case(
        "insert_on_conflict_update",
        "insert_on_conflict_update",
        [MIGRATE]
        + [
            q(
                insert(
                    "bannanana",
                    [("hizat", p("p1", "str")), ("two", p("p2", "i32"))],
                    "one",
                    conflict=("do_update", ["hizat"], [("two", bn("plus", f("bannanana", "two"), ai(1)))]),
                    returns=[rf("bannanana", "two")],
                ),
                res(want, I32),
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
            migrate({0: [q(insert("bannna", [("hizat", s("nizoot"))]), version=0)]}),
            q(
                get("maybe_one", "bannna", "hizat", "zomzom", "zamzam", "zemzem"),
                res(
                    {"hizat": "nizoot", "zomzom": True, "zamzam": 7, "zemzem": 5},
                    {"hizat": STR, "zomzom": ("bool",), "zamzam": ("ct:MyI64",), "zemzem": ("ct:MyI64",)},
                ),
            ),
            q(update("bannna", [("zamzam", neg(9)), ("zemzem", ("paren", ai(4)))])),
            insert_lits("bannna", ("hizat", s("b")), ("zomzom", bl(False)), ("zamzam", neg(1)), ("zemzem", ai(2))),
            q(
                get("many", "bannna", "hizat", "zamzam", "zemzem", order=[(f("bannna", "hizat"), "asc")]),
                res(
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
                        q(insert("bananna", [("hizat", s("a")), ("zomzom", ai(1))]), version=0),
                        q(insert("peel", [("bananna_hizat", s("a")), ("bananna_zomzom", ai(1))]), version=0),
                    ],
                    2: [q(insert("peel", [("bananna_hizat", s("a")), ("bananna_zomzom", ai(1))]), version=2)],
                }
            ),
            insert_lits("banana", ("zomzom", ai(2))),
            insert_lits("peel", ("bananna_zomzom", ai(2))),
            # the foreign key is enforced
            q(insert("peel", [("bananna_zomzom", ai(3))]), FAIL),
        ],
    ),
    case(
        "migrate_indices",
        "migrate_indices",
        [
            MIGRATE,
            insert_lits("banana", ("hizat2", s("a"))),
            # the index is unique
            q(insert("banana", [("hizat2", s("a"))]), FAIL),
        ],
    ),
    case(
        "migrate_add_table",
        "migrate_add_table",
        [MIGRATE, q(insert("migrate_add_table_two", [("two", p("p1", "i32"))]), p1=23)],
    ),
    case("migrate_make_field_optional", "migrate_make_field_optional", [MIGRATE]),
    case(
        "migrate_pre_migration",
        "migrate_pre_migration",
        [migrate({0: [q(insert("migrate_pre_migration_v0_two", [("two", ai(7))]), version=0)]})],
    ),
    case(
        "migrate_remove_field",
        "migrate_remove_field",
        [MIGRATE, q(insert("bnanaa", [("hizat", p("p1", "str"))]), p1="yordol")],
    ),
    case("migrate_remove_table", "migrate_remove_table", [MIGRATE]),
    case("migrate_rename_field", "migrate_rename_field", [MIGRATE, insert_lits("bannna", ("hizat", s("nizoot")))]),
    case(
        "migrate_rename_table",
        "migrate_rename_table",
        [
            migrate({0: [q(insert("migrate_rename_table_bnanana", [("hizat", s("survives"))]), version=0)]}),
            q(get("maybe_one", "bana", "hizat"), res("survives", STR)),
        ],
    ),
    case(
        "nested_paren",
        "nested_paren",
        [MIGRATE]
        + [
            q(
                insert("t", [("val", p("p1", "i32")), ("a", p("p2", "bool")), ("b", p("p3", "bool"))]),
                p1=val,
                p2=a,
                p3=b_,
            )
            for val, a, b_ in [(1, False, True), (2, True, False), (3, False, False)]
        ]
        + [
            q(
                get(
                    "many",
                    "t",
                    "val",
                    where=and_(
                        bn("greater_than", f("t", "val"), p("p1", "i32")),
                        ("paren", bn("or", f("t", "a"), f("t", "b"))),
                    ),
                ),
                res([2], I32),
                p1=1,
            )
        ],
    ),
    case(
        "param_custom",
        "param_custom",
        [
            MIGRATE,
            q(
                insert(
                    "bananna", [("x_" + str(i), p("p" + str(i + 1), "ct:" + c)) for i, c in enumerate(CUSTOM_FIELDS)]
                ),
                **{"p" + str(i + 1): v for i, v in enumerate(CUSTOM_VALUES)},
            ),
            q(
                get("one", "bananna", *["x_" + str(i) for i in range(len(CUSTOM_FIELDS))]),
                res(
                    {"x_" + str(i): v for i, v in enumerate(CUSTOM_VALUES)},
                    {"x_" + str(i): ("ct:" + c,) for i, c in enumerate(CUSTOM_FIELDS)},
                ),
            ),
        ],
    ),
    case(
        "param_i32",
        "param_i32",
        [
            MIGRATE,
            q(insert("bananna", [("hizat", p("p1", "i32"))]), p1=22),
            q(get("one", "bananna", "hizat"), res(22, I32)),
        ],
    ),
    case(
        "param_opt_custom",
        "param_opt_custom",
        [
            MIGRATE,
            q(insert("bananna", [("hizat", p("p1", "ct:MyString", "opt"))]), p1="higgins"),
            q(get("one", "bananna", "hizat"), res("higgins", ("ct:MyString", "opt"))),
        ],
    ),
    case(
        "param_opt_i32",
        "param_opt_i32",
        [
            MIGRATE,
            q(insert("bananna", [("hizat", p("p1", "i32", "opt"))]), p1=47),
            q(get("one", "bananna", "hizat"), res(47, ("i32", "opt"))),
        ],
    ),
    case(
        "param_opt_i32_null",
        "param_opt_i32_null",
        [
            MIGRATE,
            insert_lits("bananna", ("hizat", NULL)),
            q(get("one", "bananna", "hizat"), res(None, ("i32", "opt"))),
        ],
    ),
    case(
        "param_utctime_chrono",
        "param_utctime_chrono",
        [
            MIGRATE,
            q(insert("bananna", [("hizat", p("p1", "utctime_s"))]), p1=DATE),
            q(get("one", "bananna", "hizat"), res(DATE, ("utctime_s",))),
        ],
    ),
    case(
        "query_between",
        "base_insert",
        [
            MIGRATE,
            insert_lits("bannanana", ("hizat", s("a")), ("hizat2", ai(5))),
            q(count("bannanana", ("between", f("", "hizat2"), False, ai(1), ai(10))), res(1, I64)),
        ],
    ),
    case(
        "query_case",
        "base_insert",
        [
            MIGRATE,
            insert_lits("bannanana", ("hizat", s("a")), ("hizat2", ai(5))),
            q(
                select(
                    "one",
                    tid("bannanana"),
                    returns=[
                        nm(
                            "res",
                            (
                                "case",
                                None,
                                [(bn("greater_than", f("", "hizat2"), ai(0)), s("positive"))],
                                s("non-positive"),
                            ),
                        )
                    ],
                ),
                res("positive", STR),
            ),
        ],
    ),
    case(
        "query_collate",
        "query_collate",
        [
            MIGRATE,
            insert_lits("bananna", ("hizat", s("abc"))),
            q(
                select(
                    "one",
                    tid("bananna"),
                    returns=[nm("x", f("", "hizat"))],
                    where=eq(("collate", f("", "hizat"), "C"), s("abc")),
                ),
                res("abc", STR),
            ),
        ],
    ),
    case(
        "query_concat",
        "query_concat",
        [
            MIGRATE,
            q(insert("bananna", [("hizat", p("p1", "str"))]), p1="hello"),
            q(
                select(
                    "one", tid("bananna"), returns=[nm("out", bn("string_concat", f("bananna", "hizat"), s(" world")))]
                ),
                res("hello world", STR),
            ),
        ],
    ),
    case(
        "query_correlated_subquery",
        "query_correlated_subquery",
        [
            MIGRATE,
            insert_lits("b", ("hizat", s("seeon"))),
            insert_lits("snap", ("hizat", s("seeon"))),
            q(
                delete(
                    "b",
                    where=(
                        "exists",
                        sel(tid("snap"), returns=[ex(ai(1))], where=eq(f("b", "hizat"), f("snap", "hizat"))),
                    ),
                )
            ),
            q(get("maybe_one", "b", "hizat"), res(None)),
        ],
    ),
    case(
        "query_cte_subquery",
        "query_cte_subquery",
        [
            MIGRATE,
            insert_lits("bananna", ("hizat", s("a"))),
            q(
                select(
                    "one",
                    ("empty",),
                    returns=[
                        nm(
                            "x",
                            (
                                "subsel",
                                sel(
                                    tid("t"),
                                    returns=[ex(f("", "v"))],
                                    with_=(False, [("t", [("v", None)], sel(("empty",), returns=[nm("v", ai(1))]))]),
                                ),
                            ),
                        )
                    ],
                ),
                res(1, ("i32", "opt")),
            ),
        ],
    ),
    case(
        "query_filter",
        "query_filter",
        [MIGRATE]
        + [
            q(insert("bananna", [("hizat", p("p1", "str")), ("two", p("p2", "i32"))]), p1=hizat, p2=two)
            for hizat, two in [("a", 10), ("b", 20)]
        ]
        + [
            q(
                select(
                    "one",
                    tid("bananna"),
                    returns=[nm("x", ("agg", ("fn", "sum", f("", "two")), eq(f("", "hizat"), s("a")), []))],
                ),
                res(10, I64_OPT),
            )
        ],
    ),
    case(
        "query_having",
        "query_having",
        [
            MIGRATE,
            insert_lits("bananna", ("hizat", s("a")), ("two", ai(10))),
            insert_lits("bananna", ("hizat", s("b")), ("two", ai(20))),
            q(
                select(
                    "many",
                    tid("bananna"),
                    returns=[nm("x", f("", "hizat"))],
                    group=[f("", "hizat")],
                    having=bn("greater_than", ("fn", "sum", f("", "two")), ai(15)),
                ),
                res(["b"], STR),
            ),
        ],
    ),
    case(
        "query_is_distinct_from",
        "query_is_distinct_from",
        [
            MIGRATE,
            insert_lits("bananna", ("hizat", NULL)),
            q(count("bananna", bn("is_distinct_from", f("", "hizat"), s("abc"))), res(1, I64)),
            q(count("bananna", bn("is_not_distinct_from", f("", "hizat"), NULL)), res(1, I64)),
        ],
    ),
    case(
        "query_is_null",
        "query_is_null",
        [
            MIGRATE,
            q(insert("bananna", [("hizat", p("p1", "str"))]), p1="not null"),
            q(
                select(
                    "one",
                    tid("bananna"),
                    returns=[nm("count", COUNT)],
                    where=bn("is_not", f("bananna", "hizat"), NULL),
                ),
                res(1, I64),
            ),
        ],
    ),
    case(
        "query_like",
        "query_like",
        [
            MIGRATE,
            q(insert("bananna", [("hizat", p("p1", "str"))]), p1="apple pie"),
            q(
                get("one", "bananna", "hizat", where=("like", f("bananna", "hizat"), p("p1", "str"), None, False)),
                res("apple pie", STR),
                p1="apple%",
            ),
        ],
    ),
    case(
        "query_like_escape",
        "query_like_escape",
        [
            MIGRATE,
            insert_lits("bananna", ("hizat", s("a%b"))),
            q(count("bananna", ("like", f("", "hizat"), s("a!%b"), s("!"), False)), res(1, I64)),
        ],
    ),
    case(
        "query_row_number",
        "query_row_number",
        [MIGRATE]
        + [q(insert("bananna", [("hizat", p("p1", "str"))]), p1=v) for v in ["a", "b"]]
        + [
            q(
                select(
                    "many",
                    tid("bananna"),
                    returns=[
                        rf("bananna", "hizat"),
                        nm("row_num", ("window", ("fn", "row_number"), [], [(f("bananna", "hizat"), "asc")], None)),
                    ],
                ),
                res([{"hizat": "a", "row_num": 1}, {"hizat": "b", "row_num": 2}], {"hizat": STR, "row_num": I64}),
            )
        ],
    ),
    case(
        "query_tuple_cmp",
        "base_insert",
        [
            MIGRATE,
            tuples_insert(),
            q(
                select(
                    "many",
                    tid("bannanana"),
                    returns=[ex(f("", "hizat"))],
                    where=bn("less_than", ("tuple", [f("", "hizat"), f("", "hizat2")]), ("tuple", [s("b"), ai(3)])),
                    order=[(f("", "hizat"), "asc")],
                ),
                res(["a", "b"], STR),
            ),
            q(
                select(
                    "many",
                    tid("bannanana"),
                    returns=[ex(f("", "hizat"))],
                    where=eq(("tuple", [f("", "hizat"), f("", "hizat2")]), ("tuple", [s("b"), ai(2)])),
                ),
                res(["b"], STR),
            ),
        ],
    ),
    case(
        "query_tuple_in",
        "base_insert",
        [
            MIGRATE,
            tuples_insert(),
            q(
                select(
                    "many",
                    tid("bannanana"),
                    returns=[ex(f("", "hizat"))],
                    where=bn(
                        "in",
                        ("tuple", [f("", "hizat"), f("", "hizat2")]),
                        ("tuple", [("tuple", [s("a"), ai(1)]), ("tuple", [s("c"), ai(3)])]),
                    ),
                    order=[(f("", "hizat"), "asc")],
                ),
                res(["a", "c"], STR),
            ),
        ],
    ),
    case(
        "query_union",
        "base_insert",
        [
            MIGRATE,
            q(
                select(
                    "many",
                    tid("bannanana"),
                    returns=[nm("hizat", f("", "hizat"))],
                    junctions=[("union", sel(tid("bannanana"), returns=[nm("hizat", f("", "hizat"))]))],
                )
            ),
        ],
    ),
    case(
        "query_window_frame",
        "query_window_frame",
        [MIGRATE]
        + [q(insert("bananna", [("hizat", s("key")), ("two", p("p1", "i32"))]), p1=i) for i in [1, 2, 3]]
        + [
            q(
                select(
                    "many",
                    tid("bananna"),
                    returns=[
                        nm(
                            "x",
                            (
                                "window",
                                ("fn", "sum", f("", "two")),
                                [],
                                [(f("", "two"), "asc")],
                                ("rows", ("unbounded_preceding",), ("current_row",), None),
                            ),
                        )
                    ],
                ),
                res([1, 3, 6], I64_OPT),
            )
        ],
    ),
    case(
        "repeated_param",
        "repeated_param",
        [MIGRATE]
        + [
            q(
                insert(
                    "genrerank",
                    [
                        ("date", p("p1", "i32")),
                        ("genre", p("p2", "str")),
                        ("secondary", p("p3", "str")),
                        ("sort", p("p4", "i32")),
                        ("rank", p("p5", "i32")),
                        ("track", p("p6", "str")),
                    ],
                    conflict=(
                        "do_update",
                        ["genre", "secondary", "sort", "track"],
                        [("date", p("p1", "i32")), ("rank", p("p5", "i32"))],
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
        + [q(get("one", "genrerank", "date"), res(20260502, I32)), q(get("one", "genrerank", "rank"), res(5, I32))],
    ),
    case(
        "returning_wildcard",
        "base_insert",
        [
            MIGRATE,
            q(
                insert(
                    "bannanana",
                    [("hizat", s("hi"))],
                    "one",
                    returns=[rf("bannanana", "hizat"), rf("bannanana", "hizat2")],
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
            q(
                select(
                    "many",
                    tid("hibbo"),
                    returns=[rf("hibbo", "zathi")],
                    with_=(
                        False,
                        [
                            (
                                "hibbo",
                                [("zathi", None)],
                                sel(tid("select_cte_bannanana"), returns=[rf("select_cte_bannanana", "hizat2")]),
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
            q(
                select(
                    "many",
                    tid("bannanana"),
                    returns=[nm("hizat2", ("fn", "sum", f("bannanana", "hizat2")))],
                    group=[f("bannanana", "hizat")],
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
        res({"three": 33, "two": "no"}, {"three": I32, "two": STR_OPT}),
    ),
    join_case("select_join_cross", "cross", "many", [("a", 1), ("b", 2)], [("x", "y"), ("z", "w")], rows_len(4)),
    join_case(
        "select_join_full",
        "full",
        "many",
        [("key", 33), ("lonely", 44)],
        [("key", "yes"), ("orphan", "no")],
        rows_len(3),
    ),
    join_case(
        "select_join_inner",
        "inner",
        "many",
        [("key", 33), ("nomatch", 44)],
        [("key", "yes")],
        res([{"three": 33, "two": "yes"}], {"three": I32, "two": STR}),
    ),
    join_case(
        "select_join_right", "right", "many", [("key", 33)], [("key", "yes"), ("nomatch", "orphan")], rows_len(2)
    ),
    case(
        "select_limit",
        "select_limit",
        [MIGRATE]
        + [q(insert("bannanana", [("hizat", p("p1", "str"))]), p1="soy")] * 3
        + [q(get("many", "bannanana", "hizat", limit=ai(2)), rows_len(2))],
    ),
    case(
        "select_offset",
        "select_offset",
        [MIGRATE]
        + [q(insert("bannanana", [("hizat", p("p1", "i32"))]), p1=v) for v in range(5)]
        + [
            q(
                get(
                    "many",
                    "bannanana",
                    "hizat",
                    order=[(f("bannanana", "hizat"), "asc")],
                    limit=ai(2),
                    offset=p("p1", "i64"),
                ),
                res(want, I32),
                p1=off,
            )
            for off, want in [(2, [2, 3]), (4, [4])]
        ],
    ),
    case(
        "select_order",
        "select_order",
        [MIGRATE]
        + [q(insert("bannanana", [("hizat", p("p1", "i32"))]), p1=v) for v in [0, 12, 9]]
        + [q(get("many", "bannanana", "hizat", order=[(f("bannanana", "hizat"), "asc")]), res([0, 9, 12], I32))],
    ),
    case(
        "select_window",
        "select_window",
        [MIGRATE]
        + pairs("select_window_bannanana", (1, 7), (1, 99), (2, 3), (2, 10))
        + [
            q(
                select(
                    "many",
                    tid("select_window_bannanana"),
                    returns=[
                        nm(
                            "hizat2",
                            (
                                "window",
                                ("fn", "sum", f("select_window_bannanana", "hizat2")),
                                [f("select_window_bannanana", "hizat")],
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
        + [insert_lits("b", ("hizat", s(v))) for v in ["a", "a", "b"]]
        + [
            q(
                select(
                    "many",
                    ("empty",),
                    returns=[nm("h", s("a"))],
                    junctions=[("intersect_all", sel(tid("b"), returns=[nm("h", f("b", "hizat"))]))],
                ),
                rows_len(1),
            ),
            q(
                select(
                    "many",
                    tid("b"),
                    returns=[nm("h", f("b", "hizat"))],
                    junctions=[("except_all", sel(("empty",), returns=[nm("h", s("a"))]))],
                ),
                rows_len(2),
            ),
        ],
    ),
    case(
        "update",
        "update",
        [
            MIGRATE,
            insert_lits("bananna", ("hizat", s("yog"))),
            q(get("one", "bananna", "hizat"), res("yog", STR)),
            q(update("bananna", [("hizat", s("tep"))])),
            q(get("one", "bananna", "hizat"), res("tep", STR)),
        ],
    ),
    case(
        "update_returning",
        "update_returning",
        [
            MIGRATE,
            insert_lits("b", ("hizat", s("yog"))),
            q(update("b", [("hizat", s("tep"))], "maybe_one", returns=[rf("b", "hizat")]), res("tep", STR)),
        ],
    ),
    case(
        "update_where",
        "update_where",
        [MIGRATE, insert_lits("ban", ("hizat", s("yog"))), q(get("one", "ban", "hizat"), res("yog", STR))]
        + [
            step
            for where, want in [("yog2", "yog"), ("yog", "tep")]
            for step in [
                q(
                    update("ban", [("hizat", p("p1", "str"))], where=eq(f("ban", "hizat"), p("p2", "str"))),
                    p1="tep",
                    p2=where,
                ),
                q(get("one", "ban", "hizat"), res(want, STR)),
            ]
        ],
    ),
    case("fixes_pg", "fixes", FIXES),
]


def file_of(name):
    """The module file of the case `name`."""
    return "good-ormning-pg-db-" + name.replace("_", "-") + ".atz"


def registry_entries():
    """The registry entries of the cases' modules (registry.py)."""
    return [(file_of(c["name"]), "pg_db_test", (c["name"],)) for c in CASES]
