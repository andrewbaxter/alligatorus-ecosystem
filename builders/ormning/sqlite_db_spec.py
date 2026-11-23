"""The crate's sqlite integration tests (good-ormning `source/integration_tests`: `build_sqlite.rs` and
`tests/sqlite.rs`), ported for good-ormning-sqlite-db-test.atz, which runs them on a real database.

A case is `{name, versions, steps}`:
- `versions`: `[(number, ops), ...]` in migration order, `ops` as in sqlite_spec.py (the version builders).
- `steps`, run in order on a fresh in-memory database:
  - `("migrate", n)`: the crate's `migrate` up to version `n`: the version table's init statements, then the statements
    of each version after the database's current one and its version number stored (the crate's migrate callback
    runs between versions: the steps after a `("migrate", n)` and before the next migrate are that callback);
  - `("query", n, query, params, expect)`: the query (sqlite_spec.py's query format) built against version `n`, its
    parameters bound by name from `params` (`{name: value}`), then run: `expect` None runs it to completion with no
    row, a list of rows (each a list of values in the query's result order) must be exactly the rows produced, an int
    is the number of rows produced (their values unchecked), `"fail"` means SQLite rejects it when run (the crate's
    query returning an error);
  - `("version", value)`: the crate's `get_schema_version`: the version table's init statements, then the stored
    version is `value` (None: no version stored yet, the crate's `-1`).
Queries are what the crate's query macro makes of each test's SQL: field references are `("fref", table, field)` (table
"" for a bare name), number literals `anyint`/`anyfloat`, `count(*)` is `count(1)` (i32), a `rarray(?1)` table source is
`("grarray", param, type)` (the macro's `__good_ormning_rarray`). Extra expressions (rendered by
sqlite_db_test.py's `CaseDb`): `("null", "any_null")` (the macro's `null`), `("agg", call, cond or None, [(x, order)])`
(a function call with `filter (where cond)` and an in-argument `order by`).
Values: int (an integer column), float (a real), str (text), None (NULL), `("blob", text)` (a blob of the text's bytes),
`("array", [values])` (an array parameter: sqlite-rarray-3.51.atz's array of the values, which the query reads with
`rarray(?N)`, the crate's `Rc<Vec<Value>>`; the port renders an array parameter as `rarray(?N)`, and `x in ($1)` as
`x in (select value from rarray(?N))`, like the crate).
Time values are their stored form (`utctime_s` integer seconds, `utctime_ms` text), the crate's chrono/jiff variants
being the same at the SQL level.
"""

from .sqlite_spec import inner_select


def parameter(name, primitive, *modifiers):
    return ("param", name, (primitive,) + modifiers)


def field_reference(table, field):
    """A field reference as the crate's query macro makes it (`"table"."field"`, table "" for a bare `"field"`)."""
    return ("fref", table, field)


def any_int(number):
    return ("anyint", number)


def string(text):
    return ("str", text)


def named(name, expression):
    return ("named", name, expression)


def returned_field(table, field):
    """`"table"."field" as "field"`."""
    return named(field, field_reference(table, field))


def equals(left, right):
    return ("bin", "equals", left, right)


def select(result_count, source, **clauses):
    return ("select", source, clauses, result_count)


def insert(table, values, result_count="none", **clauses):
    return ("insert", table, values, clauses, result_count)


def update(table, values, result_count="none", **clauses):
    return ("update", table, values, clauses, result_count)


def delete(table, result_count="none", **clauses):
    return ("delete", table, clauses, result_count)


def get(result_count, table, *fields, **clauses):
    """`select "table"."field" as "field", ... from "table"`."""
    return select(result_count, ("table", table), returns=[returned_field(table, field) for field in fields], **clauses)


def query_step(query, expect=None, version=1, **parameters):
    return ("query", version, query, parameters, expect)


def table(name, *fields):
    """A table and its fields `(name, type)`."""
    return [("table", name)] + [("field", name, field_name, field_type) for field_name, field_type in fields]


def one(*ops):
    """A module with the single version 1."""
    return [(1, list(ops))]


CUSTOM_FIELDS = [
    "my_bool",
    "my_i32",
    "my_i64",
    "my_u32",
    "my_f32",
    "my_f64",
    "my_bytes",
    "my_string",
    "my_utctime_chrono",
    "my_utctime_chrono",
    "my_utctime_jiff",
    "my_utctime_jiff",
]
# The custom fields' values, stored form.
CUSTOM_VALUES = [True, 13, -22, 14, 12.0, 99.0, ("blob", "hi"), "hogo", 942541333, 929355237, 942541333, 929355237]
# 1937-12-01 00:00:00 UTC, the time tests' date: utctime_s, utctime_ms stored forms.
DATE_SECONDS = -1012521600
DATE_MILLISECONDS = "1937-12-01 00:00:00.000"


def bananna(*type_):
    """The `bananna` table with the field `hizat` of type `type_`, version 1."""
    return one(*table("bananna", ("hizat", type_)))


