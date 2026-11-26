"""Test cases for the good-ormning modules, written once and rendered twice: into the test modules (`<dialect>_test.py`,
logging what the port produces) and into a Rust program over the original crate (`oracle.py`, printing what the crate
produces: the `.expected` files of tests/ormning/).

A schema version is a list of ops:
- `("table", name)`, `("table", name, renamed_from)`
- `("field", table, name, type)`, type `(prim, mods...)` with mods `"opt"`, `("fill", expr)`, `("renamed", old)`
- `("rowid", table, sql_name or None)`
- `("index", table, name, [fields], unique, renamed_from or None)`
- `("pk", table, name, [fields], renamed_from or None)`
- `("fk", table, name, remote_table, [(local, remote)], renamed_from or None)`
A migration case is `(name, [version, ...])`: the versions are numbered from 0.

Expressions (`expr`): `("str", text)`, `("i32", n)`, `("i64", n)`, `("null", prim)`, ...
"""

from .spec_common import rename_versions

MIGRATIONS = [
    (
        "add_constraint_bad",
        [
            [("table", "bananna"), ("field", "bananna", "hizat", ("str",))],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("pk", "bananna", "hizat_pk", ["hizat"], None),
            ],
        ],
    ),
    (
        "change_constraint_bad",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["hizat"], None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["zomzom"], None),
            ],
        ],
    ),
    (
        "remove_constraint_bad",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("pk", "bananna", "hizat_pk", ["hizat"], None),
            ],
            [("table", "bananna"), ("field", "bananna", "hizat", ("str",))],
        ],
    ),
    (
        "rename_constraint_parts_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("pk", "bananna", "hizat_pk", ["hizat"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str",)),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None),
            ],
            [
                ("table", "banana", "bananna"),
                ("field", "banana", "hizat2", ("str", ("renamed", "hizat"))),
                ("pk", "banana", "hizat2_pk", ["hizat2"], "hizat_pk"),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str",)),
                ("fk", "peel", "peel_bananna", "banana", [("bananna_hizat", "hizat2")], None),
            ],
        ],
    ),
    (
        "rebuild_table_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["hizat"], None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["hizat"], None),
                ("table", "bananna_new"),
                ("field", "bananna_new", "hizat", ("str",)),
                ("field", "bananna_new", "zomzom", ("i32",)),
                ("pk", "bananna_new", "bananna_pk", ["zomzom"], None),
            ],
            [
                ("table", "bananna", "bananna_new"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["zomzom"], None),
            ],
        ],
    ),
    (
        "rename_index_parts_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("index", "bananna", "bananna_hizat", ["hizat"], False, None),
            ],
            [
                ("table", "banana", "bananna"),
                ("field", "banana", "hizat2", ("str", ("renamed", "hizat"))),
                ("index", "banana", "bananna_hizat", ["hizat2"], False, None),
            ],
            [
                ("table", "banana"),
                ("field", "banana", "hizat2", ("str",)),
                ("index", "banana", "banana_hizat2", ["hizat2"], False, "bananna_hizat"),
            ],
        ],
    ),
    (
        "change_index_unique_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("index", "bananna", "bananna_hizat", ["hizat"], False, None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("index", "bananna", "bananna_hizat", ["hizat"], True, None),
            ],
        ],
    ),
    ("rowid_alias_good", [[("table", "t"), ("rowid", "t", "id"), ("field", "t", "a", ("str",))]]),
    ("rowid_implicit_good", [[("table", "t"), ("rowid", "t", None), ("field", "t", "a", ("str",))]]),
    (
        "remove_and_change_field_good",
        [
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i32",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("str", ("fill", ("str", "x"))))],
            [("table", "t"), ("field", "t", "a", ("str",))],
        ],
    ),
    (
        "add_field_null_default_bad",
        [
            [("table", "t"), ("field", "t", "a", ("str",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i32", ("fill", ("null", "i32"))))],
        ],
    ),
    (
        "add_field_missing_default_bad",
        [
            [("table", "t"), ("field", "t", "a", ("str",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i32",))],
        ],
    ),
    (
        "add_field_opt_good",
        [
            [("table", "t"), ("field", "t", "a", ("str",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i64", "opt"))],
        ],
    ),
    (
        "add_field_serial_bad",
        [
            [("table", "bananna"), ("field", "bananna", "hizat", ("str",))],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("auto", ("fill", ("auto", 0)))),
            ],
        ],
    ),
    (
        "types_good",
        [
            [
                ("table", "t"),
                ("field", "t", "a", ("auto",)),
                ("field", "t", "b", ("bool",)),
                ("field", "t", "c", ("bytes", "opt")),
                ("field", "t", "d", ("f32",)),
                ("field", "t", "e", ("f64", "opt")),
                ("field", "t", "f", ("i16",)),
                ("field", "t", "g", ("i32",)),
                ("field", "t", "h", ("i64",)),
                ("field", "t", "i", ("str",)),
                ("field", "t", "j", ("u32",)),
                ("index", "t", "t_gh", ["g", "h"], True, None),
                ("pk", "t", "t_pk", ["a", "b"], None),
                ("table", "u"),
                ("field", "u", "x", ("i32",)),
                ("field", "u", "y", ("i64",)),
                ("fk", "u", "u_t", "t", [("x", "g"), ("y", "h")], None),
                ("index", "u", "u_x", ["x"], False, None),
            ],
            [
                ("table", "t"),
                ("field", "t", "a", ("auto",)),
                ("field", "t", "b", ("bool",)),
                ("field", "t", "c", ("bytes", "opt")),
                ("field", "t", "d", ("f32",)),
                ("field", "t", "e", ("f64", "opt")),
                ("field", "t", "f", ("i16",)),
                ("field", "t", "g", ("i32",)),
                ("field", "t", "h", ("i64",)),
                ("field", "t", "i", ("str",)),
                ("field", "t", "j", ("u32",)),
                ("field", "t", "k", ("str", ("fill", ("str", "it's")))),
                ("field", "t", "l", ("bytes", ("fill", ("bytes", [0, 15, 255])))),
                ("field", "t", "m", ("f64", ("fill", ("f64", 1.5)))),
                ("field", "t", "n", ("bool", ("fill", ("bool", True)))),
                ("field", "t", "o", ("i64", ("fill", ("i64", -3)))),
                ("index", "t", "t_gh", ["g", "h"], True, None),
                ("pk", "t", "t_pk", ["a", "b"], None),
            ],
        ],
    ),
    (
        "rename_chain_good",
        ("rename", False, False),
    ),
    (
        "rename_chain_reverse_good",
        ("rename", False, True),
    ),
    (
        "rename_swap_bad",
        ("rename", True, False),
    ),
    (
        "index_swap_good",
        [
            [
                ("table", "t"),
                ("field", "t", "a", ("i32",)),
                ("field", "t", "b", ("i32",)),
                ("index", "t", "i1", ["a"], False, None),
                ("index", "t", "i2", ["b"], False, None),
            ],
            [
                ("table", "t"),
                ("field", "t", "a", ("i32",)),
                ("field", "t", "b", ("i32",)),
                ("index", "t", "i1", ["b"], False, "i2"),
                ("index", "t", "i2", ["a"], False, "i1"),
            ],
        ],
    ),
    (
        "drop_table_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "x")], None),
            ],
            [("table", "a"), ("field", "a", "x", ("i32",))],
            [],
        ],
    ),
]


def migrations():
    """The migration cases with every version list expanded."""
    out = []
    for name, versions in MIGRATIONS:
        if isinstance(versions, tuple):
            versions = rename_versions(versions[1], versions[2])
        out.append((name, versions))
    return out


# ---- queries
#
# Expressions: ("field", table, field), ("fref", table_id, field_id), ("param", name, type), literals ("str", s),
# ("i16"|"i32"|"i64"|"u32"|"auto"|"anyint", n), ("f32"|"f64"|"anyfloat", x), ("bool", b), ("bytes", [..]),
# ("null", prim), ("bin", op, a, b), ("chain", op, [x...]), ("prefix", op, x), ("array", [x...]), ("paren", x),
# ("between", x, negated, low, high), ("like", x, pattern, escape or None, glob), ("case", operand or None,
# [(cond, res)...], else or None), ("cast", x, type), ("collate", x, name), ("exists", select), ("subsel", select),
# ("fn", name, x...) for the helper functions (`fn_<name>`), ("window", x, [partition...], [(x, order)...], frame or
# None) with frame (type, start, end or None, exclude or None) and bounds ("current_row",) / ("preceding", x) / ...
# Types: (prim, mods...) with "opt", "arr".
#
# Queries: ("select", source, clauses, res_count) with source ("table", t) | ("subsel", select) | ("empty",) |
# ("rarray", param_name, type) and an optional alias via clauses["alias"]; clauses keys: returns ([("field", t, f) |
# ("expr", x) | ("named", name, x)]), where, joins ([(type, source, alias, on)]), group, having, order ([(x, order)]),
# limit, offset, distinct, junctions ([(op, select)]), with ((recursive, [cte...])) where cte = (id, columns
# [(name, type or None)], body select, [(op, select)]).
# ("insert", t, values [(field, x)], clauses) with clauses returns, conflict ("do_nothing",) / ("do_update", [fields],
# [(field, x)]) / ("or_ignore",) ..., rows ([fields], [[x...]...]) replacing values, select ([fields], select).
# ("update", t, values, clauses) clauses where, returns, alias, from ([(source, alias)]).
# ("delete", t, clauses) clauses where, returns, alias.
# A select used as an expression or source is the 3-tuple ("select", source, clauses).

QUERY_VERSION = [
    ("table", "users"),
    ("rowid", "users", "id"),
    ("field", "users", "name", ("str",)),
    ("field", "users", "points", ("i64",)),
    ("field", "users", "nick", ("str", "opt")),
    ("field", "users", "score", ("f64",)),
    ("field", "users", "data", ("bytes", "opt")),
    ("table", "posts"),
    ("field", "posts", "author", ("i64",)),
    ("field", "posts", "title", ("str",)),
    ("field", "posts", "likes", ("i32", "opt")),
]

USERS_NAME = ("field", "users", "name")
USERS_POINTS = ("field", "users", "points")
USERS_ID = ("field", "users", "rowid")
USERS_NICK = ("field", "users", "nick")


def inner_select(source, **clauses):
    return ("select", source, clauses)


QUERIES = [
    (
        "select_basic",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [USERS_NAME, USERS_POINTS], "where": ("fn", "field_eq", "name_p", "users", "name")},
            "many",
        ),
    ),
    (
        "select_clauses",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [("named", "total", ("bin", "plus", USERS_POINTS, ("i64", 1))), USERS_NICK],
                "order": [(USERS_POINTS, "desc"), (USERS_NAME, "asc_nulls_last")],
                "limit": ("param", "lim", ("i64",)),
                "offset": ("i64", 10),
                "distinct": True,
            },
            "many",
        ),
    ),
    (
        "select_literals",
        QUERY_VERSION,
        (
            "select",
            ("empty",),
            {
                "returns": [
                    ("named", "a", ("anyfloat", 1.5)),
                    ("named", "b", ("anyfloat", 1e20)),
                    ("named", "c", ("anyfloat", 0.00001)),
                    ("named", "d", ("f32", 2.25)),
                    ("named", "e", ("f64", 1e21)),
                    ("named", "f", ("bytes", [1, 171, 255])),
                    ("named", "g", ("str", "it's")),
                    ("named", "h", ("bool", False)),
                    ("named", "i", ("anyint", -7)),
                    ("named", "j", ("u32", 4000000000)),
                    ("named", "k", ("i16", -3)),
                    ("named", "l", ("anyfloat", 100.0)),
                    ("named", "m", ("f64", 0.1)),
                ]
            },
            "one",
        ),
    ),
    (
        "insert_values",
        QUERY_VERSION,
        (
            "insert",
            "users",
            [
                ("name", ("param", "name", ("str",))),
                ("points", ("i64", 0)),
                ("nick", ("null", "str")),
                ("score", ("anyfloat", 0.5)),
            ],
            {"returns": [USERS_ID]},
            "one",
        ),
    ),
    (
        "insert_missing_bad",
        QUERY_VERSION,
        ("insert", "users", [("name", ("str", "x")), ("points", ("i64", 0))], {}, "none"),
    ),
    (
        "insert_conflict_update",
        QUERY_VERSION,
        (
            "insert",
            "users",
            [("name", ("param", "name", ("str",))), ("points", ("i64", 1)), ("score", ("f64", 2.0))],
            {
                "conflict": (
                    "do_update",
                    ["name"],
                    [("points", ("bin", "plus", USERS_POINTS, ("fref", "excluded", "points")))],
                )
            },
            "none",
        ),
    ),
    (
        "insert_or_ignore",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "t"))], {"conflict": ("or_ignore",)}, "none"),
    ),
    (
        "insert_rows",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [],
            {
                "rows": (
                    ["author", "title"],
                    [[("i64", 1), ("str", "a")], [("param", "a2", ("i64",)), ("param", "t2", ("str",))]],
                )
            },
            "none",
        ),
    ),
    (
        "insert_select",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [],
            {"select": (["author", "title"], inner_select(("table", "users"), returns=[USERS_ID, USERS_NAME]))},
            "none",
        ),
    ),
    (
        "update_basic",
        QUERY_VERSION,
        (
            "update",
            "users",
            [
                ("points", ("bin", "plus", USERS_POINTS, ("param", "inc", ("i64",)))),
                ("nick", ("param", "nick", ("str", "opt"))),
            ],
            {"where": ("bin", "equals", USERS_ID, ("param", "id", ("auto",))), "returns": [USERS_POINTS]},
            "maybe_one",
        ),
    ),
    (
        "update_from",
        QUERY_VERSION,
        (
            "update",
            "users",
            [("points", ("fref", "p", "likes"))],
            {
                "alias": "u",
                "from": [(("table", "posts"), "p")],
                "where": ("bin", "equals", ("fref", "u", "rowid"), ("fref", "p", "author")),
            },
            "none",
        ),
    ),
    (
        "delete_like",
        QUERY_VERSION,
        (
            "delete",
            "users",
            {
                "where": ("like", USERS_NAME, ("param", "pat", ("str",)), ("str", "\\"), False),
                "returns": [("named", "gone", USERS_NAME)],
            },
            "many",
        ),
    ),
    (
        "delete_alias_glob",
        QUERY_VERSION,
        (
            "delete",
            "users",
            {"alias": "x", "where": ("like", ("fref", "x", "name"), ("str", "a*"), None, True)},
            "none",
        ),
    ),
    (
        "join_types",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [
                    USERS_NAME,
                    ("named", "title", ("field", "posts", "title")),
                    ("named", "likes", ("field", "posts", "likes")),
                ],
                "joins": [
                    ("left", ("table", "posts"), None, ("bin", "equals", ("field", "posts", "author"), USERS_ID))
                ],
            },
            "many",
        ),
    ),
    (
        "join_alias_right",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "alias": "u",
                "returns": [("named", "n", ("fref", "u", "name")), ("named", "t", ("fref", "p", "title"))],
                "joins": [
                    (
                        "right",
                        ("table", "posts"),
                        "p",
                        ("bin", "equals", ("fref", "p", "author"), ("fref", "u", "rowid")),
                    )
                ],
            },
            "many",
        ),
    ),
    (
        "subselect",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [USERS_NAME],
                "where": (
                    "bin",
                    "greater_than",
                    USERS_POINTS,
                    ("subsel", inner_select(("table", "users"), returns=[("expr", ("fn", "max", USERS_POINTS))])),
                ),
            },
            "many",
        ),
    ),
    (
        "exists_in",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [USERS_NAME],
                "where": (
                    "chain",
                    "and",
                    [
                        (
                            "exists",
                            inner_select(
                                ("table", "posts"),
                                returns=[("expr", ("i32", 1))],
                                where=("bin", "equals", ("field", "posts", "author"), USERS_ID),
                            ),
                        ),
                        ("bin", "in", USERS_ID, ("param", "ids", ("auto", "arr"))),
                        ("bin", "not_in", USERS_NAME, ("array", [("str", "a"), ("str", "b")])),
                        (
                            "bin",
                            "in",
                            USERS_POINTS,
                            ("subsel", inner_select(("table", "posts"), returns=[("field", "posts", "author")])),
                        ),
                    ],
                ),
            },
            "many",
        ),
    ),
    (
        "exprs_misc",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [
                    (
                        "named",
                        "a",
                        (
                            "case",
                            None,
                            [(("bin", "greater_than", USERS_POINTS, ("i64", 5)), ("str", "big"))],
                            ("str", "small"),
                        ),
                    ),
                    (
                        "named",
                        "b",
                        ("case", USERS_POINTS, [(("i64", 1), ("i32", 10)), (("i64", 2), ("i32", 20))], None),
                    ),
                    ("named", "c", ("cast", USERS_POINTS, ("f64",))),
                    ("named", "d", ("collate", USERS_NAME, "nocase")),
                    ("named", "e", ("between", USERS_POINTS, True, ("i64", 1), ("i64", 9))),
                    ("named", "f", ("fn", "coalesce", [USERS_NICK, ("str", "none")])),
                    ("named", "g", ("fn", "nullif", USERS_NAME, ("str", ""))),
                    ("named", "h", ("fn", "length", USERS_NICK)),
                    ("named", "i", ("fn", "abs", USERS_POINTS)),
                    ("named", "j", ("fn", "str_to_str", "lower", USERS_NAME)),
                    ("named", "k", ("prefix", "not", ("bin", "is", USERS_NICK, ("null", "str")))),
                    ("named", "l", ("prefix", "minus", USERS_POINTS)),
                    ("named", "m", ("bin", "string_concat", USERS_NAME, USERS_NICK)),
                    (
                        "named",
                        "n",
                        ("paren", ("bin", "multiply", ("bin", "minus", USERS_POINTS, ("i64", 1)), ("anyint", 2))),
                    ),
                    ("named", "o", ("fn", "fixed", "random", [], "i64", "never")),
                    ("named", "p", ("fn", "same_as_first", "round", [("field", "users", "score"), ("i32", 2)])),
                    ("named", "q", ("chain", "plus", [USERS_POINTS, ("i64", 1), ("i64", 2)])),
                    ("named", "r", ("bin", "is_not_distinct_from", USERS_NICK, ("str", "x"))),
                ]
            },
            "many",
        ),
    ),
    (
        "group_having",
        QUERY_VERSION,
        (
            "select",
            ("table", "posts"),
            {
                "returns": [
                    ("field", "posts", "author"),
                    ("named", "n", ("fn", "count", ("field", "posts", "title"))),
                    ("named", "s", ("fn", "sum", ("field", "posts", "likes"))),
                ],
                "group": [("field", "posts", "author")],
                "having": ("bin", "greater_than", ("fn", "count", ("field", "posts", "title")), ("anyint", 1)),
                "order": [(("fref", "", "n"), "desc")],
            },
            "many",
        ),
    ),
    (
        "window",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [
                    USERS_NAME,
                    ("named", "rn", ("window", ("fn", "row_number"), [USERS_NICK], [(USERS_POINTS, "desc")], None)),
                    (
                        "named",
                        "run",
                        (
                            "window",
                            ("fn", "sum", USERS_POINTS),
                            [],
                            [(USERS_ID, "asc")],
                            ("rows", ("preceding", ("anyint", 2)), ("current_row",), "ties"),
                        ),
                    ),
                    (
                        "named",
                        "rk",
                        ("window", ("fn", "rank"), [], [], ("range", ("unbounded_preceding",), None, None)),
                    ),
                ]
            },
            "many",
        ),
    ),
    (
        "cte_recursive",
        QUERY_VERSION,
        (
            "select",
            ("table_id", "cnt"),
            {
                "returns": [("fref", "cnt", "x")],
                "with": (
                    True,
                    [
                        (
                            "cnt",
                            [("x", ("i64",))],
                            inner_select(("empty",), returns=[("named", "x", ("i64", 1))]),
                            [
                                (
                                    "union_all",
                                    inner_select(
                                        ("table_id", "cnt"),
                                        returns=[("named", "x", ("bin", "plus", ("fref", "cnt", "x"), ("i64", 1)))],
                                        where=("bin", "less_than", ("fref", "cnt", "x"), ("i64", 10)),
                                    ),
                                )
                            ],
                        )
                    ],
                ),
            },
            "many",
        ),
    ),
    (
        "cte_plain",
        QUERY_VERSION,
        (
            "select",
            ("table_id", "rich"),
            {
                "returns": [("fref", "rich", "n")],
                "with": (
                    False,
                    [
                        (
                            "rich",
                            [("n", None)],
                            inner_select(
                                ("table", "users"),
                                returns=[("named", "n", USERS_NAME)],
                                where=("bin", "greater_than", USERS_POINTS, ("i64", 100)),
                            ),
                            [],
                        )
                    ],
                ),
            },
            "many",
        ),
    ),
    (
        "junction_union",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [USERS_NAME],
                "junctions": [
                    ("union", inner_select(("table", "posts"), returns=[("field", "posts", "title")])),
                    ("except", inner_select(("table", "users"), returns=[USERS_NICK])),
                ],
            },
            "many",
        ),
    ),
    (
        "rarray_source",
        QUERY_VERSION,
        ("select", ("rarray", "vals", ("i64", "arr")), {"returns": [("fref", "", "value")]}, "many"),
    ),
    (
        "subsel_source",
        QUERY_VERSION,
        (
            "select",
            ("subsel", inner_select(("table", "users"), returns=[("named", "nm", USERS_NAME), USERS_POINTS])),
            {
                "alias": "s",
                "returns": [("fref", "s", "nm")],
                "where": ("bin", "greater_than", ("fref", "s", "points"), ("i64", 3)),
            },
            "many",
        ),
    ),
    (
        "err_type_mismatch",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [USERS_NAME], "where": ("bin", "equals", USERS_NAME, ("i64", 1))},
            "many",
        ),
    ),
    (
        "err_where_not_bool",
        QUERY_VERSION,
        ("select", ("table", "users"), {"returns": [USERS_NAME], "where": USERS_POINTS}, "many"),
    ),
    (
        "err_unknown_field",
        QUERY_VERSION,
        ("select", ("table", "users"), {"returns": [("fref", "users", "nope")]}, "many"),
    ),
    (
        "err_unknown_unqualified",
        QUERY_VERSION,
        ("select", ("table", "users"), {"returns": [("fref", "", "nope")]}, "many"),
    ),
    ("err_res_count_none", QUERY_VERSION, ("select", ("table", "users"), {"returns": [USERS_NAME]}, "none")),
    ("err_no_returns", QUERY_VERSION, ("select", ("table", "users"), {}, "many")),
    (
        "err_param_types",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [USERS_NAME],
                "where": (
                    "chain",
                    "or",
                    [
                        ("bin", "equals", USERS_NAME, ("param", "x", ("str",))),
                        ("bin", "equals", USERS_POINTS, ("param", "x", ("i64",))),
                    ],
                ),
            },
            "many",
        ),
    ),
    (
        "err_unnamed_result",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [("expr", ("bin", "plus", USERS_POINTS, ("i64", 1))), USERS_NAME]},
            "many",
        ),
    ),
    (
        "err_dup_result",
        QUERY_VERSION,
        ("select", ("table", "users"), {"returns": [USERS_NAME, ("named", "name", USERS_NICK)]}, "many"),
    ),
    (
        "err_optional_assign",
        QUERY_VERSION,
        ("update", "users", [("points", ("param", "p", ("i64", "opt")))], {}, "none"),
    ),
    (
        "err_null_compare",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [USERS_NAME], "where": ("bin", "is", USERS_NAME, ("null", "str"))},
            "many",
        ),
    ),
    (
        "err_xor",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [("named", "x", ("bin", "bitwise_xor", USERS_POINTS, ("i64", 1)))]},
            "many",
        ),
    ),
    (
        "err_limit_type",
        QUERY_VERSION,
        ("select", ("table", "users"), {"returns": [USERS_NAME], "limit": ("str", "x")}, "many"),
    ),
    (
        "err_logic_type",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [USERS_NAME], "where": ("chain", "and", [USERS_NAME, ("bool", True)])},
            "many",
        ),
    ),
    (
        "err_ambiguous",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [("fref", "", "name")], "joins": [("cross", ("table", "users"), "u2", None)]},
            "many",
        ),
    ),
]

