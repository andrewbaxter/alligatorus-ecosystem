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

from .sqlite_spec import sel


def p(name, prim, *mods):
    return ("param", name, (prim,) + mods)


def f(table, field):
    """A field reference as the crate's query macro makes it (`"table"."field"`, table "" for a bare `"field"`)."""
    return ("fref", table, field)


def ai(n):
    return ("anyint", n)


def s(text):
    return ("str", text)


def nm(name, x):
    return ("named", name, x)


def rf(table, field):
    """`"table"."field" as "field"`."""
    return nm(field, f(table, field))


def eq(a, b):
    return ("bin", "equals", a, b)


def select(rc, source, **clauses):
    return ("select", source, clauses, rc)


def insert(table, values, rc="none", **clauses):
    return ("insert", table, values, clauses, rc)


def update(table, values, rc="none", **clauses):
    return ("update", table, values, clauses, rc)


def delete(table, rc="none", **clauses):
    return ("delete", table, clauses, rc)


def get(rc, table, *fields, **clauses):
    """`select "table"."field" as "field", ... from "table"`."""
    return select(rc, ("table", table), returns=[rf(table, x) for x in fields], **clauses)


def q(query, expect=None, version=1, **params):
    return ("query", version, query, params, expect)


def table(name, *fields):
    """A table and its fields `(name, type)`."""
    return [("table", name)] + [("field", name, fn, ft) for fn, ft in fields]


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
DATE_S = -1012521600
DATE_MS = "1937-12-01 00:00:00.000"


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
        (v, table("bananana", ("hizat", ("str",))) + table("migrate_remove_table_two", ("two", ("i32",))))
        for v in [0, 1]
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
                ("custom", cid, cname, base)
                for cid, cname, base in [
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
            + table("bananna", *[("x_" + str(i), ("ct:" + c,)) for i, c in enumerate(CUSTOM_FIELDS)]),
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

COUNT = nm("x", ("fn", "count", ("i32", 1)))  # `count(*) as "x"`
TUPLES = [[s("a"), ai(1)], [s("b"), ai(2)], [s("c"), ai(3)]]


def count(rc, table, where):
    """`select count(*) as "x" from "table" where ...`."""
    return select(rc, ("table", table), returns=[COUNT], where=where)


GENRE = ["date", "genre", "secondary", "sort", "rank", "track"]
GENRE_TYPES = {"genre": "str", "secondary": "str", "track": "str"}


def pairs(*rows):
    """Inserts of `(hizat, hizat2)` params into `bannanana`."""
    return [
        q(insert("bannanana", [("hizat", p("p1", "i32")), ("hizat2", p("p2", "i32"))]), p1=a, p2=b) for a, b in rows
    ]


def join_case(name, join_type, b_rows, two_rows, expect):
    """A select_join case: `b` and `select_join_two` rows (inserted in the migrate callback), then `b` joined to
    `select_join_two` on `hizat`."""
    on = None if join_type == "cross" else eq(("paren", f("b", "hizat")), f("select_join_two", "hizat"))
    return {
        "name": name,
        "versions": SCHEMAS["select_join"],
        "steps": [("migrate", 1)]
        + [q(insert("b", [("hizat", s(h)), ("three", ai(t))])) for h, t in b_rows]
        + [q(insert("select_join_two", [("hizat", s(h)), ("two", s(t))])) for h, t in two_rows]
        + [
            q(
                select(
                    "one" if join_type == "left" else "many",
                    ("table", "b"),
                    returns=[rf("b", "three"), rf("select_join_two", "two")],
                    joins=[(join_type, ("table", "select_join_two"), None, on)],
                ),
                expect,
            )
        ],
    }


T_NAME = [("expr", f("t", "name"))]  # `select "t"."name"`


def t_names(rc, **clauses):
    """`select "t"."name" from "t" ...`."""
    return select(rc, ("table", "t"), returns=T_NAME, **clauses)


TRIPLE = ["subject", "predicate", "object", "commit_"]
CASES = [
    {
        "name": "base_insert",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            q(insert("bannanana", [("hizat", p("p1", "str"))]), p1="soy"),
            q(get("one", "bannanana", "hizat"), [["soy"]]),
        ],
    },
    {"name": "constraint", "versions": SCHEMAS["base_insert"], "steps": [("migrate", 1)]},
    {
        "name": "delete",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            q(insert("b", [("hizat", s("seeon"))])),
            q(get("maybe_one", "b", "hizat"), [["seeon"]]),
            q(delete("b")),
            q(get("maybe_one", "b", "hizat"), []),
        ],
    },
    {
        "name": "delete_cte_macro",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            q(insert("b", [("hizat", s("seeon"))])),
            q(
                delete(
                    "b",
                    where=(
                        "exists",
                        sel(
                            ("table_id", "hibbo"),
                            returns=[rf("hibbo", "zathi")],
                            where=eq(f("hibbo", "zathi"), f("b", "hizat")),
                        ),
                    ),
                    **{
                        "with": (
                            False,
                            [
                                (
                                    "hibbo",
                                    [("zathi", None)],
                                    sel(("table", "b"), returns=[nm("zathi", f("b", "hizat"))]),
                                    [],
                                )
                            ],
                        )
                    },
                )
            ),
            q(get("maybe_one", "b", "hizat"), []),
        ],
    },
    {
        "name": "delete_returning",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            q(insert("b", [("hizat", s("seeon"))])),
            q(get("maybe_one", "b", "hizat"), 1),
            q(delete("b", where=eq(f("b", "hizat"), p("p1", "str"))), p1="seeon"),
            q(get("maybe_one", "b", "hizat"), 0),
        ],
    },
    {
        "name": "delete_where",
        "versions": one(*table("ba", ("hizat", ("str",)))),
        "steps": [
            ("migrate", 1),
            q(insert("ba", [("hizat", s("seeon"))])),
            q(delete("ba", where=eq(f("ba", "hizat"), p("p1", "str"))), p1="nozo"),
            q(get("maybe_one", "ba", "hizat"), [["seeon"]]),
            q(delete("ba", where=eq(f("ba", "hizat"), p("p1", "str"))), p1="seeon"),
            q(get("maybe_one", "ba", "hizat"), []),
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
            q(insert("default_table", [("id", ai(1))])),
            q(insert("default_table", [("id", ai(2))]), version=0),
        ],
    },
    {
        "name": "good_query_combinations_custom",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            q(insert("bannanana", [("hizat", s("test"))])),
            q(insert("bannanana", [("hizat", s("test2"))])),
        ],
    },
    {
        "name": "hello_world",
        "versions": SCHEMAS["hello_world"],
        "steps": [
            ("migrate", 1),
            q(
                insert("hello_world_users", [("name", p("p1", "str")), ("points", p("p2", "i64"))]),
                p1="rust human",
                p2=0,
            ),
            q(get("many", "hello_world_users", "rowid"), [[1]]),
            q(
                get(
                    "one",
                    "hello_world_users",
                    "name",
                    "points",
                    where=eq(f("hello_world_users", "rowid"), p("p1", "i64")),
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
            q(insert("bananna", [("hizat", p("p1", "i32"))]), p1=47),
            q(
                get(
                    "one",
                    "bananna",
                    "hizat",
                    where=("bin", "and", eq(f("bananna", "hizat"), p("p1", "i32")), p("p2", "bool")),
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
                q(insert("bananna", [("hizat", p("p1", "i32"))]), p1=22),
                q(get("one", "bananna", "hizat", where=eq(f("bananna", "hizat"), p("p1", "i32"))), [[22]], p1=22),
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
            q(insert("bananna", [("hizat", p("p1", "i32"))]), p1=2147483647),
            q(get("one", "bananna", "hizat"), [[2147483647]]),
        ],
    },
    {
        "name": "insert_on_conflict_do_nothing",
        "versions": SCHEMAS["insert_on_conflict_do_nothing"],
        "steps": [
            ("migrate", 1),
            *[
                q(
                    insert(
                        "bannanana",
                        [("hizat", p("p1", "str"))],
                        "maybe_one",
                        conflict=("do_nothing",),
                        returns=[nm("one", ai(1))],
                    ),
                    n,
                    p1="soy",
                )
                for n in [1, 0]
            ],
        ],
    },
    {
        "name": "insert_on_conflict_update",
        "versions": SCHEMAS["insert_on_conflict_update"],
        "steps": [("migrate", 1)]
        + [
            q(
                insert(
                    "bannanana",
                    [("hizat", p("p1", "str")), ("two", p("p2", "i32"))],
                    "one",
                    conflict=("do_update", ["hizat"], [("two", ("bin", "plus", f("bannanana", "two"), ai(1)))]),
                    returns=[rf("bannanana", "two")],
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
            q(
                insert(
                    "triple_snapshot",
                    [(c, p("p" + str(i + 1), "i64" if c == "commit_" else "str")) for i, c in enumerate(TRIPLE)],
                    conflict=("do_update", ["subject", "predicate", "object"], [("commit_", f("excluded", "commit_"))]),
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
            q(
                insert(
                    "triple",
                    [],
                    rows=(
                        TRIPLE + ["exists"],
                        [
                            [s("s1"), s("p1"), s("o1"), ai(1), ("bool", True)],
                            [s("s1"), s("p1"), s("o1"), ai(2), ("bool", False)],
                            [s("s2"), s("p2"), s("o2"), ai(1), ("bool", True)],
                        ],
                    ),
                )
            ),
            q(
                insert(
                    "subjobj",
                    [],
                    conflict=("or_ignore",),
                    select=(
                        ["value"],
                        sel(
                            ("table", "triple"),
                            returns=[("expr", f("", "subject"))],
                            junctions=[("union", sel(("table", "triple"), returns=[("expr", f("", "object"))]))],
                        ),
                    ),
                )
            ),
            q(
                insert(
                    "predicate",
                    [],
                    conflict=("or_ignore",),
                    select=(["value"], sel(("table", "triple"), returns=[("expr", f("", "predicate"))])),
                )
            ),
            q(
                insert(
                    "triple2",
                    [],
                    select=(
                        TRIPLE + ["exists"],
                        sel(("table", "triple"), returns=[("expr", f("", c)) for c in TRIPLE + ["exists"]]),
                    ),
                )
            ),
            q(
                insert(
                    "triple_snapshot",
                    [],
                    select=(
                        TRIPLE,
                        sel(
                            ("table", "triple"),
                            alias="t1",
                            returns=[("expr", f("", c)) for c in TRIPLE],
                            where=(
                                "paren",
                                (
                                    "bin",
                                    "and",
                                    eq(
                                        f("", "commit_"),
                                        (
                                            "subsel",
                                            sel(
                                                ("table", "triple"),
                                                alias="t2",
                                                returns=[("expr", ("fn", "max", f("", "commit_")))],
                                                where=(
                                                    "paren",
                                                    (
                                                        "bin",
                                                        "and",
                                                        (
                                                            "bin",
                                                            "and",
                                                            eq(f("t1", "subject"), f("t2", "subject")),
                                                            eq(f("t1", "predicate"), f("t2", "predicate")),
                                                        ),
                                                        eq(f("t1", "object"), f("t2", "object")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    eq(f("", "exists"), ("bool", True)),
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
            q(insert("bannna", [("hizat", s("nizoot"))]), version=0),
            ("migrate", 1),
            q(get("maybe_one", "bannna", "hizat", "zomzom", "zamzam", "zemzem"), [["nizoot", 1, 7, 5]]),
            q(update("bannna", [("zamzam", ("prefix", "minus", ai(9))), ("zemzem", ("paren", ai(4)))])),
            q(
                insert(
                    "bannna",
                    [
                        ("hizat", s("b")),
                        ("zomzom", ("bool", False)),
                        ("zamzam", ("prefix", "minus", ai(1))),
                        ("zemzem", ai(2)),
                    ],
                )
            ),
            q(
                get("many", "bannna", "hizat", "zamzam", "zemzem", order=[(f("bannna", "hizat"), "asc")]),
                [["b", -1, 2], ["nizoot", -9, 4]],
            ),
        ],
    },
    {
        "name": "migrate_add_table",
        "versions": SCHEMAS["migrate_add_table"],
        "steps": [("migrate", 1), q(insert("migrate_add_table_two", [("two", p("p1", "i32"))]), p1=23)],
    },
    {
        "name": "migrate_pre_migration",
        "versions": SCHEMAS["migrate_pre_migration"],
        "steps": [
            ("migrate", 0),
            q(insert("migrate_pre_migration_v0_two", [("two", ai(7))]), version=0),
            ("migrate", 1),
        ],
    },
    {
        "name": "migrate_remove_field",
        "versions": SCHEMAS["migrate_remove_field"],
        "steps": [("migrate", 1), q(insert("bnanaa", [("hizat", p("p1", "str"))]), p1="yordol")],
    },
    {"name": "migrate_remove_table", "versions": SCHEMAS["migrate_remove_table"], "steps": [("migrate", 1)]},
    {
        "name": "migrate_indices",
        "versions": SCHEMAS["migrate_indices"],
        "steps": [
            ("migrate", 2),
            q(insert("banana", [("hizat2", s("a"))]), version=2),
            q(insert("banana", [("hizat2", s("a"))]), "fail", version=2),
        ],
    },
    {
        "name": "migrate_rebuild_table",
        "versions": SCHEMAS["migrate_rebuild_table"],
        "steps": [
            ("migrate", 0),
            q(insert("bananna", [("hizat", s("a")), ("zomzom", ai(1))]), version=0),
            ("migrate", 1),
            q(
                insert(
                    "bananna_new",
                    [],
                    select=(
                        ["hizat", "zomzom"],
                        sel(
                            ("table", "bananna"),
                            returns=[("expr", f("bananna", "hizat")), ("expr", f("bananna", "zomzom"))],
                        ),
                    ),
                )
            ),
            ("migrate", 2),
            q(get("many", "bananna", "hizat", "zomzom"), [["a", 1]], version=2),
            q(insert("bananna", [("hizat", s("b")), ("zomzom", ai(1))]), "fail", version=2),
        ],
    },
    {
        "name": "migrate_rename_field",
        "versions": SCHEMAS["migrate_rename_field"],
        "steps": [("migrate", 1), q(insert("bannna", [("hizat", s("nizoot"))]))],
    },
    {
        "name": "migrate_rename_table",
        "versions": SCHEMAS["migrate_rename_table"],
        "steps": [
            ("migrate", 0),
            q(insert("migrate_rename_table_bnanana", [("hizat", s("survives"))]), version=0),
            ("migrate", 1),
            q(get("maybe_one", "bana", "hizat"), [["survives"]]),
        ],
    },
    {
        "name": "nested_paren",
        "versions": SCHEMAS["nested_paren"],
        "steps": [("migrate", 1)]
        + [
            q(
                insert("t", [("val", p("p1", "i32")), ("a", p("p2", "bool")), ("b", p("p3", "bool"))]),
                p1=val,
                p2=a,
                p3=b,
            )
            for val, a, b in [(1, False, True), (2, True, False), (3, False, False)]
        ]
        + [
            q(
                get(
                    "many",
                    "t",
                    "val",
                    where=(
                        "bin",
                        "and",
                        ("bin", "greater_than", f("t", "val"), p("p1", "i32")),
                        ("paren", ("bin", "or", f("t", "a"), f("t", "b"))),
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
            q(
                insert(
                    "bananna", [("x_" + str(i), p("p" + str(i + 1), "ct:" + c)) for i, c in enumerate(CUSTOM_FIELDS)]
                ),
                **{"p" + str(i + 1): v for i, v in enumerate(CUSTOM_VALUES)},
            ),
            q(
                get("one", "bananna", *["x_" + str(i) for i in range(len(CUSTOM_FIELDS))]),
                [[1 if v is True else v for v in CUSTOM_VALUES]],
            ),
        ],
    },
    {
        "name": "param_opt_custom",
        "versions": SCHEMAS["param_opt_custom"],
        "steps": [
            ("migrate", 1),
            q(insert("bananna", [("hizat", p("p1", "ct:my_string", "opt"))]), p1="higgins"),
            q(get("one", "bananna", "hizat"), [["higgins"]]),
        ],
    },
    {
        "name": "param_arr_i32",
        "versions": bananna("i32"),
        "steps": [
            ("migrate", 1),
            q(insert("bananna", [("hizat", p("p1", "i32"))]), p1=7),
            q(
                get(
                    "many",
                    "bananna",
                    "hizat",
                    where=(
                        "bin",
                        "in",
                        f("bananna", "hizat"),
                        ("subsel", sel(("grarray", "p1", ("i32", "arr")), returns=[("expr", f("", "value"))])),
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
                q(insert("bananna", [("hizat", p("p1", *type_))]), p1=value),
                q(get("one", "bananna", "hizat"), [[value]]),
            ],
        }
        for name, type_, value in [
            ("i32", ("i32",), 22),
            ("opt_i32", ("i32", "opt"), 47),
            ("opt_utctime_ms", ("utctime_ms", "opt"), DATE_MS),
            ("opt_utctime_s", ("utctime_s", "opt"), DATE_S),
            ("utctime_ms", ("utctime_ms",), DATE_MS),
            ("utctime_s", ("utctime_s",), DATE_S),
        ]
    ],
    *[
        {
            "name": "param_" + name + "_null",
            "versions": bananna(*type_),
            "steps": [
                ("migrate", 1),
                q(insert("bananna", [("hizat", ("null", "any_null"))])),
                q(get("one", "bananna", "hizat"), [[None]]),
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
            q(insert("bannanana", [("hizat", s("a")), ("hizat2", ai(5))])),
            q(count("one", "bannanana", ("between", f("", "hizat2"), False, ai(1), ai(10))), [[1]]),
        ],
    },
    {
        "name": "query_case",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            q(insert("bannanana", [("hizat", s("a")), ("hizat2", ai(5))])),
            q(
                select(
                    "one",
                    ("table", "bannanana"),
                    returns=[
                        nm(
                            "res",
                            (
                                "case",
                                None,
                                [(("bin", "greater_than", f("", "hizat2"), ai(0)), s("positive"))],
                                s("non-positive"),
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
            q(insert("bananna", [("hizat", s("abc"))])),
            q(
                select(
                    "one",
                    ("table", "bananna"),
                    returns=[nm("x", f("", "hizat"))],
                    where=eq(("collate", f("", "hizat"), "nocase"), s("ABC")),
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
            q(insert("b", [("hizat", s("seeon"))])),
            q(insert("snap", [("hizat", s("seeon"))])),
            q(
                delete(
                    "b",
                    where=(
                        "exists",
                        sel(
                            ("table", "snap"), returns=[("expr", ai(1))], where=eq(f("b", "hizat"), f("snap", "hizat"))
                        ),
                    ),
                )
            ),
            q(get("maybe_one", "b", "hizat"), []),
        ],
    },
    {
        "name": "query_cte_subquery",
        "versions": SCHEMAS["str"],
        "steps": [
            ("migrate", 1),
            q(insert("bananna", [("hizat", s("a"))])),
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
                                    ("table_id", "t"),
                                    returns=[("expr", f("", "v"))],
                                    **{
                                        "with": (
                                            False,
                                            [("t", [("v", None)], sel(("empty",), returns=[nm("v", ai(1))]), [])],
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
            q(insert("bananna", [("hizat", p("p1", "str")), ("two", p("p2", "i32"))]), p1=hizat, p2=two)
            for hizat, two in [("a", 10), ("b", 20)]
        ]
        + [
            q(
                select(
                    "one",
                    ("table", "bananna"),
                    returns=[nm("x", ("agg", ("fn", "sum", f("", "two")), eq(f("", "hizat"), s("a")), []))],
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
            q(insert("bananna", [("hizat", s("hello"))])),
            q(insert("bananna", [("hizat", s("world"))])),
            q(count("one", "bananna", ("bin", "glob", f("", "hizat"), s("hel*"))), [[1]]),
        ],
    },
    {
        "name": "query_having",
        "versions": SCHEMAS["str_two"],
        "steps": [
            ("migrate", 1),
            q(insert("bananna", [("hizat", s("a")), ("two", ai(10))])),
            q(insert("bananna", [("hizat", s("b")), ("two", ai(20))])),
            q(
                select(
                    "many",
                    ("table", "bananna"),
                    returns=[nm("x", f("", "hizat"))],
                    group=[f("", "hizat")],
                    having=("bin", "greater_than", ("fn", "sum", f("", "two")), ai(15)),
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
            q(insert("bananna", [("hizat", s("hello"))])),
            q(
                select(
                    "one",
                    ("table", "bananna"),
                    hint=("indexed_by", "bananna_hizat"),
                    returns=[("expr", f("", "hizat"))],
                    where=eq(f("", "hizat"), s("hello")),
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
            q(insert("bananna", [("hizat", ("null", "any_null"))])),
            q(count("one", "bananna", ("bin", "is_distinct_from", f("", "hizat"), s("abc"))), [[1]]),
            q(count("one", "bananna", ("bin", "is_not_distinct_from", f("", "hizat"), ("null", "any_null"))), [[1]]),
        ],
    },
    {
        "name": "query_like_escape",
        "versions": SCHEMAS["str"],
        "steps": [
            ("migrate", 1),
            q(insert("bananna", [("hizat", s("a%b"))])),
            q(count("one", "bananna", ("like", f("", "hizat"), s("a!%b"), s("!"), False)), [[1]]),
        ],
    },
    {
        "name": "query_tuple_cmp",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            q(insert("bannanana", [], rows=(["hizat", "hizat2"], TUPLES))),
            q(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[("expr", f("", "hizat"))],
                    where=(
                        "bin",
                        "less_than",
                        ("array", [f("", "hizat"), f("", "hizat2")]),
                        ("array", [s("b"), ai(3)]),
                    ),
                    order=[(f("", "hizat"), "asc")],
                ),
                [["a"], ["b"]],
            ),
            q(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[("expr", f("", "hizat"))],
                    where=eq(("array", [f("", "hizat"), f("", "hizat2")]), ("array", [s("b"), ai(2)])),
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
            q(insert("bannanana", [], rows=(["hizat", "hizat2"], TUPLES))),
            q(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[("expr", f("", "hizat"))],
                    where=(
                        "bin",
                        "in",
                        ("array", [f("", "hizat"), f("", "hizat2")]),
                        ("array", [("array", [s("a"), ai(1)]), ("array", [s("c"), ai(3)])]),
                    ),
                    order=[(f("", "hizat"), "asc")],
                ),
                [["a"], ["c"]],
            ),
        ],
    },
    {
        "name": "query_window_frame",
        "versions": SCHEMAS["str_two"],
        "steps": [("migrate", 1)]
        + [q(insert("bananna", [("hizat", s("key")), ("two", p("p1", "i32"))]), p1=i) for i in [1, 2, 3]]
        + [
            q(
                select(
                    "many",
                    ("table", "bananna"),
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
                [[1], [3], [6]],
            )
        ],
    },
    {
        "name": "repeated_param",
        "versions": SCHEMAS["repeated_param"],
        "steps": [("migrate", 1)]
        + [
            q(
                insert(
                    "genrerank",
                    [(c, p("repdate" if c == "date" else c, GENRE_TYPES.get(c, "i32"))) for c in GENRE],
                    conflict=(
                        "do_update",
                        ["genre", "secondary", "sort", "track"],
                        [("date", p("repdate", "i32")), ("rank", p("rank", "i32"))],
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
        + [q(get("one", "genrerank", "date"), [[20260502]]), q(get("one", "genrerank", "rank"), [[5]])],
    },
    {
        "name": "returning_wildcard",
        "versions": SCHEMAS["base_insert"],
        "steps": [
            ("migrate", 1),
            # `returning *`: the macro expands it to the table's fields, by id.
            q(
                insert(
                    "bannanana",
                    [("hizat", s("hi"))],
                    "one",
                    returns=[rf("bannanana", "hizat"), rf("bannanana", "hizat2")],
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
            q(
                select(
                    "many",
                    ("table_id", "hibbo"),
                    returns=[rf("hibbo", "zathi")],
                    **{
                        "with": (
                            False,
                            [
                                (
                                    "hibbo",
                                    [("zathi", None)],
                                    sel(("table", "bannanana"), returns=[rf("bannanana", "hizat2")]),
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
            q(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[nm("hizat2", ("fn", "sum", f("bannanana", "hizat2")))],
                    group=[f("bannanana", "hizat")],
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
            q(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[rf("bannanana", "hizat")],
                    junctions=[("union", sel(("table", "bannanana"), returns=[rf("bannanana", "hizat2")]))],
                ),
                [[1], [2], [3], [7]],
            )
        ],
    },
    {
        "name": "select_limit",
        "versions": SCHEMAS["bannanana_str"],
        "steps": [("migrate", 1)]
        + [q(insert("bannanana", [("hizat", p("p1", "str"))]), p1="soy")] * 3
        + [q(get("many", "bannanana", "hizat", limit=ai(2)), 2)],
    },
    {
        "name": "select_nested_join",
        "versions": SCHEMAS["select_nested_join"],
        "steps": [
            ("migrate", 1),
            q(insert("nj_a", [("id", s("a1")), ("val", ai(10))])),
            q(insert("nj_b", [("id", s("b1")), ("a_id", s("a1"))])),
            q(insert("nj_c", [("b_id", s("b1")), ("label", s("hello"))])),
            q(
                select(
                    "one",
                    ("table", "nj_a"),
                    returns=[rf("nj_a", "val"), rf("nj_c", "label")],
                    joins=[
                        (
                            "left",
                            (
                                "nested",
                                ("table", "nj_b"),
                                None,
                                [("inner", ("table", "nj_c"), None, eq(f("nj_b", "id"), f("nj_c", "b_id")))],
                            ),
                            None,
                            eq(f("nj_a", "id"), f("nj_b", "a_id")),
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
                want,
                p1=off,
            )
            for off, want in [(2, [[2], [3]]), (4, [[4]])]
        ],
    },
    {
        "name": "select_order",
        "versions": SCHEMAS["bannanana_i32"],
        "steps": [("migrate", 1)]
        + [q(insert("bannanana", [("hizat", p("p1", "i32"))]), p1=v) for v in [0, 12, 9]]
        + [q(get("many", "bannanana", "hizat", order=[(f("bannanana", "hizat"), "asc")]), [[0], [9], [12]])],
    },
    {
        "name": "select_window",
        "versions": SCHEMAS["i32_pair"],
        "steps": [("migrate", 1)]
        + pairs((1, 7), (1, 99), (2, 3), (2, 10))
        + [
            q(
                select(
                    "many",
                    ("table", "bannanana"),
                    returns=[
                        nm(
                            "hizat2",
                            ("window", ("fn", "sum", f("bannanana", "hizat2")), [f("bannanana", "hizat")], [], None),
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
            q(insert("bananna", [("hizat", s("yog"))])),
            q(get("one", "bananna", "hizat"), [["yog"]]),
            q(update("bananna", [("hizat", s("tep"))])),
            q(get("one", "bananna", "hizat"), [["tep"]]),
        ],
    },
    {
        "name": "update_returning",
        "versions": SCHEMAS["delete"],
        "steps": [
            ("migrate", 1),
            q(insert("b", [("hizat", s("yog"))])),
            q(update("b", [("hizat", s("tep"))], "maybe_one", returns=[rf("b", "hizat")]), [["tep"]]),
        ],
    },
    {
        "name": "update_where",
        "versions": one(*table("ban", ("hizat", ("str",)))),
        "steps": [
            ("migrate", 1),
            q(insert("ban", [("hizat", s("yog"))])),
            q(get("one", "ban", "hizat"), [["yog"]]),
        ]
        + [
            step
            for where, want in [("yog2", "yog"), ("yog", "tep")]
            for step in [
                q(
                    update("ban", [("hizat", p("p1", "str"))], where=eq(f("ban", "hizat"), p("p2", "str"))),
                    p1="tep",
                    p2=where,
                ),
                q(get("one", "ban", "hizat"), [[want]]),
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
            q(
                insert(
                    "t",
                    [],
                    rows=(
                        ["name", "n", "f"],
                        [
                            [s("a"), ai(1), ("anyfloat", 1.5)],
                            [s("b"), ai(2), ("anyfloat", 2.5)],
                            [s("c"), ai(2), ("anyfloat", 3.5)],
                        ],
                    ),
                )
            ),
            q(
                t_names(
                    "many",
                    where=(
                        "bin",
                        "and",
                        ("bin", "greater_than_equal_to", f("t", "n"), p("p2", "i32")),
                        ("bin", "less_than_equal_to", f("t", "n"), p("p1", "i32")),
                    ),
                    order=[(f("t", "name"), "asc")],
                ),
                [["a"]],
                p1=1,
                p2=0,
            ),
            q(
                t_names(
                    "many",
                    where=(
                        "bin",
                        "and",
                        eq(f("t", "n"), p("p2", "i32")),
                        ("bin", "not_equals", f("t", "name"), p("p1", "str")),
                    ),
                    order=[(f("t", "name"), "asc")],
                ),
                [["c"]],
                p1="b",
                p2=2,
            ),
            q(
                insert(
                    "t",
                    [("name", s("a")), ("n", ai(9)), ("f", ("anyfloat", 9.5))],
                    conflict=("do_nothing_on", ["name"]),
                )
            ),
            q(select("one", ("table", "t"), returns=[nm("c", ("fn", "count", f("t", "rowid")))]), [[3]]),
            q(insert("u", [("uname", p("p1", "str")), ("t_id", p("p2", "i64", "opt"))]), p1="x", p2=1),
            q(select("one", ("table", "t"), returns=[nm("c", ("fn", "count_distinct", f("t", "n")))]), [[2]]),
            q(
                select(
                    "one",
                    ("empty",),
                    returns=[nm("x", ("subsel", sel(("table", "t"), returns=T_NAME, where=eq(f("t", "n"), ai(99)))))],
                ),
                [[None]],
            ),
            q(
                select(
                    "many",
                    ("table", "t"),
                    returns=[nm("h", f("t", "name"))],
                    junctions=[("union", sel(("table", "u"), returns=[nm("h", f("u", "uname"))]))],
                    order=[(f("", "h"), "desc")],
                    limit=ai(2),
                ),
                [["x"], ["c"]],
            ),
            # `select *` of the join: the fields of each table, by id.
            q(
                select(
                    "many",
                    ("table", "t"),
                    returns=[rf("t", c) for c in ["f", "n", "name", "rowid", "x"]]
                    + [rf("u", c) for c in ["t_id", "uname"]],
                    joins=[("inner", ("table", "u"), None, eq(f("u", "t_id"), f("t", "rowid")))],
                ),
                [[1.5, 1, "a", 1, None, 1, "x"]],
            ),
            # `in ($1)` with an array parameter
            q(
                t_names(
                    "many",
                    where=("bin", "in", f("t", "n"), ("array", [p("p1", "i32", "arr")])),
                    order=[(f("t", "name"), "asc")],
                ),
                [["b"], ["c"]],
                p1=("array", [2, 3]),
            ),
            q(
                t_names(
                    "many",
                    where=("bin", "in", f("t", "name"), ("array", [p("p1", "str", "arr")])),
                    order=[(f("t", "name"), "asc")],
                ),
                [["a"], ["c"]],
                p1=("array", ["a", "c"]),
            ),
            q(
                select(
                    "many",
                    ("table", "t"),
                    alias="a",
                    returns=[nm("an", f("a", "name"))],
                    joins=[
                        (
                            "inner",
                            ("table", "t"),
                            "b",
                            (
                                "bin",
                                "and",
                                eq(f("a", "n"), f("b", "n")),
                                ("bin", "not_equals", f("a", "rowid"), f("b", "rowid")),
                            ),
                        )
                    ],
                ),
                2,
            ),
            q(
                select(
                    "many",
                    ("subsel", sel(("table", "t"), returns=T_NAME)),
                    alias="s",
                    returns=[nm("nm", f("s", "name"))],
                    order=[(f("", "nm"), "asc")],
                ),
                3,
            ),
            q(
                select(
                    "many",
                    ("table_id", "c"),
                    returns=[("expr", f("c", "n"))],
                    **{
                        "with": (
                            True,
                            [
                                (
                                    "c",
                                    [("n", None)],
                                    sel(
                                        ("empty",),
                                        returns=[("expr", ai(1))],
                                        junctions=[
                                            (
                                                "union_all",
                                                sel(
                                                    ("table_id", "c"),
                                                    returns=[("expr", ("bin", "plus", f("c", "n"), ai(1)))],
                                                    where=("bin", "less_than", f("c", "n"), ai(3)),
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
            q(
                select(
                    "many",
                    ("table_id", "c"),
                    returns=[("expr", f("c", "name"))],
                    order=[(f("c", "name"), "asc")],
                    **{"with": (False, [("c", [("name", None)], sel(("table", "t"), returns=T_NAME), [])])},
                ),
                3,
            ),
            q(
                select(
                    "many",
                    ("table", "t"),
                    returns=[
                        nm("v", ("fn", "coalesce", [f("t", "x"), ai(0)])),
                        nm("s", ("cast", f("t", "n"), ("str",))),
                        nm("up", ("fn", "str_to_str", "upper", f("t", "name"))),
                        nm("l", ("fn", "length", f("t", "name"))),
                        nm("a", ("fn", "abs", ("bin", "multiply", f("t", "f"), ai(2)))),
                    ],
                    where=(
                        "bin",
                        "and",
                        ("bin", "greater_than", f("t", "f"), ("anyfloat", 1.5)),
                        ("bin", "less_than", f("t", "f"), ai(10)),
                    ),
                    order=[(f("t", "name"), "asc")],
                ),
                [[0, "2", "B", 1, 5.0], [0, "2", "C", 1, 7.0]],
            ),
            q(
                t_names(
                    "many", order=[(("fn", "nullif", f("t", "n"), ai(2)), "asc_nulls_last"), (f("t", "name"), "asc")]
                ),
                [["a"], ["b"], ["c"]],
            ),
            q(
                t_names(
                    "many", order=[(("fn", "nullif", f("t", "n"), ai(2)), "desc_nulls_first"), (f("t", "name"), "asc")]
                ),
                [["b"], ["c"], ["a"]],
            ),
            q(
                select(
                    "one",
                    ("table", "t"),
                    returns=[
                        nm(
                            "g",
                            (
                                "agg",
                                ("fn", "fixed", "group_concat", [f("t", "name"), s(",")], "str", "always"),
                                None,
                                [(f("t", "name"), "desc")],
                            ),
                        )
                    ],
                ),
                [["c,b,a"]],
            ),
            q(
                t_names("many", where=("bin", "glob", f("t", "name"), s("[ab]")), order=[(f("t", "name"), "asc")]),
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
    return [(file_of(c["name"]), "sqlite_db_test", (c["name"],)) for c in CASES]