SCHEMAS = {
    "hello_world": one(
        ("table", "hello_world_users"),
        ("rowid", "hello_world_users", None),
        ("field", "hello_world_users", "name", ("str",)),
        ("field", "hello_world_users", "points", ("i64",)),
    ),
    "base_insert": one(*table("bannanana", ("hizat", ("str",)), ("hizat2", ("i32", "opt")))),
    "constraint": one(*table("bannanana", ("hizat", ("str",))), ("pk", "bannanana", "hizat_pk", ["hizat"], None)),
    "delete": one(*table("b", ("hizat", ("str",)))),
    "insert_on_conflict_do_nothing": one(
        *table("bannanana", ("hizat", ("str",))), ("index", "bannanana", "all", ["hizat"], True, None)
    ),
    "insert_on_conflict_update": one(
        *table("bannanana", ("hizat", ("str",)), ("two", ("i32",))),
        ("index", "bannanana", "all", ["hizat"], True, None),
    ),
    "insert_select": one(
        *table(
            "triple",
            ("subject", ("str",)),
            ("predicate", ("str",)),
            ("object", ("str",)),
            ("commit_", ("i64",)),
            ("exists", ("bool",)),
        ),
        *table("subjobj", ("value", ("str",))),
        ("index", "subjobj", "subjobj_value_idx", ["value"], True, None),
        *table("predicate", ("value", ("str",))),
        ("index", "predicate", "predicate_value_idx", ["value"], True, None),
        *table(
            "triple2",
            ("subject", ("str",)),
            ("predicate", ("str",)),
            ("object", ("str",)),
            ("commit_", ("i64",)),
            ("exists", ("bool",)),
        ),
        *table(
            "triple_snapshot",
            ("subject", ("str",)),
            ("predicate", ("str",)),
            ("object", ("str",)),
            ("commit_", ("i64",)),
        ),
        ("index", "triple_snapshot", "triple_snapshot_spo", ["subject", "predicate", "object"], True, None),
    ),
    "inline_param_i32": one(*table("bananna", ("hizat", ("i32",)))),
    "default": [
        (0, table("default_table", ("id", ("i32",)))),
        (1, table("default_table", ("id", ("i32",))) + table("default_table_v1", ("id", ("i32",)))),
    ],
    "migrate_add_field": [
        (0, table("bannna", ("hizat", ("str",)))),
        (
            1,
            [
                ("custom", "my_i64", "MyI64", "i64"),
                *table(
                    "bannna",
                    ("hizat", ("str",)),
                    ("zomzom", ("bool", ("fill", ("bool", True)))),
                    ("zamzam", ("ct:my_i64", ("fill", ("cast", ("i64", 7), ("ct:my_i64",))))),
                    ("zemzem", ("ct:my_i64", ("fill", ("i64", 5)))),
                ),
            ],
        ),
    ],
    "migrate_add_table": [
        (0, table("bnanana", ("hizat", ("str",)))),
        (1, table("bnanana", ("hizat", ("str",))) + table("migrate_add_table_two", ("two", ("i32",)))),
    ],
    "migrate_pre_migration": [
        (
            0,
            table("migrate_pre_migration_v0_banana", ("hizat", ("str",)))
            + table("migrate_pre_migration_v0_two", ("two", ("i32",))),
        ),
        (1, table("migrate_pre_migration_v0_banana", ("hizat", ("str",)))),
    ],
    "migrate_remove_field": [
        (0, table("bnanaa", ("hizat", ("str",)), ("zomzom", ("bool", "opt")))),
        (1, table("bnanaa", ("hizat", ("str",)))),
    ],
    "migrate_remove_table": [
        (version, table("bananana", ("hizat", ("str",))) + table("migrate_remove_table_two", ("two", ("i32",))))
        for version in [0, 1]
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
    "migrate_rebuild_table": [
        (
            0,
            table("bananna", ("hizat", ("str",)), ("zomzom", ("i32",)))
            + [("pk", "bananna", "bananna_pk", ["hizat"], None)],
        ),
        (
            1,
            table("bananna", ("hizat", ("str",)), ("zomzom", ("i32",)))
            + [("pk", "bananna", "bananna_pk", ["hizat"], None)]
            + table("bananna_new", ("hizat", ("str",)), ("zomzom", ("i32",)))
            + [("pk", "bananna_new", "bananna_pk", ["zomzom"], None)],
        ),
        (
            2,
            [
                ("table", "bananna", "bananna_new"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["zomzom"], None),
            ],
        ),
    ],
    "migrate_rename_field": [
        (0, table("bannna", ("hozot", ("str",)))),
        (1, table("bannna", ("hizat", ("str", ("renamed", "hozot"))))),
    ],
    "migrate_rename_table": [
        (0, table("migrate_rename_table_bnanana", ("hizat", ("str",)))),
        (1, [("table", "bana", "migrate_rename_table_bnanana"), ("field", "bana", "hizat", ("str",))]),
    ],
    "nested_paren": one(*table("t", ("val", ("i32",)), ("a", ("bool",)), ("b", ("bool",)))),
    "param_custom": [
        (
            1,
            [
                ("custom", custom_id, rust_name, base)
                for custom_id, rust_name, base in [
                    ("my_bool", "MyBool", "bool"),
                    ("my_i32", "MyI32", "i32"),
                    ("my_i64", "MyI64", "i64"),
                    ("my_u32", "MyU32", "u32"),
                    ("my_f32", "MyF32", "f32"),
                    ("my_f64", "MyF64", "f64"),
                    ("my_bytes", "MyBytes", "bytes"),
                    ("my_string", "MyString", "str"),
                    ("my_utctime_chrono", "MyUtctimeChrono", "utctime_s"),
                    ("my_utctime_jiff", "MyUtctimeJiff", "utctime_s"),
                ]
            ]
            + table(
                "bananna", *[("x_" + str(i), ("ct:" + custom_field,)) for i, custom_field in enumerate(CUSTOM_FIELDS)]
            ),
        )
    ],
    "param_opt_custom": one(
        ("custom", "my_string", "MyString", "str"), *table("bananna", ("hizat", ("ct:my_string", "opt")))
    ),
    "str": bananna("str"),
    "str_two": one(*table("bananna", ("hizat", ("str",)), ("two", ("i32",)))),
    "query_correlated_subquery": one(*table("b", ("hizat", ("str",))), *table("snap", ("hizat", ("str",)))),
    "query_indexed_by": one(
        *table("bananna", ("hizat", ("str",))), ("index", "bananna", "bananna_hizat", ["hizat"], False, None)
    ),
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
    "i32_pair": one(*table("bannanana", ("hizat", ("i32",)), ("hizat2", ("i32",)))),
    "select_join": one(
        *table("b", ("hizat", ("str",)), ("three", ("i32",))),
        *table("select_join_two", ("hizat", ("str",)), ("two", ("str",))),
    ),
    "select_nested_join": one(
        *table("nj_a", ("id", ("str",)), ("val", ("i32",))),
        *table("nj_b", ("id", ("str",)), ("a_id", ("str",))),
        *table("nj_c", ("b_id", ("str",)), ("label", ("str",))),
    ),
    "bannanana_str": one(*table("bannanana", ("hizat", ("str",)))),
    "bannanana_i32": one(*table("bannanana", ("hizat", ("i32",)))),
    "fixes": one(
        ("table", "t"),
        ("rowid", "t", "id"),
        ("field", "t", "name", ("str",)),
        ("field", "t", "n", ("i32",)),
        ("field", "t", "f", ("f64",)),
        ("field", "t", "x", ("i64", "opt")),
        ("index", "t", "t_name", ["name"], True, None),
        *table("u", ("uname", ("str",)), ("t_id", ("i64", "opt"))),
    ),
}

COUNT = named("x", ("fn", "count", ("i32", 1)))  # `count(*) as "x"`
TUPLES = [[string("a"), any_int(1)], [string("b"), any_int(2)], [string("c"), any_int(3)]]


def count(result_count, table, where):
    """`select count(*) as "x" from "table" where ...`."""
    return select(result_count, ("table", table), returns=[COUNT], where=where)


GENRE = ["date", "genre", "secondary", "sort", "rank", "track"]
GENRE_TYPES = {"genre": "str", "secondary": "str", "track": "str"}


def pairs(*rows):
    """Inserts of `(hizat, hizat2)` params into `bannanana`."""
    return [
        query_step(
            insert("bannanana", [("hizat", parameter("p1", "i32")), ("hizat2", parameter("p2", "i32"))]),
            p1=hizat,
            p2=hizat2,
        )
        for hizat, hizat2 in rows
    ]


def join_case(name, join_type, left_rows, right_rows, expect):
    """A select_join case: `b` and `select_join_two` rows (inserted in the migrate callback), then `b` joined to
    `select_join_two` on `hizat`."""
    on = (
        None
        if join_type == "cross"
        else equals(("paren", field_reference("b", "hizat")), field_reference("select_join_two", "hizat"))
    )
    return {
        "name": name,
        "versions": SCHEMAS["select_join"],
        "steps": [("migrate", 1)]
        + [query_step(insert("b", [("hizat", string(hizat)), ("three", any_int(value))])) for hizat, value in left_rows]
        + [
            query_step(insert("select_join_two", [("hizat", string(hizat)), ("two", string(value))]))
            for hizat, value in right_rows
        ]
        + [
            query_step(
                select(
                    "one" if join_type == "left" else "many",
                    ("table", "b"),
                    returns=[returned_field("b", "three"), returned_field("select_join_two", "two")],
                    joins=[(join_type, ("table", "select_join_two"), None, on)],
                ),
                expect,
            )
        ],
    }


TABLE_T_NAME = [("expr", field_reference("t", "name"))]  # `select "t"."name"`


def table_t_names(result_count, **clauses):
    """`select "t"."name" from "t" ...`."""
    return select(result_count, ("table", "t"), returns=TABLE_T_NAME, **clauses)


TRIPLE = ["subject", "predicate", "object", "commit_"]
CASES = [
    {
        "name": "base_insert",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bannanana", [("hizat", parameter("p1", "str"))]), p1="soy"),
            query_step(get("one", "bannanana", "hizat"), [["soy"]]),
        ],
    },
    {"name": "constraint", "versions": SCHEMAS["base_insert"], "steps": [("migrate", 1)]},
    {
        "name": "delete",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            query_step(insert("b", [("hizat", string("seeon"))])),
            query_step(get("maybe_one", "b", "hizat"), [["seeon"]]),
            query_step(delete("b")),
            query_step(get("maybe_one", "b", "hizat"), []),
        ],
    },
    {
        "name": "delete_cte_macro",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            query_step(insert("b", [("hizat", string("seeon"))])),
            query_step(
                delete(
                    "b",
                    where=(
                        "exists",
                        inner_select(
                            ("table_id", "hibbo"),
                            returns=[returned_field("hibbo", "zathi")],
                            where=equals(field_reference("hibbo", "zathi"), field_reference("b", "hizat")),
                        ),
                    ),
                    **{
                        "with": (
                            False,
                            [
                                (
                                    "hibbo",
                                    [("zathi", None)],
                                    inner_select(
                                        ("table", "b"), returns=[named("zathi", field_reference("b", "hizat"))]
                                    ),
                                    [],
                                )
                            ],
                        )
                    },
                )
            ),
            query_step(get("maybe_one", "b", "hizat"), []),
        ],
    },
    {
        "name": "delete_returning",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            query_step(insert("b", [("hizat", string("seeon"))])),
            query_step(get("maybe_one", "b", "hizat"), 1),
            query_step(delete("b", where=equals(field_reference("b", "hizat"), parameter("p1", "str"))), p1="seeon"),
            query_step(get("maybe_one", "b", "hizat"), 0),
        ],
    },
    {
        "name": "delete_where",
        "versions": one(*table("ba", ("hizat", ("str",)))),
        "steps": [
            ("migrate", 1),
            query_step(insert("ba", [("hizat", string("seeon"))])),
            query_step(delete("ba", where=equals(field_reference("ba", "hizat"), parameter("p1", "str"))), p1="nozo"),
            query_step(get("maybe_one", "ba", "hizat"), [["seeon"]]),
            query_step(delete("ba", where=equals(field_reference("ba", "hizat"), parameter("p1", "str"))), p1="seeon"),
            query_step(get("maybe_one", "ba", "hizat"), []),
        ],
    },
    {"name": "get_version_postmigrate", "versions": SCHEMAS["base_insert"], "steps": [("migrate", 1), ("version", 1)]},
    {"name": "get_version_premigrate", "versions": SCHEMAS["base_insert"], "steps": [("version", None)]},
    # good_query_combinations: its two databases (the default one, the named one) are two cases.
    {
        "name": "good_query_combinations",
        "versions": SCHEMAS["default"],
        "steps": [
            ("migrate", 1),
            query_step(insert("default_table", [("id", any_int(1))])),
            query_step(insert("default_table", [("id", any_int(2))]), version=0),
        ],
    },
    {
        "name": "good_query_combinations_custom",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bannanana", [("hizat", string("test"))])),
            query_step(insert("bannanana", [("hizat", string("test2"))])),
        ],
    },
    {
        "name": "hello_world",
        "versions": SCHEMAS["hello_world"],
        "steps": [
            ("migrate", 1),
            query_step(
                insert("hello_world_users", [("name", parameter("p1", "str")), ("points", parameter("p2", "i64"))]),
                p1="rust human",
                p2=0,
            ),
            query_step(get("many", "hello_world_users", "rowid"), [[1]]),
            query_step(
                get(
                    "one",
                    "hello_world_users",
                    "name",
                    "points",
                    where=equals(field_reference("hello_world_users", "rowid"), parameter("p1", "i64")),
                ),
                [["rust human", 0]],
                p1=1,
            ),
        ],
    },
    {
        "name": "inline_param_complex",
        "versions": SCHEMAS["inline_param_i32"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", parameter("p1", "i32"))]), p1=47),
            query_step(
                get(
                    "one",
                    "bananna",
                    "hizat",
                    where=(
                        "bin",
                        "and",
                        equals(field_reference("bananna", "hizat"), parameter("p1", "i32")),
                        parameter("p2", "bool"),
                    ),
                ),
                [[47]],
                p1=47,
                p2=True,
            ),
        ],
    },
    *[
        {
            "name": name,
            "versions": versions,
            "steps": [
                ("migrate", 1),
                query_step(insert("bananna", [("hizat", parameter("p1", "i32"))]), p1=22),
                query_step(
                    get(
                        "one",
                        "bananna",
                        "hizat",
                        where=equals(field_reference("bananna", "hizat"), parameter("p1", "i32")),
                    ),
                    [[22]],
                    p1=22,
                ),
            ],
        }
        for name, versions in [
            ("inline_param_i32", SCHEMAS["inline_param_i32"]),
            ("inline_param_i32_common_syntax", SCHEMAS["inline_param_i32"]),
        ]
    ],
    {
        "name": "inline_param_with_path",
        "versions": SCHEMAS["inline_param_i32"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", parameter("p1", "i32"))]), p1=2147483647),
            query_step(get("one", "bananna", "hizat"), [[2147483647]]),
        ],
    },
    {
        "name": "insert_on_conflict_do_nothing",
        "versions": SCHEMAS["insert_on_conflict_do_nothing"],
        "steps": [
            ("migrate", 1),
            *[
                query_step(
                    insert(
                        "bannanana",
                        [("hizat", parameter("p1", "str"))],
                        "maybe_one",
                        conflict=("do_nothing",),
                        returns=[named("one", any_int(1))],
                    ),
                    expected,
                    p1="soy",
                )
                for expected in [1, 0]
            ],
        ],
    },
    {
        "name": "insert_on_conflict_update",
        "versions": SCHEMAS["insert_on_conflict_update"],
        "steps": [("migrate", 1)]
        + [
            query_step(
                insert(
                    "bannanana",
                    [("hizat", parameter("p1", "str")), ("two", parameter("p2", "i32"))],
                    "one",
                    conflict=(
                        "do_update",
                        ["hizat"],
                        [("two", ("bin", "plus", field_reference("bannanana", "two"), any_int(1)))],
                    ),
                    returns=[returned_field("bannanana", "two")],
                ),
                [[want]],
                p1=hizat,
                p2=two,
            )
            for hizat, two, want in [("soy", 33, 33), ("soy", 7, 34), ("yyyy", 7, 7)]
        ],
    },
    {
        "name": "insert_on_conflict_update_excluded",
        "versions": SCHEMAS["insert_select"],
        "steps": [
            ("migrate", 1),
            query_step(
                insert(
                    "triple_snapshot",
                    [
                        (column, parameter("p" + str(i + 1), "i64" if column == "commit_" else "str"))
                        for i, column in enumerate(TRIPLE)
                    ],
                    conflict=(
                        "do_update",
                        ["subject", "predicate", "object"],
                        [("commit_", field_reference("excluded", "commit_"))],
                    ),
                ),
                p1="a",
                p2="b",
                p3="c",
                p4=1,
            ),
        ],
    },
    {
        "name": "insert_select",
        "versions": SCHEMAS["insert_select"],
        "steps": [
            ("migrate", 1),
            query_step(
                insert(
                    "triple",
                    [],
                    rows=(
                        TRIPLE + ["exists"],
                        [
                            [string("s1"), string("p1"), string("o1"), any_int(1), ("bool", True)],
                            [string("s1"), string("p1"), string("o1"), any_int(2), ("bool", False)],
                            [string("s2"), string("p2"), string("o2"), any_int(1), ("bool", True)],
                        ],
                    ),
                )
            ),
            query_step(
                insert(
                    "subjobj",
                    [],
                    conflict=("or_ignore",),
                    select=(
                        ["value"],
                        inner_select(
                            ("table", "triple"),
                            returns=[("expr", field_reference("", "subject"))],
                            junctions=[
                                (
                                    "union",
                                    inner_select(
                                        ("table", "triple"), returns=[("expr", field_reference("", "object"))]
                                    ),
                                )
                            ],
                        ),
                    ),
                )
            ),
            query_step(
                insert(
                    "predicate",
                    [],
                    conflict=("or_ignore",),
                    select=(
                        ["value"],
                        inner_select(("table", "triple"), returns=[("expr", field_reference("", "predicate"))]),
                    ),
                )
            ),
            query_step(
                insert(
                    "triple2",
                    [],
                    select=(
                        TRIPLE + ["exists"],
                        inner_select(
                            ("table", "triple"),
                            returns=[("expr", field_reference("", column)) for column in TRIPLE + ["exists"]],
                        ),
                    ),
                )
            ),
            query_step(
                insert(
                    "triple_snapshot",
                    [],
                    select=(
                        TRIPLE,
                        inner_select(
                            ("table", "triple"),
                            alias="t1",
                            returns=[("expr", field_reference("", column)) for column in TRIPLE],
                            where=(
                                "paren",
                                (
                                    "bin",
                                    "and",
                                    equals(
                                        field_reference("", "commit_"),
                                        (
                                            "subsel",
                                            inner_select(
                                                ("table", "triple"),
                                                alias="t2",
                                                returns=[("expr", ("fn", "max", field_reference("", "commit_")))],
                                                where=(
                                                    "paren",
                                                    (
                                                        "bin",
                                                        "and",
                                                        (
                                                            "bin",
                                                            "and",
                                                            equals(
                                                                field_reference("t1", "subject"),
                                                                field_reference("t2", "subject"),
                                                            ),
                                                            equals(
                                                                field_reference("t1", "predicate"),
                                                                field_reference("t2", "predicate"),
                                                            ),
                                                        ),
                                                        equals(
                                                            field_reference("t1", "object"),
                                                            field_reference("t2", "object"),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    equals(field_reference("", "exists"), ("bool", True)),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ],
    },
    {
        "name": "migrate_add_field",
        "versions": SCHEMAS["migrate_add_field"],
        "steps": [
            ("migrate", 0),
            query_step(insert("bannna", [("hizat", string("nizoot"))]), version=0),
            ("migrate", 1),
            query_step(get("maybe_one", "bannna", "hizat", "zomzom", "zamzam", "zemzem"), [["nizoot", 1, 7, 5]]),
            query_step(
                update("bannna", [("zamzam", ("prefix", "minus", any_int(9))), ("zemzem", ("paren", any_int(4)))])
            ),
            query_step(
                insert(
                    "bannna",
                    [
                        ("hizat", string("b")),
                        ("zomzom", ("bool", False)),
                        ("zamzam", ("prefix", "minus", any_int(1))),
                        ("zemzem", any_int(2)),
                    ],
                )
            ),
            query_step(
                get("many", "bannna", "hizat", "zamzam", "zemzem", order=[(field_reference("bannna", "hizat"), "asc")]),
                [["b", -1, 2], ["nizoot", -9, 4]],
            ),
        ],
    },
    {
        "name": "migrate_add_table",
        "versions": SCHEMAS["migrate_add_table"],
        "steps": [
            ("migrate", 1),
            query_step(insert("migrate_add_table_two", [("two", parameter("p1", "i32"))]), p1=23),
        ],
    },
    {
        "name": "migrate_pre_migration",
        "versions": SCHEMAS["migrate_pre_migration"],
        "steps": [
            ("migrate", 0),
            query_step(insert("migrate_pre_migration_v0_two", [("two", any_int(7))]), version=0),
            ("migrate", 1),
        ],
    },
    {
        "name": "migrate_remove_field",
        "versions": SCHEMAS["migrate_remove_field"],
        "steps": [("migrate", 1), query_step(insert("bnanaa", [("hizat", parameter("p1", "str"))]), p1="yordol")],
    },
    {"name": "migrate_remove_table", "versions": SCHEMAS["migrate_remove_table"], "steps": [("migrate", 1)]},
    {
        "name": "migrate_indices",
        "versions": SCHEMAS["migrate_indices"],
        "steps": [
            ("migrate", 2),
            query_step(insert("banana", [("hizat2", string("a"))]), version=2),
            query_step(insert("banana", [("hizat2", string("a"))]), "fail", version=2),
        ],
    },
    {
        "name": "migrate_rebuild_table",
        "versions": SCHEMAS["migrate_rebuild_table"],
        "steps": [
            ("migrate", 0),
            query_step(insert("bananna", [("hizat", string("a")), ("zomzom", any_int(1))]), version=0),
            ("migrate", 1),
            query_step(
                insert(
                    "bananna_new",
                    [],
                    select=(
                        ["hizat", "zomzom"],
                        inner_select(
                            ("table", "bananna"),
                            returns=[
                                ("expr", field_reference("bananna", "hizat")),
                                ("expr", field_reference("bananna", "zomzom")),
                            ],
                        ),
                    ),
                )
            ),
            ("migrate", 2),
            query_step(get("many", "bananna", "hizat", "zomzom"), [["a", 1]], version=2),
            query_step(insert("bananna", [("hizat", string("b")), ("zomzom", any_int(1))]), "fail", version=2),
        ],
    },
    {
        "name": "migrate_rename_field",
        "versions": SCHEMAS["migrate_rename_field"],
        "steps": [("migrate", 1), query_step(insert("bannna", [("hizat", string("nizoot"))]))],
    },
    {
        "name": "migrate_rename_table",
        "versions": SCHEMAS["migrate_rename_table"],
        "steps": [
            ("migrate", 0),
            query_step(insert("migrate_rename_table_bnanana", [("hizat", string("survives"))]), version=0),
            ("migrate", 1),
            query_step(get("maybe_one", "bana", "hizat"), [["survives"]]),
        ],
    },
    {
        "name": "nested_paren",
        "versions": SCHEMAS["nested_paren"],
        "steps": [("migrate", 1)]
        + [
            query_step(
                insert(
                    "t",
                    [("val", parameter("p1", "i32")), ("a", parameter("p2", "bool")), ("b", parameter("p3", "bool"))],
                ),
                p1=number,
                p2=flag_a,
                p3=flag_b,
            )
            for number, flag_a, flag_b in [(1, False, True), (2, True, False), (3, False, False)]
        ]
        + [
            query_step(
                get(
                    "many",
                    "t",
                    "val",
                    where=(
                        "bin",
                        "and",
                        ("bin", "greater_than", field_reference("t", "val"), parameter("p1", "i32")),
                        ("paren", ("bin", "or", field_reference("t", "a"), field_reference("t", "b"))),
                    ),
                ),
                [[2]],
                p1=1,
            )
        ],
    },
    {
        "name": "param_custom",
        "versions": SCHEMAS["param_custom"],
        "steps": [
            ("migrate", 1),
            query_step(
                insert(
                    "bananna",
                    [
                        ("x_" + str(i), parameter("p" + str(i + 1), "ct:" + custom_field))
                        for i, custom_field in enumerate(CUSTOM_FIELDS)
                    ],
                ),
                **{"p" + str(i + 1): value for i, value in enumerate(CUSTOM_VALUES)},
            ),
            query_step(
                get("one", "bananna", *["x_" + str(i) for i in range(len(CUSTOM_FIELDS))]),
                [[1 if value is True else value for value in CUSTOM_VALUES]],
            ),
        ],
    },
    {
        "name": "param_opt_custom",
        "versions": SCHEMAS["param_opt_custom"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", parameter("p1", "ct:my_string", "opt"))]), p1="higgins"),
            query_step(get("one", "bananna", "hizat"), [["higgins"]]),
        ],
    },
    {
        "name": "param_arr_i32",
        "versions": bananna("i32"),
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", parameter("p1", "i32"))]), p1=7),
            query_step(
                get(
                    "many",
                    "bananna",
                    "hizat",
                    where=(
                        "bin",
                        "in",
                        field_reference("bananna", "hizat"),
                        (
                            "subsel",
                            inner_select(
                                ("grarray", "p1", ("i32", "arr")), returns=[("expr", field_reference("", "value"))]
                            ),
                        ),
                    ),
                ),
                [[7]],
                p1=("array", [7]),
            ),
        ],
    },
    # The param_<type> tests; the chrono and jiff variants of a time type are one case (the same SQL and stored form).
    *[
        {
            "name": "param_" + name,
            "versions": bananna(*type_),
            "steps": [
                ("migrate", 1),
                query_step(insert("bananna", [("hizat", parameter("p1", *type_))]), p1=value),
                query_step(get("one", "bananna", "hizat"), [[value]]),
            ],
        }
        for name, type_, value in [
            ("i32", ("i32",), 22),
            ("opt_i32", ("i32", "opt"), 47),
            ("opt_utctime_ms", ("utctime_ms", "opt"), DATE_MILLISECONDS),
            ("opt_utctime_s", ("utctime_s", "opt"), DATE_SECONDS),
            ("utctime_ms", ("utctime_ms",), DATE_MILLISECONDS),
            ("utctime_s", ("utctime_s",), DATE_SECONDS),
        ]
    ],
    *[
        {
            "name": "param_" + name + "_null",
            "versions": bananna(*type_),
            "steps": [
                ("migrate", 1),
                query_step(insert("bananna", [("hizat", ("null", "any_null"))])),
                query_step(get("one", "bananna", "hizat"), [[None]]),
            ],
        }
        for name, type_ in [
            ("opt_i32", ("i32", "opt")),
            ("opt_utctime_ms", ("utctime_ms", "opt")),
            ("opt_utctime_s", ("utctime_s", "opt")),
        ]
    ],
    {
        "name": "query_between",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bannanana", [("hizat", string("a")), ("hizat2", any_int(5))])),
            query_step(
                count("one", "bannanana", ("between", field_reference("", "hizat2"), False, any_int(1), any_int(10))),
                [[1]],
            ),
        ],
    },
    {
        "name": "query_case",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bannanana", [("hizat", string("a")), ("hizat2", any_int(5))])),
            query_step(
                select(
                    "one",
                    ("table", "bannanana"),
                    returns=[
                        named(
                            "res",
                            (
                                "case",
                                None,
                                [
                                    (
                                        ("bin", "greater_than", field_reference("", "hizat2"), any_int(0)),
                                        string("positive"),
                                    )
                                ],
                                string("non-positive"),
                            ),
                        )
                    ],
                ),
                [["positive"]],
            ),
        ],
    },
    {
        "name": "query_collate",
        "versions": SCHEMAS["str"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", string("abc"))])),
            query_step(
                select(
                    "one",
                    ("table", "bananna"),
                    returns=[named("x", field_reference("", "hizat"))],
                    where=equals(("collate", field_reference("", "hizat"), "nocase"), string("ABC")),
                ),
                [["abc"]],
            ),
        ],
    },
    {
        "name": "query_correlated_subquery",
        "versions": SCHEMAS["query_correlated_subquery"],
        "steps": [
            ("migrate", 1),
            query_step(insert("b", [("hizat", string("seeon"))])),
            query_step(insert("snap", [("hizat", string("seeon"))])),
            query_step(
                delete(
                    "b",
                    where=(
                        "exists",
                        inner_select(
                            ("table", "snap"),
                            returns=[("expr", any_int(1))],
                            where=equals(field_reference("b", "hizat"), field_reference("snap", "hizat")),
                        ),
                    ),
                )
            ),
            query_step(get("maybe_one", "b", "hizat"), []),
        ],
    },
    {
        "name": "query_cte_subquery",
        "versions": SCHEMAS["str"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", string("a"))])),
            query_step(
                select(
                    "one",
                    ("empty",),
                    returns=[
                        named(
                            "x",
                            (
                                "subsel",
                                inner_select(
                                    ("table_id", "t"),
                                    returns=[("expr", field_reference("", "v"))],
                                    **{
                                        "with": (
                                            False,
                                            [
                                                (
                                                    "t",
                                                    [("v", None)],
                                                    inner_select(("empty",), returns=[named("v", any_int(1))]),
                                                    [],
                                                )
                                            ],
                                        )
                                    },
                                ),
                            ),
                        )
                    ],
                ),
                [[1]],
            ),
        ],
    },
    {
        "name": "query_filter",
        "versions": SCHEMAS["str_two"],
        "steps": [("migrate", 1)]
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
                    ("table", "bananna"),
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
                [[10]],
            )
        ],
    },
    # query_glob, query_indexed_by, query_tuple_cmp, query_tuple_in: the crate runs the setup (and for glob and
    # indexed_by the query) as raw SQL; here they are the same statements as macro queries.
    {
        "name": "query_glob",
        "versions": SCHEMAS["str"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", string("hello"))])),
            query_step(insert("bananna", [("hizat", string("world"))])),
            query_step(count("one", "bananna", ("bin", "glob", field_reference("", "hizat"), string("hel*"))), [[1]]),
        ],
    },
    {
        "name": "query_having",
        "versions": SCHEMAS["str_two"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", string("a")), ("two", any_int(10))])),
            query_step(insert("bananna", [("hizat", string("b")), ("two", any_int(20))])),
            query_step(
                select(
                    "many",
                    ("table", "bananna"),
                    returns=[named("x", field_reference("", "hizat"))],
                    group=[field_reference("", "hizat")],
                    having=("bin", "greater_than", ("fn", "sum", field_reference("", "two")), any_int(15)),
                ),
                [["b"]],
            ),
        ],
    },
    {
        "name": "query_indexed_by",
        "versions": SCHEMAS["query_indexed_by"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", string("hello"))])),
            query_step(
                select(
                    "one",
                    ("table", "bananna"),
                    hint=("indexed_by", "bananna_hizat"),
                    returns=[("expr", field_reference("", "hizat"))],
                    where=equals(field_reference("", "hizat"), string("hello")),
                ),
                [["hello"]],
            ),
        ],
    },
    {
        "name": "query_is_distinct_from",
        "versions": bananna("str", "opt"),
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", ("null", "any_null"))])),
            query_step(
                count("one", "bananna", ("bin", "is_distinct_from", field_reference("", "hizat"), string("abc"))), [[1]]
            ),
            query_step(
                count(
                    "one",
                    "bananna",
                    ("bin", "is_not_distinct_from", field_reference("", "hizat"), ("null", "any_null")),
                ),
                [[1]],
            ),
        ],
    },
    {
        "name": "query_like_escape",
        "versions": SCHEMAS["str"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", string("a%b"))])),
            query_step(
                count("one", "bananna", ("like", field_reference("", "hizat"), string("a!%b"), string("!"), False)),
                [[1]],
            ),
        ],
    },
    {
        "name": "query_tuple_cmp",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bannanana", [], rows=(["hizat", "hizat2"], TUPLES))),
            query_step(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[("expr", field_reference("", "hizat"))],
                    where=(
                        "bin",
                        "less_than",
                        ("array", [field_reference("", "hizat"), field_reference("", "hizat2")]),
                        ("array", [string("b"), any_int(3)]),
                    ),
                    order=[(field_reference("", "hizat"), "asc")],
                ),
                [["a"], ["b"]],
            ),
            query_step(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[("expr", field_reference("", "hizat"))],
                    where=equals(
                        ("array", [field_reference("", "hizat"), field_reference("", "hizat2")]),
                        ("array", [string("b"), any_int(2)]),
                    ),
                ),
                [["b"]],
            ),
        ],
    },
    {
        "name": "query_tuple_in",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            query_step(insert("bannanana", [], rows=(["hizat", "hizat2"], TUPLES))),
            query_step(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[("expr", field_reference("", "hizat"))],
                    where=(
                        "bin",
                        "in",
                        ("array", [field_reference("", "hizat"), field_reference("", "hizat2")]),
                        ("array", [("array", [string("a"), any_int(1)]), ("array", [string("c"), any_int(3)])]),
                    ),
                    order=[(field_reference("", "hizat"), "asc")],
                ),
                [["a"], ["c"]],
            ),
        ],
    },
    {
        "name": "query_window_frame",
        "versions": SCHEMAS["str_two"],
        "steps": [("migrate", 1)]
        + [
            query_step(insert("bananna", [("hizat", string("key")), ("two", parameter("p1", "i32"))]), p1=i)
            for i in [1, 2, 3]
        ]
        + [
            query_step(
                select(
                    "many",
                    ("table", "bananna"),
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
                [[1], [3], [6]],
            )
        ],
    },
    {
        "name": "repeated_param",
        "versions": SCHEMAS["repeated_param"],
        "steps": [("migrate", 1)]
        + [
            query_step(
                insert(
                    "genrerank",
                    [
                        (column, parameter("repdate" if column == "date" else column, GENRE_TYPES.get(column, "i32")))
                        for column in GENRE
                    ],
                    conflict=(
                        "do_update",
                        ["genre", "secondary", "sort", "track"],
                        [("date", parameter("repdate", "i32")), ("rank", parameter("rank", "i32"))],
                    ),
                ),
                repdate=date,
                genre="rock",
                secondary="classic",
                sort=1,
                rank=rank,
                track="song1",
            )
            for date, rank in [(20260501, 10), (20260502, 5)]
        ]
        + [
            query_step(get("one", "genrerank", "date"), [[20260502]]),
            query_step(get("one", "genrerank", "rank"), [[5]]),
        ],
    },
    {
        "name": "returning_wildcard",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            # `returning *`: the macro expands it to the table's fields, by id.
            query_step(
                insert(
                    "bannanana",
                    [("hizat", string("hi"))],
                    "one",
                    returns=[returned_field("bannanana", "hizat"), returned_field("bannanana", "hizat2")],
                ),
                [["hi", None]],
            ),
        ],
    },
    # The crate sorts the results of select_cte, select_group_by, select_junction, select_window; here they are in the
    # order SQLite produces them.
    {
        "name": "select_cte",
        "versions": SCHEMAS["i32_pair"],
        "steps": [("migrate", 1)]
        + pairs((1, 7), (1, 99))
        + [
            query_step(
                select(
                    "many",
                    ("table_id", "hibbo"),
                    returns=[returned_field("hibbo", "zathi")],
                    **{
                        "with": (
                            False,
                            [
                                (
                                    "hibbo",
                                    [("zathi", None)],
                                    inner_select(
                                        ("table", "bannanana"), returns=[returned_field("bannanana", "hizat2")]
                                    ),
                                    [],
                                )
                            ],
                        )
                    },
                ),
                [[7], [99]],
            )
        ],
    },
    {
        "name": "select_group_by",
        "versions": SCHEMAS["i32_pair"],
        "steps": [("migrate", 1)]
        + pairs((1, 7), (1, 99), (2, 3), (2, 10))
        + [
            query_step(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[named("hizat2", ("fn", "sum", field_reference("bannanana", "hizat2")))],
                    group=[field_reference("bannanana", "hizat")],
                ),
                [[106], [13]],
            )
        ],
    },
    join_case("select_join", "left", [("key", 33)], [("key", "no")], [[33, "no"]]),
    join_case("select_join_cross", "cross", [("a", 1), ("b", 2)], [("x", "y"), ("z", "w")], 4),
    join_case("select_join_full", "full", [("key", 33), ("lonely", 44)], [("key", "yes"), ("orphan", "no")], 3),
    join_case("select_join_inner", "inner", [("key", 33), ("nomatch", 44)], [("key", "yes")], [[33, "yes"]]),
    join_case("select_join_right", "right", [("key", 33)], [("key", "yes"), ("nomatch", "orphan")], 2),
    {
        "name": "select_junction",
        "versions": SCHEMAS["i32_pair"],
        "steps": [("migrate", 1)]
        + pairs((1, 7), (2, 3))
        + [
            query_step(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[returned_field("bannanana", "hizat")],
                    junctions=[
                        ("union", inner_select(("table", "bannanana"), returns=[returned_field("bannanana", "hizat2")]))
                    ],
                ),
                [[1], [2], [3], [7]],
            )
        ],
    },
    {
        "name": "select_limit",
        "versions": SCHEMAS["bannanana_str"],
        "steps": [("migrate", 1)]
        + [query_step(insert("bannanana", [("hizat", parameter("p1", "str"))]), p1="soy")] * 3
        + [query_step(get("many", "bannanana", "hizat", limit=any_int(2)), 2)],
    },
    {
        "name": "select_nested_join",
        "versions": SCHEMAS["select_nested_join"],
        "steps": [
            ("migrate", 1),
            query_step(insert("nj_a", [("id", string("a1")), ("val", any_int(10))])),
            query_step(insert("nj_b", [("id", string("b1")), ("a_id", string("a1"))])),
            query_step(insert("nj_c", [("b_id", string("b1")), ("label", string("hello"))])),
            query_step(
                select(
                    "one",
                    ("table", "nj_a"),
                    returns=[returned_field("nj_a", "val"), returned_field("nj_c", "label")],
                    joins=[
                        (
                            "left",
                            (
                                "nested",
                                ("table", "nj_b"),
                                None,
                                [
                                    (
                                        "inner",
                                        ("table", "nj_c"),
                                        None,
                                        equals(field_reference("nj_b", "id"), field_reference("nj_c", "b_id")),
                                    )
                                ],
                            ),
                            None,
                            equals(field_reference("nj_a", "id"), field_reference("nj_b", "a_id")),
                        )
                    ],
                ),
                [[10, "hello"]],
            ),
        ],
    },
    {
        "name": "select_offset",
        "versions": SCHEMAS["bannanana_i32"],
        "steps": [("migrate", 1)]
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
                want,
                p1=offset,
            )
            for offset, want in [(2, [[2], [3]]), (4, [[4]])]
        ],
    },
    {
        "name": "select_order",
        "versions": SCHEMAS["bannanana_i32"],
        "steps": [("migrate", 1)]
        + [query_step(insert("bannanana", [("hizat", parameter("p1", "i32"))]), p1=value) for value in [0, 12, 9]]
        + [
            query_step(
                get("many", "bannanana", "hizat", order=[(field_reference("bannanana", "hizat"), "asc")]),
                [[0], [9], [12]],
            )
        ],
    },
    {
        "name": "select_window",
        "versions": SCHEMAS["i32_pair"],
        "steps": [("migrate", 1)]
        + pairs((1, 7), (1, 99), (2, 3), (2, 10))
        + [
            query_step(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[
                        named(
                            "hizat2",
                            (
                                "window",
                                ("fn", "sum", field_reference("bannanana", "hizat2")),
                                [field_reference("bannanana", "hizat")],
                                [],
                                None,
                            ),
                        )
                    ],
                ),
                [[106], [106], [13], [13]],
            )
        ],
    },
    {
        "name": "update",
        "versions": bananna("str"),
        "steps": [
            ("migrate", 1),
            query_step(insert("bananna", [("hizat", string("yog"))])),
            query_step(get("one", "bananna", "hizat"), [["yog"]]),
            query_step(update("bananna", [("hizat", string("tep"))])),
            query_step(get("one", "bananna", "hizat"), [["tep"]]),
        ],
    },
    {
        "name": "update_returning",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            query_step(insert("b", [("hizat", string("yog"))])),
            query_step(
                update("b", [("hizat", string("tep"))], "maybe_one", returns=[returned_field("b", "hizat")]), [["tep"]]
            ),
        ],
    },
    {
        "name": "update_where",
        "versions": one(*table("ban", ("hizat", ("str",)))),
        "steps": [
            ("migrate", 1),
            query_step(insert("ban", [("hizat", string("yog"))])),
            query_step(get("one", "ban", "hizat"), [["yog"]]),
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
                query_step(get("one", "ban", "hizat"), [[want]]),
            ]
        ],
    },
    # fixes_sqlite, without its last assertion (`good_query_one` erroring on two rows is the crate's Rust runtime,
    # SQLite returns the rows).
    {
        "name": "fixes_sqlite",
        "versions": SCHEMAS["fixes"],
        "steps": [
            ("migrate", 1),
            query_step(
                insert(
                    "t",
                    [],
                    rows=(
                        ["name", "n", "f"],
                        [
                            [string("a"), any_int(1), ("anyfloat", 1.5)],
                            [string("b"), any_int(2), ("anyfloat", 2.5)],
                            [string("c"), any_int(2), ("anyfloat", 3.5)],
                        ],
                    ),
                )
            ),
            query_step(
                table_t_names(
                    "many",
                    where=(
                        "bin",
                        "and",
                        ("bin", "greater_than_equal_to", field_reference("t", "n"), parameter("p2", "i32")),
                        ("bin", "less_than_equal_to", field_reference("t", "n"), parameter("p1", "i32")),
                    ),
                    order=[(field_reference("t", "name"), "asc")],
                ),
                [["a"]],
                p1=1,
                p2=0,
            ),
            query_step(
                table_t_names(
                    "many",
                    where=(
                        "bin",
                        "and",
                        equals(field_reference("t", "n"), parameter("p2", "i32")),
                        ("bin", "not_equals", field_reference("t", "name"), parameter("p1", "str")),
                    ),
                    order=[(field_reference("t", "name"), "asc")],
                ),
                [["c"]],
                p1="b",
                p2=2,
            ),
            query_step(
                insert(
                    "t",
                    [("name", string("a")), ("n", any_int(9)), ("f", ("anyfloat", 9.5))],
                    conflict=("do_nothing_on", ["name"]),
                )
            ),
            query_step(
                select("one", ("table", "t"), returns=[named("c", ("fn", "count", field_reference("t", "rowid")))]),
                [[3]],
            ),
            query_step(
                insert("u", [("uname", parameter("p1", "str")), ("t_id", parameter("p2", "i64", "opt"))]), p1="x", p2=1
            ),
            query_step(
                select(
                    "one", ("table", "t"), returns=[named("c", ("fn", "count_distinct", field_reference("t", "n")))]
                ),
                [[2]],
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
                                inner_select(
                                    ("table", "t"),
                                    returns=TABLE_T_NAME,
                                    where=equals(field_reference("t", "n"), any_int(99)),
                                ),
                            ),
                        )
                    ],
                ),
                [[None]],
            ),
            query_step(
                select(
                    "many",
                    ("table", "t"),
                    returns=[named("h", field_reference("t", "name"))],
                    junctions=[
                        ("union", inner_select(("table", "u"), returns=[named("h", field_reference("u", "uname"))]))
                    ],
                    order=[(field_reference("", "h"), "desc")],
                    limit=any_int(2),
                ),
                [["x"], ["c"]],
            ),
            # `select *` of the join: the fields of each table, by id.
            query_step(
                select(
                    "many",
                    ("table", "t"),
                    returns=[returned_field("t", column) for column in ["f", "n", "name", "rowid", "x"]]
                    + [returned_field("u", column) for column in ["t_id", "uname"]],
                    joins=[
                        (
                            "inner",
                            ("table", "u"),
                            None,
                            equals(field_reference("u", "t_id"), field_reference("t", "rowid")),
                        )
                    ],
                ),
                [[1.5, 1, "a", 1, None, 1, "x"]],
            ),
            # `in ($1)` with an array parameter
            query_step(
                table_t_names(
                    "many",
                    where=("bin", "in", field_reference("t", "n"), ("array", [parameter("p1", "i32", "arr")])),
                    order=[(field_reference("t", "name"), "asc")],
                ),
                [["b"], ["c"]],
                p1=("array", [2, 3]),
            ),
            query_step(
                table_t_names(
                    "many",
                    where=("bin", "in", field_reference("t", "name"), ("array", [parameter("p1", "str", "arr")])),
                    order=[(field_reference("t", "name"), "asc")],
                ),
                [["a"], ["c"]],
                p1=("array", ["a", "c"]),
            ),
            query_step(
                select(
                    "many",
                    ("table", "t"),
                    alias="a",
                    returns=[named("an", field_reference("a", "name"))],
                    joins=[
                        (
                            "inner",
                            ("table", "t"),
                            "b",
                            (
                                "bin",
                                "and",
                                equals(field_reference("a", "n"), field_reference("b", "n")),
                                ("bin", "not_equals", field_reference("a", "rowid"), field_reference("b", "rowid")),
                            ),
                        )
                    ],
                ),
                2,
            ),
            query_step(
                select(
                    "many",
                    ("subsel", inner_select(("table", "t"), returns=TABLE_T_NAME)),
                    alias="s",
                    returns=[named("nm", field_reference("s", "name"))],
                    order=[(field_reference("", "nm"), "asc")],
                ),
                3,
            ),
            query_step(
                select(
                    "many",
                    ("table_id", "c"),
                    returns=[("expr", field_reference("c", "n"))],
                    **{
                        "with": (
                            True,
                            [
                                (
                                    "c",
                                    [("n", None)],
                                    inner_select(
                                        ("empty",),
                                        returns=[("expr", any_int(1))],
                                        junctions=[
                                            (
                                                "union_all",
                                                inner_select(
                                                    ("table_id", "c"),
                                                    returns=[
                                                        ("expr", ("bin", "plus", field_reference("c", "n"), any_int(1)))
                                                    ],
                                                    where=("bin", "less_than", field_reference("c", "n"), any_int(3)),
                                                ),
                                            )
                                        ],
                                    ),
                                    [],
                                )
                            ],
                        )
                    },
                ),
                [[1], [2], [3]],
            ),
            query_step(
                select(
                    "many",
                    ("table_id", "c"),
                    returns=[("expr", field_reference("c", "name"))],
                    order=[(field_reference("c", "name"), "asc")],
                    **{
                        "with": (
                            False,
                            [("c", [("name", None)], inner_select(("table", "t"), returns=TABLE_T_NAME), [])],
                        )
                    },
                ),
                3,
            ),
            query_step(
                select(
                    "many",
                    ("table", "t"),
                    returns=[
                        named("v", ("fn", "coalesce", [field_reference("t", "x"), any_int(0)])),
                        named("s", ("cast", field_reference("t", "n"), ("str",))),
                        named("up", ("fn", "str_to_str", "upper", field_reference("t", "name"))),
                        named("l", ("fn", "length", field_reference("t", "name"))),
                        named("a", ("fn", "abs", ("bin", "multiply", field_reference("t", "f"), any_int(2)))),
                    ],
                    where=(
                        "bin",
                        "and",
                        ("bin", "greater_than", field_reference("t", "f"), ("anyfloat", 1.5)),
                        ("bin", "less_than", field_reference("t", "f"), any_int(10)),
                    ),
                    order=[(field_reference("t", "name"), "asc")],
                ),
                [[0, "2", "B", 1, 5.0], [0, "2", "C", 1, 7.0]],
            ),
            query_step(
                table_t_names(
                    "many",
                    order=[
                        (("fn", "nullif", field_reference("t", "n"), any_int(2)), "asc_nulls_last"),
                        (field_reference("t", "name"), "asc"),
                    ],
                ),
                [["a"], ["b"], ["c"]],
            ),
            query_step(
                table_t_names(
                    "many",
                    order=[
                        (("fn", "nullif", field_reference("t", "n"), any_int(2)), "desc_nulls_first"),
                        (field_reference("t", "name"), "asc"),
                    ],
                ),
                [["b"], ["c"], ["a"]],
            ),
            query_step(
                select(
                    "one",
                    ("table", "t"),
                    returns=[
                        named(
                            "g",
                            (
                                "agg",
                                (
                                    "fn",
                                    "fixed",
                                    "group_concat",
                                    [field_reference("t", "name"), string(",")],
                                    "str",
                                    "always",
                                ),
                                None,
                                [(field_reference("t", "name"), "desc")],
                            ),
                        )
                    ],
                ),
                [["c,b,a"]],
            ),
            query_step(
                table_t_names(
                    "many",
                    where=("bin", "glob", field_reference("t", "name"), string("[ab]")),
                    order=[(field_reference("t", "name"), "asc")],
                ),
                [["a"], ["b"]],
            ),
        ],
    },
]


def file_of(name):
    """The module file of the case `name`."""
    return "good-ormning-sqlite-db-" + name.replace("_", "-") + ".atz"


def registry_entries():
    """The registry entries of the cases' modules (registry.py)."""
    return [(file_of(case["name"]), "sqlite_db_test", (case["name"],)) for case in CASES]