# More cases. Extra version op: ("custom", id, name, base_prim) declares a custom type; a type `("ct:<id>",)` is its
# field type. Extra expressions: ("utcs", seconds), ("utcms", ms), ("fot", ms, offset_minutes). Extra sources:
# ("grarray", param_name, type) (`__good_ormning_rarray`), ("nested", base_source, base_alias, [(type, source, alias,
# on)...]); clauses "hint" (("indexed_by", name) | ("not_indexed",)) on the main source; a CTE body or junction may be a
# select body: ("select_body", source, clauses) with sources ("table", t) | ("table_id", id) | ("subsel", select_body)
# and joins [(type, source, alias, on)]. Insert conflicts ("do_nothing",), ("do_nothing_on", [fields]); delete
# clause "using" [(source, alias)]; update clause "hint".

CUSTOM_VERSION = [
    ("custom", "status", "Status", "i32"),
    ("custom", "level", "Level", "i32"),
    ("table", "t"),
    ("field", "t", "s", ("ct:status",)),
    ("field", "t", "l", ("ct:level", "opt")),
    ("field", "t", "n", ("i32",)),
    ("field", "t", "at", ("utctime_s",)),
    ("field", "t", "atms", ("utctime_ms", "opt")),
]
MIGRATIONS += [
    (
        "custom_and_time_fields_good",
        [
            [("custom", "status", "Status", "i32"), ("table", "t"), ("field", "t", "n", ("i32",))],
            [
                ("custom", "status", "Status", "i32"),
                ("table", "t"),
                ("field", "t", "n", ("i32",)),
                ("field", "t", "s", ("ct:status", ("fill", ("i32", 3)))),
                ("field", "t", "at", ("utctime_s", ("fill", ("utcs", 1700000000)))),
                ("field", "t", "atms", ("utctime_ms", ("fill", ("utcms", 1700000000123)))),
                ("field", "t", "k", ("i64", ("fill", ("bin", "plus", ("i64", 1), ("i64", 2))))),
            ],
        ],
    ),
    (
        "fk_renamed_remote_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "x")], None),
            ],
            [
                ("table", "a2", "a"),
                ("field", "a2", "x2", ("i32", ("renamed", "x"))),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a2", [("y", "x2")], None),
            ],
        ],
    ),
    (
        "rowid_pk_inline_good",
        [[("table", "t"), ("rowid", "t", "id"), ("field", "t", "a", ("str",)), ("pk", "t", "t_pk", ["rowid"], None)]],
    ),
]

QUERIES += [
    (
        "custom_types",
        CUSTOM_VERSION,
        (
            "select",
            ("table", "t"),
            {
                "returns": [("field", "t", "s"), ("field", "t", "l")],
                "where": (
                    "chain",
                    "and",
                    [
                        ("bin", "equals", ("field", "t", "s"), ("param", "p", ("ct:status",))),
                        ("bin", "equals", ("field", "t", "s"), ("i32", 1)),
                        ("bin", "equals", ("field", "t", "l"), ("field", "t", "n")),
                    ],
                ),
            },
            "many",
        ),
    ),
    (
        "err_custom_mismatch",
        CUSTOM_VERSION,
        (
            "select",
            ("table", "t"),
            {"returns": [("field", "t", "n")], "where": ("bin", "equals", ("field", "t", "s"), ("field", "t", "l"))},
            "many",
        ),
    ),
    ("err_custom_assign", CUSTOM_VERSION, ("update", "t", [("s", ("param", "x", ("ct:level",)))], {}, "none")),
    (
        "time_literals",
        CUSTOM_VERSION,
        (
            "select",
            ("table", "t"),
            {
                "returns": [
                    ("named", "a", ("utcs", 1700000000)),
                    ("named", "b", ("utcms", 1700000000123)),
                    ("named", "c", ("fot", 1700000000123, 90)),
                    ("named", "d", ("fot", 1700000000000, -300)),
                    ("named", "e", ("fn", "as_utc", ("fot", 0, 60))),
                    ("named", "f", ("bin", "less_than", ("field", "t", "at"), ("utcs", 5))),
                    ("named", "g", ("utcms", -1)),
                ]
            },
            "many",
        ),
    ),
    (
        "err_as_utc",
        CUSTOM_VERSION,
        ("select", ("table", "t"), {"returns": [("named", "e", ("fn", "as_utc", ("field", "t", "at")))]}, "many"),
    ),
    (
        "select_body_cte",
        QUERY_VERSION,
        (
            "select",
            ("table_id", "c"),
            {
                "returns": [("fref", "c", "a"), ("fref", "c", "b")],
                "with": (
                    False,
                    [
                        (
                            "c",
                            [("a", None), ("b", None)],
                            (
                                "select_body",
                                ("table", "users"),
                                {
                                    "returns": [
                                        ("named", "a", USERS_NAME),
                                        ("named", "b", ("field", "posts", "title")),
                                    ],
                                    "joins": [
                                        (
                                            "inner",
                                            ("table", "posts"),
                                            None,
                                            ("bin", "equals", ("field", "posts", "author"), USERS_ID),
                                        )
                                    ],
                                    "where": ("bin", "greater_than", USERS_POINTS, ("i64", 0)),
                                    "group": [USERS_NAME],
                                    "order": [(USERS_NAME, "asc")],
                                    "limit": ("i64", 5),
                                    "offset": ("i64", 1),
                                },
                            ),
                            [
                                (
                                    "union",
                                    (
                                        "select_body",
                                        (
                                            "subsel",
                                            (
                                                "select_body",
                                                ("table", "posts"),
                                                {
                                                    "returns": [
                                                        ("field", "posts", "title"),
                                                        ("named", "x", ("str", "y")),
                                                    ]
                                                },
                                            ),
                                        ),
                                        {"alias": "q", "returns": [("fref", "q", "title"), ("fref", "q", "x")]},
                                    ),
                                )
                            ],
                        )
                    ],
                ),
            },
            "many",
        ),
    ),
    (
        "nested_join",
        QUERY_VERSION,
        (
            "select",
            (
                "nested",
                ("table", "users"),
                "u",
                [
                    (
                        "inner",
                        ("table", "posts"),
                        "p",
                        ("bin", "equals", ("fref", "p", "author"), ("fref", "u", "rowid")),
                    )
                ],
            ),
            {"returns": [("fref", "u", "name"), ("fref", "p", "title")]},
            "many",
        ),
    ),
    (
        "grarray_source",
        QUERY_VERSION,
        ("select", ("grarray", "vals", ("str", "arr")), {"returns": [("fref", "", "value")]}, "many"),
    ),
    (
        "index_hints",
        QUERY_VERSION,
        ("select", ("table", "users"), {"hint": ("indexed_by", "users_name"), "returns": [USERS_NAME]}, "many"),
    ),
    ("update_hint", QUERY_VERSION, ("update", "users", [("points", ("i64", 0))], {"hint": ("not_indexed",)}, "none")),
    (
        "insert_do_nothing",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "t"))], {"conflict": ("do_nothing",)}, "none"),
    ),
    (
        "insert_do_nothing_on",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", ("str", "t"))],
            {"conflict": ("do_nothing_on", ["author", "title"])},
            "none",
        ),
    ),
    ("err_delete_using", QUERY_VERSION, ("delete", "users", {"using": [(("table", "posts"), None)]}, "none")),
    (
        "window_frames",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [
                    (
                        "named",
                        "a",
                        (
                            "window",
                            ("fn", "count", USERS_ID),
                            [USERS_NICK, USERS_NAME],
                            [],
                            ("groups", ("current_row",), ("following", ("anyint", 1)), "group"),
                        ),
                    ),
                    (
                        "named",
                        "b",
                        (
                            "window",
                            ("fn", "dense_rank"),
                            [],
                            [(USERS_POINTS, "desc_nulls_first")],
                            ("rows", ("unbounded_preceding",), ("unbounded_following",), "no_others"),
                        ),
                    ),
                    (
                        "named",
                        "c",
                        (
                            "window",
                            ("fn", "avg", USERS_POINTS),
                            [],
                            [],
                            ("range", ("preceding", ("anyint", 3)), None, "current_row"),
                        ),
                    ),
                ]
            },
            "many",
        ),
    ),
    (
        "in_row_sets",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [USERS_NAME],
                "where": (
                    "bin",
                    "in",
                    ("array", [USERS_POINTS, USERS_NAME]),
                    ("array", [("i64", 1), ("str", "a"), ("i64", 2), ("str", "b")]),
                ),
            },
            "many",
        ),
    ),
    (
        "err_case_empty",
        QUERY_VERSION,
        ("select", ("table", "users"), {"returns": [("named", "x", ("case", None, [], None))]}, "many"),
    ),
    (
        "err_array_misuse",
        QUERY_VERSION,
        ("select", ("table", "users"), {"returns": [("named", "x", ("array", [("i64", 1)]))]}, "many"),
    ),
    (
        "err_unsupported_func_source",
        QUERY_VERSION,
        ("select", ("func", "json_each", [("str", "[]")]), {"returns": [("named", "x", ("i32", 1))]}, "many"),
    ),
    (
        "err_insert_row_len",
        QUERY_VERSION,
        ("insert", "posts", [], {"rows": (["author", "title"], [[("i64", 1)]])}, "none"),
    ),
    (
        "err_junction_len",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [USERS_NAME],
                "junctions": [("intersect", inner_select(("table", "users"), returns=[USERS_NAME, USERS_NICK]))],
            },
            "many",
        ),
    ),
    (
        "err_cte_len",
        QUERY_VERSION,
        (
            "select",
            ("table_id", "c"),
            {
                "returns": [("fref", "c", "a")],
                "with": (
                    False,
                    [
                        (
                            "c",
                            [("a", None), ("b", None)],
                            inner_select(("table", "users"), returns=[("named", "a", USERS_NAME)]),
                            [],
                        )
                    ],
                ),
            },
            "many",
        ),
    ),
    (
        "err_in_len",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {
                "returns": [USERS_NAME],
                "where": (
                    "bin",
                    "in",
                    ("array", [USERS_POINTS, USERS_NAME]),
                    ("array", [("i64", 1), ("str", "a"), ("i64", 2)]),
                ),
            },
            "many",
        ),
    ),
    (
        "err_like_type",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [USERS_NAME], "where": ("like", USERS_POINTS, ("str", "%"), None, False)},
            "many",
        ),
    ),
    (
        "err_arith_type",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [("named", "x", ("bin", "multiply", USERS_NAME, ("i64", 2)))]},
            "many",
        ),
    ),
    (
        "err_fn_args",
        QUERY_VERSION,
        (
            "select",
            ("table", "users"),
            {"returns": [("named", "x", ("fn", "length", USERS_POINTS)), ("named", "y", ("fn", "abs", USERS_NAME))]},
            "many",
        ),
    ),
]
