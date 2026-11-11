"""Test cases for good-ormning-mariadb.atz, rendered into the test module (`mariadb_test.py`) and into a Rust program
over the original crate (`mariadb_oracle.py`, the `.expected` file).

A schema version is a list of ops:
- `("table", name)`, `("table", name, renamed_from)`
- `("custom", id, rust_type, (type_fn, "opt"?))`
- `("field", table, name, type)`, type `(field_fn or "ct:<custom id>", mods...)` with mods `"opt"`, `"auto"`,
  `("default", expr)`, `("max_len", n)`, `("precision", n)`, `("scale", n)`, `("renamed", old)`
- `("index", table, name, [fields], unique, renamed_from or None)`
- `("pk", table, [fields], renamed_from or None)` (always named `PRIMARY`)
- `("fk", table, name, remote_table, [(local, remote)], renamed_from or None, on_delete or None, on_update or None)`
A migration case is `(name, [version, ...])`: the versions are numbered from 0.

Default expressions: `("str", s)`, `("i16"|"i32"|"i64"|"u32"|"anyint", n)`, `("f32"|"f64", x)`, `("bool", b)`,
`("bytes", [..])`, `("null", prim)`, `("decimal", text)`, `("date"|"time"|"timestamp", text)`.
"""

from .spec_common import rename_versions


def S(name, n=100):
    """A string field with a maximum length (keys need one)."""
    return ("str", ("max_len", n))


def auto_case(name, a, b):
    return (name, [[("table", "t"), *a], [("table", "t"), *b]])


I64A = ("i64", "auto")
MIGRATIONS = [
    # ---- the crate's graph/test.rs
    (
        "rename_constraint_parts_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("pk", "bananna", ["hizat"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str", ("max_len", 100))),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None, None, None),
            ],
            [
                ("table", "banana", "bananna"),
                ("field", "banana", "hizat2", ("str", ("max_len", 100), ("renamed", "hizat"))),
                ("pk", "banana", ["hizat2"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str", ("max_len", 100))),
                ("fk", "peel", "peel_bananna", "banana", [("bananna_hizat", "hizat2")], None, None, None),
            ],
        ],
    ),
    (
        "change_referenced_pk_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", ["hizat"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str", ("max_len", 100))),
                ("field", "peel", "bananna_zomzom", ("i32",)),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None, None, None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", ["zomzom"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str", ("max_len", 100))),
                ("field", "peel", "bananna_zomzom", ("i32",)),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_zomzom", "zomzom")], None, None, None),
            ],
        ],
    ),
    (
        "new_tables_fk_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("pk", "bananna", ["hizat"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str", ("max_len", 100))),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None, None, None),
            ]
        ],
    ),
    (
        "add_pk_and_fk_good",
        [
            [
                ("table", "aapeel"),
                ("field", "aapeel", "bananna_hizat", ("str", ("max_len", 100))),
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
            ],
            [
                ("table", "aapeel"),
                ("field", "aapeel", "bananna_hizat", ("str", ("max_len", 100))),
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("pk", "bananna", ["hizat"], None),
                ("fk", "aapeel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None, None, None),
            ],
        ],
    ),
    (
        "rename_index_parts_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("index", "bananna", "bananna_hizat", ["hizat"], False, None),
            ],
            [
                ("table", "banana", "bananna"),
                ("field", "banana", "hizat2", ("str", ("max_len", 100), ("renamed", "hizat"))),
                ("index", "banana", "banana_hizat2", ["hizat2"], False, "bananna_hizat"),
            ],
        ],
    ),
    (
        "change_index_unique_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("index", "bananna", "bananna_hizat", ["hizat"], False, None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str", ("max_len", 100))),
                ("index", "bananna", "bananna_hizat", ["hizat"], True, None),
            ],
        ],
    ),
    auto_case(
        "auto_index_to_pk",
        [
            ("field", "t", "id", I64A),
            ("field", "t", "other", ("i32",)),
            ("pk", "t", ["other"], None),
            ("index", "t", "t_id", ["id"], False, None),
        ],
        [("field", "t", "id", I64A), ("field", "t", "other", ("i32",)), ("pk", "t", ["id"], None)],
    ),
    auto_case(
        "auto_same_name",
        [("field", "t", "id", I64A), ("field", "t", "other", ("i32",)), ("index", "t", "t_key", ["id"], False, None)],
        [
            ("field", "t", "id", I64A),
            ("field", "t", "other", ("i32",)),
            ("index", "t", "t_key", ["id", "other"], False, None),
        ],
    ),
    auto_case(
        "auto_drop_auto",
        [("field", "t", "id", I64A), ("field", "t", "other", ("i32",)), ("index", "t", "t_id", ["id"], False, None)],
        [("field", "t", "id", ("i64",)), ("field", "t", "other", ("i32",))],
    ),
    auto_case(
        "auto_drop_column",
        [("field", "t", "id", I64A), ("field", "t", "other", ("i32",)), ("index", "t", "t_id", ["id"], False, None)],
        [("field", "t", "other", ("i32",))],
    ),
    auto_case(
        "auto_new_column",
        [("field", "t", "other", ("i32",))],
        [("field", "t", "id", I64A), ("field", "t", "other", ("i32",)), ("pk", "t", ["id"], None)],
    ),
    auto_case(
        "auto_add_auto_new_key",
        [("field", "t", "id", ("i64",)), ("field", "t", "other", ("i32",))],
        [("field", "t", "id", I64A), ("field", "t", "other", ("i32",)), ("index", "t", "t_id", ["id"], True, None)],
    ),
    ("rename_chain_good", ("rename", False, False)),
    ("rename_chain_reverse_good", ("rename", False, True)),
    ("rename_swap_bad", ("rename", True, False)),
    (
        "add_field_null_default_bad",
        [
            [("table", "t"), ("field", "t", "a", ("str",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i32", ("default", ("null", "i32"))))],
        ],
    ),
    # ---- the sqlite port's migration cases that apply to MariaDB
    (
        "add_constraint_good",
        [
            [("table", "bananna"), ("field", "bananna", "hizat", S("hizat"))],
            [("table", "bananna"), ("field", "bananna", "hizat", S("hizat")), ("pk", "bananna", ["hizat"], None)],
        ],
    ),
    (
        "remove_constraint_good",
        [
            [("table", "bananna"), ("field", "bananna", "hizat", S("hizat")), ("pk", "bananna", ["hizat"], None)],
            [("table", "bananna"), ("field", "bananna", "hizat", S("hizat"))],
        ],
    ),
    (
        "rebuild_table_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", S("hizat")),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", ["hizat"], None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", S("hizat")),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", ["hizat"], None),
                ("table", "bananna_new"),
                ("field", "bananna_new", "hizat", S("hizat")),
                ("field", "bananna_new", "zomzom", ("i32",)),
                ("pk", "bananna_new", ["zomzom"], None),
            ],
            [
                ("table", "bananna", "bananna_new"),
                ("field", "bananna", "hizat", S("hizat")),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", ["zomzom"], None),
            ],
        ],
    ),
    (
        "remove_and_change_field_good",
        [
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i32",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("str", ("default", ("str", "x"))))],
            [("table", "t"), ("field", "t", "a", ("str",))],
        ],
    ),
    (
        "add_field_no_default_good",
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
        "index_swap_bad",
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
                ("pk", "a", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "x")], None, None, None),
            ],
            [("table", "a"), ("field", "a", "x", ("i32",)), ("pk", "a", ["x"], None)],
            [],
        ],
    ),
    # ---- MariaDB specific
    (
        "types_good",
        [
            [
                ("table", "t"),
                ("field", "t", "a", ("i64", "auto")),
                ("field", "t", "b", ("bool",)),
                ("field", "t", "c", ("bytes", "opt")),
                ("field", "t", "c2", ("bytes", ("max_len", 16))),
                ("field", "t", "d", ("f32",)),
                ("field", "t", "e", ("f64", "opt")),
                ("field", "t", "f", ("i16",)),
                ("field", "t", "g", ("i32",)),
                ("field", "t", "h", ("i8",)),
                ("field", "t", "i", ("str",)),
                ("field", "t", "i2", ("str", ("max_len", 40))),
                ("field", "t", "j", ("u32",)),
                ("field", "t", "k", ("u8",)),
                ("field", "t", "l", ("u16",)),
                ("field", "t", "m", ("u64",)),
                ("field", "t", "n", ("binary", ("max_len", 8))),
                ("field", "t", "o", ("blob",)),
                ("field", "t", "p", ("char", ("max_len", 3))),
                ("field", "t", "q", ("date",)),
                ("field", "t", "r", ("datetime", ("precision", 3))),
                ("field", "t", "r2", ("datetime",)),
                ("field", "t", "s", ("decimal", ("precision", 10), ("scale", 2))),
                ("field", "t", "s2", ("decimal", ("precision", 10))),
                ("field", "t", "s3", ("decimal",)),
                ("field", "t", "u", ("mediumblob",)),
                ("field", "t", "v", ("mediumint",)),
                ("field", "t", "w", ("mediumint_unsigned",)),
                ("field", "t", "x", ("mediumtext",)),
                ("field", "t", "y", ("text",)),
                ("field", "t", "z", ("time", ("precision", 2))),
                ("field", "t", "z2", ("time",)),
                ("field", "t", "za", ("timestamp", "opt")),
                ("field", "t", "zb", ("timestamp", ("precision", 6))),
                ("field", "t", "zc", ("tinyblob",)),
                ("field", "t", "zd", ("tinytext",)),
                ("field", "t", "ze", ("year",)),
                ("index", "t", "t_gh", ["g", "h"], True, None),
                ("pk", "t", ["a", "b"], None),
                ("table", "u"),
                ("field", "u", "x", ("i32",)),
                ("field", "u", "y", ("i8",)),
                ("fk", "u", "u_t", "t", [("x", "g"), ("y", "h")], None, "cascade", "restrict"),
                ("index", "u", "u_x", ["x"], False, None),
            ]
        ],
    ),
    (
        "defaults_good",
        [
            [("table", "t"), ("field", "t", "a", ("i32",))],
            [
                ("table", "t"),
                ("field", "t", "a", ("i32",)),
                ("field", "t", "b", ("str", ("default", ("str", "it's")))),
                ("field", "t", "c", ("str", ("default", ("str", "back\\slash")))),
                ("field", "t", "d", ("bytes", ("default", ("bytes", [0, 15, 255])))),
                ("field", "t", "e", ("f64", ("default", ("f64", 1.5)))),
                ("field", "t", "f", ("f64", ("default", ("f64", 100.0)))),
                ("field", "t", "g", ("f64", ("default", ("f64", 0.000125)))),
                ("field", "t", "h", ("f32", ("default", ("f32", 0.25)))),
                ("field", "t", "i", ("bool", ("default", ("bool", True)))),
                ("field", "t", "j", ("i64", ("default", ("i64", -3)))),
                ("field", "t", "k", ("i16", ("default", ("i16", 7)))),
                ("field", "t", "l", ("u32", ("default", ("u32", 4000000000)))),
                ("field", "t", "m", ("i32", ("default", ("anyint", -5)))),
                ("field", "t", "n", ("u8", ("default", ("anyint", 200)))),
                ("field", "t", "o", ("decimal", ("precision", 5), ("scale", 2), ("default", ("decimal", "1.25")))),
                ("field", "t", "p", ("date", ("default", ("date", "2020-01-02")))),
                ("field", "t", "q", ("time", ("default", ("time", "10:11:12")))),
                ("field", "t", "r", ("datetime", ("default", ("timestamp", "2020-01-02 10:11:12")))),
                ("field", "t", "s", ("i32", "opt", ("default", ("null", "i32")))),
                ("field", "t", "u", ("f64", ("default", ("f64", 0.0)))),
                ("field", "t", "v", ("f64", ("default", ("f64", -2.5e20)))),
            ],
            [
                ("table", "t"),
                ("field", "t", "a", ("i32", ("default", ("i32", 1)))),
                ("field", "t", "b", ("str", ("default", ("str", "other")))),
                ("field", "t", "c", ("str", ("default", ("str", "back\\slash")))),
            ],
        ],
    ),
    (
        "default_type_bad",
        [
            [
                ("table", "t"),
                ("field", "t", "a", ("i8", ("default", ("anyint", 300)))),
                ("field", "t", "b", ("u8", ("default", ("anyint", -1)))),
                ("field", "t", "c", ("i32", ("default", ("str", "x")))),
                ("field", "t", "d", ("i16", ("default", ("i32", 1)))),
                ("field", "t", "e", ("date", ("default", ("timestamp", "2020-01-02 10:11:12")))),
                ("field", "t", "f", ("bool", ("default", ("anyint", 1)))),
                ("field", "t", "g", ("str", ("default", ("str", "a\x01b")))),
            ]
        ],
    ),
    (
        "custom_type_good",
        [
            [
                ("custom", "ct", "MyId", ("i64",)),
                ("table", "t"),
                ("field", "t", "a", ("ct:ct",)),
                ("field", "t", "b", ("ct:ct", "opt", ("default", ("anyint", 4)))),
            ],
        ],
    ),
    (
        "change_column_good",
        [
            [("table", "t"), ("field", "t", "a", ("i32",)), ("field", "t", "b", ("str", ("max_len", 10)))],
            [
                ("table", "t"),
                ("field", "t", "a", ("i64", "opt")),
                ("field", "t", "b2", ("str", ("max_len", 20), ("renamed", "b"))),
            ],
        ],
    ),
    (
        "fk_actions_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32", "opt")),
                ("fk", "b", "b_a", "a", [("y", "x")], None, None, None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32", "opt")),
                ("fk", "b", "b_a", "a", [("y", "x")], None, "set_null", "no_action"),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i64",)),
                ("pk", "a", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i64", "opt")),
                ("fk", "b", "b_a2", "a", [("y", "x")], "b_a", "set_null", "no_action"),
            ],
        ],
    ),
    (
        "self_fk_good",
        [
            [
                ("table", "n"),
                ("field", "n", "id", ("i64", "auto")),
                ("field", "n", "parent", ("i64", "opt")),
                ("pk", "n", ["id"], None),
                ("fk", "n", "n_parent", "n", [("parent", "id")], None, "cascade", None),
                ("index", "n", "n_p", ["parent"], False, None),
            ],
            [],
        ],
    ),
    (
        "unique_key_fk_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "k", ("str", ("max_len", 8))),
                ("index", "a", "a_k", ["k"], True, None),
                ("table", "b"),
                ("field", "b", "k", ("str", ("max_len", 8))),
                ("fk", "b", "b_a", "a", [("k", "k")], None, None, None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "k", ("str", ("max_len", 8))),
                ("index", "a", "a_k", ["k"], True, None),
                ("index", "a", "a_x", ["x"], False, None),
                ("table", "b"),
                ("field", "b", "k", ("str", ("max_len", 8))),
                ("fk", "b", "b_a", "a", [("k", "k")], None, None, None),
            ],
        ],
    ),
    (
        "field_checks_bad",
        [
            [
                ("table", "t"),
                ("field", "t", "a", ("datetime", ("precision", 7))),
                ("field", "t", "b", ("decimal", ("precision", 70))),
                ("field", "t", "c", ("i32", ("precision", 3))),
                ("field", "t", "d", ("i32", ("scale", 2))),
                ("field", "t", "e", ("decimal", ("scale", 2))),
                ("field", "t", "f", ("decimal", ("precision", 4), ("scale", 5))),
                ("field", "t", "g", ("str", "auto")),
                ("field", "t", "h", ("i32", "auto", "opt")),
                ("field", "t", "i", ("i64", "auto", ("default", ("anyint", 1)))),
                ("field", "t", "j", ("char", ("max_len", 300))),
                ("field", "t", "k", ("i32", ("max_len", 3))),
                ("field", "t", "l", ("text", ("max_len", 3))),
                ("field", "t", "m", ("year", "opt")),
                ("index", "t", "t_i", ["i"], False, None),
            ]
        ],
    ),
    (
        "key_checks_bad",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("str",)),
                ("field", "a", "y", ("text",)),
                ("field", "a", "z", ("i32", "auto")),
                ("field", "a", "w", ("i32",)),
                ("pk", "a", ["x"], None),
                ("index", "a", "a_y", ["y"], False, None),
                ("index", "a", "a_y2", ["y"], True, None),
                ("index", "a", "a_wz", ["w", "z"], False, None),
                ("table", "b"),
                ("field", "b", "x", ("str",)),
                ("field", "b", "n", ("i32",)),
                ("fk", "b", "b_a", "a", [("x", "x")], None, "set_null", None),
            ]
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

# Expressions (besides the default literals above): ("field", table, field), ("fref", table_id, field_id),
# ("param", name, type), ("plist", name, [type...]), ("anyfloat", x), ("u64", n), ("datetime", micros since 1970),
# ("bin", op, a, b), ("chain", op, [x...]), ("prefix", op, x), ("array", [x...]), ("paren", x), ("star",),
# ("between", x, negated, low, high), ("like", x, negated, pattern, escape or None),
# ("case", operand or None, [(cond, res)...], else or None), ("cast", x, type, [type args]), ("collate", x, name),
# ("exists", select), ("subsel", select), ("extract", unit, x), ("interval", x, unit),
# ("group_concat", distinct, [args], [(x, order)], separator or None, limit or None),
# ("trim", where or None, what or None, x), ("window", x, ("named", name) | ("spec", base, [partition], [(x, order)],
# frame or None)) with frame (type, start, end or None) and bounds ("current_row",) / ("preceding", x) /
# ("following", x) / ("unbounded_preceding",) / ("unbounded_following",), ("call", func, [args], result type,
# distinct), ("fn", name, args...) for the helpers (`fn_<name>`, `expr_and`/`expr_or` as "and"/"or", and the
# `eq_field`.. param helpers taking (param, table, field)).
# Types: (type_fn or "ct:<custom id>", "opt"?).
#
# Queries: ("select", source, clauses, res_count) with sources ("table", t) | ("table_id", id) | ("empty",) |
# ("subsel", select) | ("unnest", param, [types], with_ordinality, [column aliases]) and an optional alias via
# clauses["alias"] (clauses["new"] makes the select with `new_select(table)`, aliased by the table id); clauses
# returns ([("field", t, f) | ("fields", t, [f...]) | ("expr", x) | ("named", name, x) | x]), where, joins
# ([(type, source, alias, None | ("on", x) | ("using", [cols]) | ("natural",))]), group, having, order ([(x, order)]),
# limit, offset, distinct, fetch ((quantity or None, with_ties)), lock (tag), first (select), windows ([(name, base,
# [partition], [(x, order)], frame)]), junctions ([(op, select or select body)]), with_ ((recursive, [(id, [(column,
# type or None)], body)])), res_name (build_query_named_res).
# A select body is ("select_body", source, clauses) with the returns..junctions clauses.
# ("insert", t, values [(field, x) | ("set_field", param, field)], clauses, res_count) with clauses returns, ignore,
# replace, dku ([(field, x)]), rows ([fields], [[x...]...]) or select ([fields], select), res_name.
# ("update", t, values, clauses) clauses where, alias, joins, order, limit.
# ("delete", t, clauses, res_count) clauses where, alias, joins, order, limit, returns, targets, res_name.
# A select used as an expression or source is the 3-tuple ("select", source, clauses).

QV = [
    ("table", "users"),
    ("field", "users", "id", ("i64", "auto")),
    ("field", "users", "name", ("str", ("max_len", 100))),
    ("field", "users", "points", ("i64",)),
    ("field", "users", "nick", ("str", "opt")),
    ("field", "users", "score", ("f64",)),
    ("field", "users", "data", ("bytes", "opt")),
    ("field", "users", "small", ("i16",)),
    ("field", "users", "flag", ("bool",)),
    ("field", "users", "created", ("datetime",)),
    ("field", "users", "price", ("decimal", ("precision", 10), ("scale", 2))),
    ("field", "users", "day", ("date", "opt")),
    ("field", "users", "at", ("time", "opt")),
    ("field", "users", "tiny", ("u8",)),
    ("field", "users", "big", ("u64",)),
    ("field", "users", "ratio", ("f32",)),
    ("field", "users", "kind", ("str", ("default", ("str", "a")))),
    ("pk", "users", ["id"], None),
    ("table", "posts"),
    ("field", "posts", "id", ("i64", "auto")),
    ("field", "posts", "author", ("i64",)),
    ("field", "posts", "title", ("str", ("max_len", 200))),
    ("field", "posts", "likes", ("i32", "opt")),
    ("field", "posts", "body", ("text", "opt")),
    ("pk", "posts", ["id"], None),
    ("index", "posts", "posts_title", ["title"], True, None),
    ("table", "one"),
    ("field", "one", "x", ("i32",)),
]


def F(t, f):
    return ("field", t, f)


U_ID = F("users", "id")
U_NAME = F("users", "name")
U_POINTS = F("users", "points")
U_NICK = F("users", "nick")
U_SCORE = F("users", "score")
U_DATA = F("users", "data")
U_SMALL = F("users", "small")
U_FLAG = F("users", "flag")
U_CREATED = F("users", "created")
U_PRICE = F("users", "price")
U_DAY = F("users", "day")
U_AT = F("users", "at")
U_TINY = F("users", "tiny")
U_BIG = F("users", "big")
U_RATIO = F("users", "ratio")
P_ID = F("posts", "id")
P_AUTHOR = F("posts", "author")
P_TITLE = F("posts", "title")
P_LIKES = F("posts", "likes")
P_BODY = F("posts", "body")
O_X = F("one", "x")
USERS = ("table", "users")
POSTS = ("table", "posts")
ONE = ("table", "one")
EMPTY = ("empty",)


def sel(source, **clauses):
    return ("select", source, clauses)


def sb(source, **clauses):
    return ("select_body", source, clauses)


def q_sel(source, res_count="many", **clauses):
    return ("select", source, clauses, res_count)


def named(*pairs):
    return [("named", n, x) for n, x in pairs]


def letters(*xs):
    return named(*[(chr(ord("a") + i), x) for i, x in enumerate(xs)])


def u_sel(*xs, **clauses):
    """A select over users (aliased) returning the expressions as a, b, ..."""
    return q_sel(USERS, alias="users", returns=letters(*xs), **clauses)


def e_sel(*xs):
    """A select without a source returning the expressions as a, b, ..."""
    return q_sel(EMPTY, "one", returns=letters(*xs))


def p_(name, *t):
    return ("param", name, t)


QUERIES = [
    # ---- selects
    (
        "select_basic",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME, U_POINTS], where=("fn", "eq_field", "name_p", "users", "name")),
    ),
    ("select_new", QV, q_sel(USERS, new=True, returns=[U_ID, U_NAME], where=("bin", "equals", U_ID, ("i64", 3)))),
    ("select_unaliased", QV, q_sel(USERS, returns=[U_NAME], order=[(U_ID, "asc"), (U_POINTS, "desc")])),
    (
        "select_single_one",
        QV,
        q_sel(USERS, "one", new=True, returns=[U_NAME], where=("fn", "field_param", "id", "users", "id")),
    ),
    ("select_maybe_one", QV, q_sel(USERS, "maybe_one", new=True, returns=[U_NICK], limit=("i64", 1))),
    ("select_return_fields", QV, q_sel(USERS, new=True, returns=[("fields", "users", ["id", "name", "nick"])])),
    (
        "select_return_expr_unnamed_single",
        QV,
        q_sel(USERS, new=True, returns=[("expr", ("bin", "plus", U_POINTS, ("i64", 1)))]),
    ),
    ("select_named_res", QV, q_sel(USERS, new=True, returns=[U_ID], res_name="UserId")),
    (
        "select_clauses",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[("named", "total", ("bin", "plus", U_POINTS, ("i64", 1))), U_NICK],
            order=[(U_POINTS, "desc"), (U_NAME, "asc")],
            limit=p_("lim", "i64"),
            offset=("i64", 10),
            distinct=True,
        ),
    ),
    ("select_offset_only", QV, q_sel(USERS, new=True, returns=[U_ID], offset=("anyint", 5))),
    ("select_limit_u32", QV, q_sel(USERS, new=True, returns=[U_ID], limit=("u32", 5))),
    (
        "select_group_having",
        QV,
        q_sel(
            POSTS,
            new=True,
            returns=[P_AUTHOR, ("named", "n", ("fn", "count", ("star",))), ("named", "s", ("fn", "sum", P_LIKES))],
            group=[P_AUTHOR],
            having=("bin", "greater_than", ("fn", "count", ("star",)), ("anyint", 1)),
            order=[(("fref", "", "n"), "desc")],
        ),
    ),
    (
        "select_order_by_output",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[("named", "p2", ("bin", "multiply", U_POINTS, ("i64", 2)))],
            order=[(("fref", "", "p2"), "asc")],
        ),
    ),
    ("err_chain_plus", QV, u_sel(("chain", "plus", [U_POINTS, ("i64", 1), ("i64", 2)]))),
    ("err_cast_u32", QV, u_sel(("cast", U_POINTS, ("u32",), []))),
    ("err_cast_bool", QV, u_sel(("cast", U_POINTS, ("bool",), []))),
    (
        "divide_literals",
        QV,
        u_sel(
            ("bin", "divide", U_PRICE, ("decimal", "0.5")),
            ("bin", "divide", U_PRICE, ("decimal", "1e-400")),
            ("bin", "divide", U_POINTS, ("anyint", 3)),
            ("bin", "mod", U_POINTS, ("i64", -2)),
            ("bin", "divide", U_SCORE, ("anyfloat", 0.25)),
            ("bin", "int_divide", U_POINTS, ("u32", 2)),
        ),
    ),
    ("divide_zero_int", QV, u_sel(("bin", "divide", U_POINTS, ("anyint", 0)))),
    ("divide_zero_decimal", QV, u_sel(("bin", "divide", U_PRICE, ("decimal", "0.000")))),
    ("divide_zero_float", QV, u_sel(("bin", "divide", U_SCORE, ("anyfloat", 0.0)))),
    ("mod_zero", QV, u_sel(("bin", "mod", U_POINTS, ("i64", 0)))),
    ("int_divide_zero", QV, u_sel(("bin", "int_divide", U_POINTS, ("i32", 0)))),
    ("divide_decimal_abc", QV, u_sel(("bin", "divide", U_PRICE, ("decimal", "abc")))),
    ("divide_decimal_tiny", QV, u_sel(("bin", "divide", U_PRICE, ("decimal", "1e-330")))),
    ("err_unknown_field_quoted", QV, q_sel(USERS, new=True, returns=[("fref", "users", 'a"b\\c')])),
    ("err_unknown_local_quoted", QV, q_sel(USERS, new=True, returns=[("fref", "", "q'x\"y")])),
    ("err_assign_u64_big_to_i64", QV, ("update", "users", [("points", ("u64", 18446744073709551615))], {})),
    ("assign_u64_big", QV, ("update", "users", [("big", ("u64", 9223372036854775808))], {})),
    ("err_assign_any_int_u8_negative", QV, ("update", "users", [("tiny", ("anyint", -1))], {})),
    ("err_star_return", QV, q_sel(ONE, new=True, returns=[("star",)])),
    ("select_empty_source", QV, e_sel(("i32", 1), ("str", "x"))),
    ("select_table_id", QV, q_sel(("table_id", "one"), alias="o", returns=[("fref", "o", "x")])),
    (
        "select_subsel_source",
        QV,
        q_sel(
            (
                "subsel",
                sel(USERS, new=True, returns=[U_ID, U_NAME], where=("bin", "greater_than", U_POINTS, ("anyint", 0))),
            ),
            alias="s",
            returns=[("fref", "s", "id"), ("fref", "s", "name")],
        ),
    ),
    ("select_fetch", QV, q_sel(USERS, new=True, returns=[U_ID], order=[(U_ID, "asc")], fetch=(("i64", 5), False))),
    (
        "select_fetch_ties",
        QV,
        q_sel(USERS, new=True, returns=[U_ID], order=[(U_POINTS, "desc")], fetch=(("anyint", 3), True)),
    ),
    ("select_fetch_no_quantity", QV, q_sel(USERS, new=True, returns=[U_ID], fetch=(None, False))),
    ("select_lock_update", QV, q_sel(USERS, new=True, returns=[U_ID], lock="for_update")),
    (
        "select_lock_nowait",
        QV,
        q_sel(
            USERS, new=True, returns=[U_ID], where=("bin", "equals", U_ID, p_("id", "i64")), lock="for_update_nowait"
        ),
    ),
    ("select_lock_skip", QV, q_sel(USERS, new=True, returns=[U_ID], lock="for_update_skip_locked")),
    (
        "select_first",
        QV,
        q_sel(
            EMPTY,
            first=sel(USERS, new=True, returns=[U_ID], order=[(U_ID, "asc")], limit=("i64", 2)),
            junctions=[("union", sel(POSTS, new=True, returns=[P_AUTHOR]))],
            order=[(("fref", "", "id"), "desc")],
        ),
    ),
    (
        "select_windows",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("window", ("fn", "row_number"), ("named", "w")),
                (
                    "window",
                    ("fn", "sum", U_POINTS),
                    ("spec", "w", [], [], ("rows", ("unbounded_preceding",), ("current_row",))),
                ),
                ("window", ("fn", "rank"), ("spec", None, [U_FLAG], [(U_SCORE, "desc")], None)),
            ),
            windows=[
                ("w", None, [U_NAME], [(U_ID, "asc")], None),
                ("w2", "w", [], [], ("range", ("preceding", ("anyint", 1)), ("following", ("anyint", 2)))),
            ],
        ),
    ),
    (
        "window_frames",
        QV,
        u_sel(
            ("window", ("fn", "dense_rank"), ("spec", None, [], [(U_ID, "asc")], ("rows", ("current_row",), None))),
            (
                "window",
                ("fn", "max", U_SCORE),
                (
                    "spec",
                    None,
                    [U_FLAG, U_SMALL],
                    [(U_ID, "desc")],
                    ("rows", ("preceding", ("anyint", 3)), ("unbounded_following",)),
                ),
            ),
            (
                "window",
                ("fn", "window_value", "lag", [U_POINTS, ("anyint", 1)]),
                ("spec", None, [], [(U_ID, "asc")], None),
            ),
            ("window", ("fn", "window_value", "first_value", [U_NICK]), ("spec", None, [], [(U_ID, "asc")], None)),
            (
                "window",
                ("fn", "avg", U_POINTS),
                ("spec", None, [], [], ("range", ("unbounded_preceding",), ("unbounded_following",))),
            ),
        ),
    ),
    # ---- joins
    (
        "join_kinds",
        QV,
        q_sel(
            USERS,
            alias="u",
            returns=[
                ("fref", "u", "name"),
                ("named", "t1", ("fref", "p", "title")),
                ("named", "t2", ("fref", "q", "title")),
                ("named", "t3", ("fref", "r", "title")),
            ],
            joins=[
                ("inner", POSTS, "p", ("on", ("bin", "equals", ("fref", "p", "author"), ("fref", "u", "id")))),
                ("left", POSTS, "q", ("on", ("bin", "equals", ("fref", "q", "author"), ("fref", "u", "id")))),
                ("right", POSTS, "r", ("on", ("bin", "equals", ("fref", "r", "author"), ("fref", "u", "id")))),
            ],
        ),
    ),
    (
        "join_comma_cross",
        QV,
        q_sel(
            USERS,
            alias="u",
            returns=[("fref", "u", "id"), ("named", "pid", ("fref", "p", "id")), ("named", "ox", ("fref", "o", "x"))],
            joins=[("comma", POSTS, "p", None), ("cross", ONE, "o", None)],
        ),
    ),
    (
        "join_unaliased",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_NAME, P_TITLE],
            joins=[("inner", POSTS, None, ("on", ("bin", "equals", P_AUTHOR, U_ID)))],
        ),
    ),
    (
        "join_subsel",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME, ("named", "c", ("fref", "pc", "c"))],
            joins=[
                (
                    "left",
                    (
                        "subsel",
                        sel(
                            POSTS,
                            new=True,
                            returns=[P_AUTHOR, ("named", "c", ("fn", "count", ("star",)))],
                            group=[P_AUTHOR],
                        ),
                    ),
                    "pc",
                    ("on", ("bin", "equals", ("fref", "pc", "author"), U_ID)),
                )
            ],
        ),
    ),
    (
        "join_using_one",
        QV,
        q_sel(ONE, alias="a", returns=[("fref", "a", "x")], joins=[("inner", ONE, "b", ("using", ["x"]))]),
    ),
    (
        "join_natural_one",
        QV,
        q_sel(ONE, alias="a", returns=[("fref", "", "x")], joins=[("inner", ONE, "b", ("natural",))]),
    ),
    (
        "join_unnest",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME, ("named", "v", ("fref", "ids", "ids"))],
            joins=[
                (
                    "inner",
                    ("unnest", "ids", [("i64",)], False, []),
                    "ids",
                    ("on", ("bin", "equals", ("fref", "ids", "ids"), U_ID)),
                )
            ],
        ),
    ),
    (
        "unnest_multi",
        QV,
        q_sel(
            ("unnest", "rows", [("i64",), ("str",)], True, ["k", "v"]),
            alias="r",
            returns=[("fref", "r", "k"), ("fref", "r", "v"), ("fref", "r", "ordinality")],
        ),
    ),
    (
        "unnest_decimal",
        QV,
        q_sel(
            ("unnest", "ds", [("decimal",), ("i32",)], False, ["a", "b"]),
            alias="d",
            returns=[("fref", "d", "a"), ("fref", "d", "b")],
        ),
    ),
    # ---- junctions and bodies
    (
        "junctions_all",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            junctions=[
                ("union", sel(POSTS, new=True, returns=[P_AUTHOR])),
                ("union_all", sb(POSTS, new=True, returns=[P_ID])),
                ("intersect", sb(ONE, new=True, returns=[("named", "id", ("cast", O_X, ("i64",), []))])),
                ("intersect_all", sel(POSTS, new=True, returns=[P_ID])),
                ("except", sel(POSTS, new=True, returns=[P_AUTHOR])),
                ("except_all", sel(POSTS, new=True, returns=[P_AUTHOR])),
            ],
            order=[(("fref", "", "id"), "asc")],
            limit=("i64", 10),
        ),
    ),
    (
        "select_body_clauses",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            junctions=[
                (
                    "union",
                    sb(
                        POSTS,
                        new=True,
                        returns=[("named", "id", P_AUTHOR)],
                        where=("bin", "greater_than", P_LIKES, ("anyint", 3)),
                        group=[P_AUTHOR],
                        having=("bin", "greater_than", ("fn", "count", ("star",)), ("anyint", 1)),
                        order=[(P_AUTHOR, "desc")],
                        limit=("i64", 3),
                        offset=("i64", 1),
                        distinct=True,
                    ),
                )
            ],
        ),
    ),
    (
        "select_body_junction_nested",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            junctions=[
                (
                    "union",
                    sb(
                        POSTS,
                        new=True,
                        returns=[P_ID],
                        junctions=[("except", sb(POSTS, new=True, returns=[P_AUTHOR]))],
                        order=[(P_ID, "asc")],
                    ),
                )
            ],
        ),
    ),
    (
        "select_body_joined",
        QV,
        q_sel(
            ONE,
            new=True,
            returns=[("named", "id", ("cast", O_X, ("i64",), []))],
            junctions=[
                (
                    "union",
                    sb(
                        USERS,
                        alias="u",
                        returns=[("fref", "u", "id")],
                        joins=[
                            (
                                "inner",
                                POSTS,
                                "p",
                                ("on", ("bin", "equals", ("fref", "p", "author"), ("fref", "u", "id"))),
                            )
                        ],
                    ),
                )
            ],
        ),
    ),
    # ---- ctes
    (
        "cte_basic",
        QV,
        q_sel(
            ("table_id", "top"),
            alias="top",
            returns=[("fref", "top", "id"), ("fref", "top", "n")],
            with_=(
                False,
                [
                    (
                        "top",
                        [("id", ("i64",)), ("n", None)],
                        sel(USERS, new=True, returns=[U_ID, ("named", "n", U_NAME)], limit=("i64", 3)),
                    )
                ],
            ),
        ),
    ),
    (
        "cte_recursive",
        QV,
        q_sel(
            ("table_id", "nums"),
            alias="nums",
            returns=[("fref", "nums", "n")],
            with_=(
                True,
                [
                    (
                        "nums",
                        [("n", ("i64",))],
                        sel(
                            EMPTY,
                            returns=[("named", "n", ("i64", 1))],
                            junctions=[
                                (
                                    "union_all",
                                    sb(
                                        ("table_id", "nums"),
                                        alias="nums",
                                        returns=[("named", "n", ("bin", "plus", ("fref", "nums", "n"), ("i64", 1)))],
                                        where=("bin", "less_than", ("fref", "nums", "n"), ("i64", 10)),
                                    ),
                                )
                            ],
                        ),
                    )
                ],
            ),
        ),
    ),
    (
        "cte_two",
        QV,
        q_sel(
            ("table_id", "a"),
            alias="a",
            returns=[("fref", "a", "x"), ("named", "y", ("fref", "b", "y"))],
            joins=[
                ("inner", ("table_id", "b"), "b", ("on", ("bin", "equals", ("fref", "a", "x"), ("fref", "b", "y"))))
            ],
            with_=(
                False,
                [
                    ("a", [("x", None)], sel(ONE, new=True, returns=[O_X])),
                    (
                        "b",
                        [("y", ("i32",))],
                        sb(("table_id", "a"), alias="a", returns=[("named", "y", ("fref", "a", "x"))]),
                    ),
                ],
            ),
        ),
    ),
    # ---- literals
    (
        "literals",
        QV,
        e_sel(
            ("anyfloat", 1.5),
            ("anyfloat", 1e20),
            ("anyfloat", 0.00001),
            ("f32", 2.25),
            ("f64", 1e21),
            ("f64", 0.1),
            ("bytes", [1, 171, 255]),
            ("bytes", []),
            ("str", "it's"),
            ("str", ""),
            ("str", "back\\slash"),
            ("bool", False),
            ("bool", True),
            ("anyint", -7),
            ("u32", 4000000000),
            ("u64", 18446744073709551615),
            ("u64", 5),
            ("i16", -3),
            ("i32", 5),
            ("i64", -9000000000),
            ("decimal", "12.50"),
            ("decimal", "-0.001"),
            ("date", "2024-01-02"),
            ("time", "12:34:56"),
            ("timestamp", "2024-01-02 03:04:05"),
            ("datetime", 1700000000123456),
            ("datetime", 0),
        ),
    ),
    ("literals_null", QV, e_sel(("null", "i32"), ("null", "string"), ("null", "any_null"), ("null", "date"))),
    ("literals_float_special", QV, e_sel(("f64", 1e-7), ("f32", 3.0), ("anyfloat", 123456789.0), ("f64", -2.5e300))),
    ("literal_str_unicode", QV, e_sel(("str", "héllo 世"), ("str", "a\nb\tc"), ("str", 'q"uote'))),
    # ---- operators
    (
        "binops_arith",
        QV,
        u_sel(
            ("bin", "plus", U_POINTS, ("i64", 1)),
            ("bin", "minus", U_POINTS, ("anyint", 1)),
            ("bin", "multiply", U_SCORE, ("anyfloat", 2.0)),
            ("bin", "divide", U_SCORE, ("f64", 3.0)),
            ("bin", "int_divide", U_POINTS, ("anyint", 2)),
            ("bin", "mod", U_POINTS, ("i64", 7)),
            ("bin", "plus", U_SMALL, ("anyint", 1)),
            ("bin", "plus", ("anyint", 1), U_SMALL),
            ("bin", "plus", ("bin", "multiply", U_POINTS, ("i64", 2)), ("bin", "minus", U_POINTS, ("i64", 1))),
            ("bin", "plus", ("anyint", 1), ("anyfloat", 0.5)),
            ("bin", "multiply", U_RATIO, U_SCORE),
            ("bin", "plus", U_PRICE, ("decimal", "1.5")),
            ("bin", "plus", U_PRICE, ("anyint", 1)),
            ("bin", "plus", U_TINY, ("anyint", 1)),
            ("bin", "plus", U_BIG, U_TINY),
            ("bin", "plus", U_FLAG, ("anyint", 1)),
            ("bin", "divide", U_POINTS, U_SMALL),
        ),
    ),
    (
        "binops_bitwise",
        QV,
        u_sel(
            ("bin", "bitwise_and", U_POINTS, ("i64", 3)),
            ("bin", "bitwise_or", U_POINTS, ("anyint", 4)),
            ("bin", "bitwise_xor", U_POINTS, ("i64", 5)),
            ("bin", "bitwise_shift_left", U_POINTS, ("anyint", 1)),
            ("bin", "bitwise_shift_right", U_BIG, ("anyint", 2)),
            ("prefix", "bitwise_not", U_POINTS),
            ("prefix", "minus", U_SCORE),
            ("prefix", "minus", ("anyint", 3)),
        ),
    ),
    (
        "binops_compare",
        QV,
        u_sel(
            ("bin", "equals", U_POINTS, ("i64", 1)),
            ("bin", "not_equals", U_NAME, ("str", "x")),
            ("bin", "less_than", U_POINTS, ("anyint", 2)),
            ("bin", "less_than_equal_to", U_SCORE, ("anyfloat", 2.5)),
            ("bin", "greater_than", U_NICK, ("str", "m")),
            ("bin", "greater_than_equal_to", U_SMALL, ("i16", 2)),
            ("bin", "null_safe_equals", U_NICK, ("null", "string")),
            ("bin", "is", U_NICK, ("null", "string")),
            ("bin", "is_not", U_NICK, ("null", "string")),
            ("bin", "is", U_FLAG, ("bool", True)),
            ("bin", "is_not", U_FLAG, ("bool", False)),
            ("bin", "like", U_NAME, ("str", "a%")),
            ("bin", "regexp", U_NAME, ("str", "^a")),
            ("bin", "not_regexp", U_NAME, ("str", "^b")),
            ("bin", "equals", U_CREATED, ("timestamp", "2024-01-01 00:00:00")),
            ("bin", "less_than", U_DAY, ("date", "2024-01-01")),
            ("bin", "greater_than", U_AT, ("time", "10:00:00")),
            ("bin", "equals", U_CREATED, ("datetime", 1700000000000000)),
            ("bin", "equals", U_DATA, ("bytes", [0, 1])),
            ("bin", "equals", U_PRICE, ("decimal", "3.25")),
        ),
    ),
    (
        "binops_logic",
        QV,
        u_sel(
            ("bin", "and", U_FLAG, ("bin", "equals", U_POINTS, ("anyint", 1))),
            ("bin", "or", U_FLAG, ("bool", False)),
            ("bin", "xor", U_FLAG, ("bool", True)),
            ("prefix", "not", U_FLAG),
            ("chain", "and", [U_FLAG, ("bool", True), ("bin", "less_than", U_ID, ("anyint", 3))]),
            ("chain", "or", [U_FLAG]),
            ("chain", "and", []),
            ("fn", "and", [U_FLAG, ("bool", True)]),
            ("fn", "or", [U_FLAG, ("prefix", "not", U_FLAG)]),
            ("fn", "and", []),
            ("fn", "or", [U_FLAG]),
        ),
    ),
    (
        "in_lists",
        QV,
        u_sel(
            ("bin", "in", U_ID, ("array", [("i64", 1), ("i64", 2)])),
            ("bin", "not_in", U_NAME, ("array", [("str", "a")])),
            ("bin", "in", U_ID, ("plist", "ids", [("i64",)])),
            ("bin", "in", ("array", [U_ID, U_NAME]), ("plist", "pairs", [("i64",), ("str",)])),
            ("bin", "in", U_ID, ("subsel", sel(POSTS, new=True, returns=[P_AUTHOR]))),
            ("bin", "equals", ("array", [U_ID, U_POINTS]), ("array", [("i64", 1), ("anyint", 2)])),
            (
                "bin",
                "in",
                ("array", [U_ID, U_POINTS]),
                ("array", [("array", [("i64", 1), ("i64", 2)]), ("array", [("i64", 3), ("i64", 4)])]),
            ),
            ("bin", "in", U_PRICE, ("plist", "prices", [("decimal",)])),
            ("bin", "in", U_ID, ("plist", "ids", [("i64",)])),
            ("fn", "in_field", "names", "users", "name"),
        ),
    ),
    (
        "between_like_case",
        QV,
        u_sel(
            ("between", U_POINTS, False, ("anyint", 1), ("i64", 10)),
            ("between", U_SCORE, True, p_("lo", "f64"), p_("hi", "f64")),
            ("between", U_CREATED, False, ("timestamp", "2024-01-01 00:00:00"), ("timestamp", "2025-01-01 00:00:00")),
            ("like", U_NAME, False, ("str", "a%"), None),
            ("like", U_NICK, True, p_("pat", "str"), ("str", "!")),
            (
                "case",
                None,
                [(U_FLAG, ("str", "y")), (("bin", "less_than", U_POINTS, ("anyint", 0)), ("str", "n"))],
                ("str", "z"),
            ),
            ("case", U_POINTS, [(("i64", 1), ("i32", 10)), (("anyint", 2), ("anyint", 20))], None),
            ("case", None, [(U_FLAG, U_NICK)], ("null", "string")),
            ("case", U_NAME, [(("str", "a"), U_SCORE)], ("anyint", 0)),
        ),
    ),
    (
        "casts",
        QV,
        u_sel(
            ("cast", U_POINTS, ("str",), []),
            ("cast", U_NAME, ("i64",), []),
            ("cast", U_SCORE, ("decimal",), [10, 2]),
            ("cast", U_NAME, ("str",), [20]),
            ("cast", U_POINTS, ("f32",), []),
            ("cast", U_POINTS, ("f64",), []),
            ("cast", U_NAME, ("bytes",), [4]),
            ("cast", U_NAME, ("datetime",), []),
            ("cast", U_NAME, ("date",), []),
            ("cast", U_NAME, ("time",), []),
            ("cast", U_NICK, ("i64", "opt"), []),
            ("cast", U_FLAG, ("i64",), []),
            ("cast", U_CREATED, ("datetime",), [3]),
        ),
    ),
    (
        "misc_exprs",
        QV,
        u_sel(
            ("collate", U_NAME, "utf8mb4_bin"),
            ("paren", ("bin", "plus", U_POINTS, ("i64", 1))),
            ("extract", "year", U_CREATED),
            ("extract", "day", U_DAY),
            ("bin", "plus", U_CREATED, ("interval", ("anyint", 1), "day")),
            ("bin", "minus", U_DAY, ("interval", p_("days", "i32"), "month")),
            ("trim", None, None, U_NAME),
            ("trim", "both", ("str", "x"), U_NAME),
            ("trim", "leading", None, U_NICK),
            ("trim", "trailing", ("str", " "), U_NAME),
            ("exists", sel(POSTS, new=True, returns=[P_ID], where=("bin", "equals", P_AUTHOR, U_ID))),
            ("subsel", sel(POSTS, new=True, returns=[("fn", "max", P_LIKES)], where=("bin", "equals", P_AUTHOR, U_ID))),
            ("call", "uuid", [], ("str",), False),
            ("call", "char_length", [U_NAME], ("i64", "opt"), True),
        ),
    ),
    (
        "group_concat",
        QV,
        u_sel(
            ("group_concat", False, [U_NAME], [], None, None),
            ("group_concat", True, [U_NAME, U_NICK], [(U_ID, "desc"), (U_NAME, "asc")], ", ", ("anyint", 3)),
            ("group_concat", False, [U_NAME], [], "a'b\\c", None),
            ("group_concat", False, [U_POINTS], [], "", p_("gl", "i64")),
        ),
    ),
    # ---- helpers
    (
        "fns_aggregate",
        QV,
        u_sel(
            ("fn", "avg", U_POINTS),
            ("fn", "avg", U_SCORE),
            ("fn", "sum", U_SMALL),
            ("fn", "sum", U_SCORE),
            ("fn", "sum", U_PRICE),
            ("fn", "sum", U_BIG),
            ("fn", "max", U_NAME),
            ("fn", "min", U_CREATED),
            ("fn", "count", U_ID),
            ("fn", "count", ("star",)),
            ("fn", "count_distinct", U_NAME),
            ("fn", "avg", U_PRICE),
        ),
    ),
    (
        "fns_scalar",
        QV,
        u_sel(
            ("fn", "coalesce", [U_NICK, U_NAME]),
            ("fn", "coalesce", [U_NICK, ("null", "string")]),
            ("fn", "nullif", U_NAME, ("str", "")),
            ("fn", "str_to_str", "lower", U_NAME),
            ("fn", "str_to_str", "upper", U_NICK),
            ("fn", "length", U_NAME),
            ("fn", "length", U_DATA),
            ("fn", "abs", U_POINTS),
            ("fn", "abs", U_RATIO),
            ("fn", "abs", U_PRICE),
            ("fn", "if", U_FLAG, U_POINTS, ("anyint", 0)),
            ("fn", "if", U_FLAG, U_NICK, U_NAME),
            ("fn", "mod", [U_POINTS, ("anyint", 3)]),
            ("fn", "mod", [U_SCORE, ("anyfloat", 1.5)]),
            ("fn", "greatest_least", "greatest", [U_POINTS, U_SMALL, ("anyint", 3)]),
            ("fn", "greatest_least", "least", [U_NAME, U_NICK]),
            ("fn", "same_as_first", "round", [U_SCORE, ("anyint", 2)]),
        ),
    ),
    (
        "fns_fixed_string",
        QV,
        u_sel(
            ("fn", "fixed", "rand", [], "f64", "never"),
            ("fn", "fixed", "char_length", [U_NICK], "i64", "any_arg"),
            ("fn", "fixed", "inet_aton", [U_NAME], "u32", "always"),
            ("fn", "fixed", "ascii", [U_NICK, U_NAME], "i32", "first_arg"),
            ("fn", "fixed", "str_to_date", [U_NAME, ("str", "%Y")], "date", "any_arg_or_parsed"),
            ("fn", "string", "concat", [U_NAME, U_NICK], "any_arg"),
            ("fn", "string", "replace", [U_NAME, ("str", "a"), ("str", "b")], "never"),
            ("fn", "string", "substring", [U_NICK, ("anyint", 1), ("anyint", 2)], "first_arg"),
        ),
    ),
    (
        "fns_date",
        QV,
        u_sel(
            ("fn", "date_add", "date_add", [U_CREATED, ("interval", ("anyint", 1), "day")]),
            ("fn", "date_add", "date_sub", [U_DAY, ("interval", ("anyint", 2), "month")]),
            ("fn", "date_add", "adddate", [U_CREATED, ("interval", ("anyint", 3), "hour")]),
            ("fn", "date_add", "date_add", [("date", "2024-01-01"), ("interval", ("anyint", 1), "week")]),
        ),
    ),
    (
        "param_helpers",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            where=(
                "fn",
                "and",
                [
                    ("fn", "eq_field", "n", "users", "name"),
                    ("fn", "gt_field", "p1", "users", "points"),
                    ("fn", "gte_field", "p2", "users", "points"),
                    ("fn", "lt_field", "s1", "users", "score"),
                    ("fn", "lte_field", "s2", "users", "score"),
                    ("bin", "equals", U_NICK, ("fn", "field_param", "nick", "users", "nick")),
                ],
            ),
        ),
    ),
    (
        "params_types",
        QV,
        e_sel(
            p_("a", "bool"),
            p_("b", "bytes"),
            p_("c", "date"),
            p_("d", "datetime"),
            p_("e", "decimal"),
            p_("f", "f32"),
            p_("g", "f64"),
            p_("h", "i8"),
            p_("i", "i16"),
            p_("j", "i32"),
            p_("k", "i64"),
            p_("l", "str"),
            p_("m", "time"),
            p_("n", "u8"),
            p_("o", "u16"),
            p_("p", "u32"),
            p_("q", "u64"),
            p_("r", "i64", "opt"),
            p_("s", "decimal", "opt"),
        ),
    ),
    (
        "params_reused",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            where=("bin", "or", ("bin", "equals", U_ID, p_("x", "i64")), ("bin", "equals", U_POINTS, p_("x", "i64"))),
        ),
    ),
    (
        "params_list_reused",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            where=(
                "bin",
                "or",
                ("bin", "in", U_ID, ("plist", "ids", [("i64",)])),
                ("bin", "in", U_POINTS, ("plist", "ids", [("i64",)])),
            ),
        ),
    ),
    # ---- inserts
    (
        "insert_basic",
        QV,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", p_("title", "str")), ("likes", ("null", "i32"))],
            {},
            "none",
        ),
    ),
    (
        "insert_set_field",
        QV,
        ("insert", "posts", [("set_field", "a", "author"), ("set_field", "t", "title")], {}, "none"),
    ),
    (
        "insert_returning",
        QV,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "x"))], {"returns": [P_ID, P_TITLE]}, "one"),
    ),
    (
        "insert_ignore",
        QV,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "x"))], {"ignore": True}, "none"),
    ),
    (
        "insert_replace",
        QV,
        (
            "insert",
            "posts",
            [("id", ("i64", 4)), ("author", ("i64", 1)), ("title", ("str", "x"))],
            {"replace": True},
            "none",
        ),
    ),
    (
        "insert_dku",
        QV,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", p_("t", "str")), ("likes", ("i32", 1))],
            {
                "dku": [
                    ("likes", ("bin", "plus", P_LIKES, ("fn", "values", P_LIKES))),
                    ("author", ("fn", "values", P_AUTHOR)),
                ]
            },
            "none",
        ),
    ),
    (
        "insert_rows",
        QV,
        (
            "insert",
            "posts",
            [],
            {"rows": (["author", "title"], [[("i64", 1), ("str", "a")], [p_("a2", "i64"), p_("t2", "str")]])},
            "none",
        ),
    ),
    (
        "insert_select",
        QV,
        (
            "insert",
            "posts",
            [],
            {"select": (["author", "title"], sel(USERS, new=True, returns=[U_ID, U_NAME]))},
            "none",
        ),
    ),
    (
        "insert_named_res",
        QV,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", ("str", "x"))],
            {"returns": [P_ID, P_AUTHOR], "res_name": "NewPost"},
            "one",
        ),
    ),
    (
        "insert_values_types",
        QV,
        (
            "insert",
            "users",
            [
                ("name", ("str", "n")),
                ("points", ("anyint", 3)),
                ("score", ("anyfloat", 1.5)),
                ("small", ("anyint", 2)),
                ("flag", ("bool", True)),
                ("created", ("timestamp", "2024-01-01 00:00:00")),
                ("price", ("decimal", "1.25")),
                ("tiny", ("anyint", 255)),
                ("big", ("u64", 18446744073709551615)),
                ("ratio", ("f32", 0.5)),
                ("day", ("null", "date")),
            ],
            {},
            "none",
        ),
    ),
    # ---- updates
    (
        "update_basic",
        QV,
        (
            "update",
            "users",
            [("points", ("bin", "plus", U_POINTS, ("i64", 1))), ("nick", p_("nick", "str", "opt"))],
            {"where": ("fn", "eq_field", "id", "users", "id")},
        ),
    ),
    (
        "update_alias_order_limit",
        QV,
        (
            "update",
            "users",
            [("points", ("i64", 0))],
            {
                "alias": "u",
                "where": ("bin", "less_than", ("fref", "u", "points"), ("anyint", 0)),
                "order": [(("fref", "u", "id"), "desc")],
                "limit": ("i64", 5),
            },
        ),
    ),
    (
        "update_join",
        QV,
        (
            "update",
            "posts",
            [("title", ("fref", "u", "name"))],
            {
                "joins": [("inner", USERS, "u", ("on", ("bin", "equals", ("fref", "u", "id"), P_AUTHOR)))],
                "where": ("bin", "greater_than", ("fref", "u", "points"), ("anyint", 3)),
            },
        ),
    ),
    ("update_set_field", QV, ("update", "users", [("set_field", "nm", "name")], {})),
    # ---- deletes
    ("delete_basic", QV, ("delete", "users", {"where": ("fn", "eq_field", "id", "users", "id")}, "none")),
    ("delete_all", QV, ("delete", "one", {}, "none")),
    (
        "delete_returning",
        QV,
        (
            "delete",
            "users",
            {"where": ("bin", "less_than", U_POINTS, ("anyint", 0)), "returns": [U_ID, U_NAME]},
            "many",
        ),
    ),
    ("delete_order_limit", QV, ("delete", "users", {"order": [(U_POINTS, "asc")], "limit": ("i64", 3)}, "none")),
    (
        "delete_join_targets",
        QV,
        (
            "delete",
            "posts",
            {
                "alias": "p",
                "joins": [
                    ("inner", USERS, "u", ("on", ("bin", "equals", ("fref", "u", "id"), ("fref", "p", "author"))))
                ],
                "targets": ["p"],
                "where": ("bin", "less_than", ("fref", "u", "points"), ("anyint", 0)),
            },
            "none",
        ),
    ),
    (
        "delete_alias",
        QV,
        ("delete", "users", {"alias": "x", "where": ("bin", "equals", ("fref", "x", "id"), ("i64", 1))}, "none"),
    ),
    # ---- statements as bodies
    (
        "cte_insert_body",
        QV,
        q_sel(
            ONE,
            new=True,
            returns=[O_X],
            with_=(False, [("ins", [("x", None)], ("insert", "one", [("x", ("i32", 1))], {"returns": [O_X]}, "none"))]),
        ),
    ),
    # ---- errors
    ("err_no_returns", QV, q_sel(USERS, new=True)),
    ("err_unknown_table", QV, q_sel(("table_id", "nope"), alias="n", returns=[("fref", "nope", "x")])),
    ("err_unknown_field", QV, q_sel(USERS, new=True, returns=[("fref", "users", "nope")])),
    ("err_ambiguous_field", QV, q_sel(ONE, alias="a", returns=[("fref", "", "x")], joins=[("inner", ONE, "b", None)])),
    ("err_where_not_bool", QV, q_sel(USERS, new=True, returns=[U_ID], where=U_NAME)),
    ("err_having_not_bool", QV, q_sel(USERS, new=True, returns=[U_ID], group=[U_ID], having=("str", "x"))),
    ("err_type_mismatch", QV, u_sel(("bin", "equals", U_POINTS, U_NAME))),
    ("err_arith_string", QV, u_sel(("bin", "plus", U_NAME, ("anyint", 1)))),
    ("err_not_number", QV, u_sel(("prefix", "minus", U_NAME))),
    ("err_not_bool", QV, u_sel(("prefix", "not", U_NAME))),
    ("err_and_not_bool", QV, u_sel(("bin", "and", U_NAME, U_FLAG))),
    ("err_array_outside", QV, u_sel(("array", [("i64", 1)]))),
    ("err_array_empty", QV, u_sel(("bin", "in", U_ID, ("array", [])))),
    ("err_plist_outside", QV, u_sel(("bin", "equals", U_ID, ("plist", "ids", [("i64",)])))),
    ("err_plist_empty", QV, u_sel(("bin", "in", U_ID, ("plist", "ids", [])))),
    (
        "err_param_types",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            where=("bin", "and", ("bin", "equals", U_ID, p_("x", "i64")), ("bin", "equals", U_NAME, p_("x", "str"))),
        ),
    ),
    (
        "err_param_list_and_single",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            where=(
                "bin",
                "and",
                ("bin", "in", U_ID, ("plist", "x", [("i64",)])),
                ("bin", "equals", U_ID, p_("x", "i64")),
            ),
        ),
    ),
    (
        "err_param_single_and_list",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            where=(
                "bin",
                "and",
                ("bin", "equals", U_ID, p_("x", "i64")),
                ("bin", "in", U_ID, ("plist", "x", [("i64",)])),
            ),
        ),
    ),
    (
        "err_param_list_types",
        QV,
        q_sel(
            USERS,
            new=True,
            returns=[U_ID],
            where=(
                "bin",
                "and",
                ("bin", "in", U_ID, ("plist", "x", [("i64",)])),
                ("bin", "in", U_NAME, ("plist", "x", [("str",)])),
            ),
        ),
    ),
    ("err_limit_type", QV, q_sel(USERS, new=True, returns=[U_ID], limit=("str", "x"))),
    ("limit_negative", QV, q_sel(USERS, new=True, returns=[U_ID], limit=("anyint", -1))),
    ("err_limit_expr", QV, q_sel(USERS, new=True, returns=[U_ID], limit=("bin", "plus", ("i64", 1), ("i64", 2)))),
    ("err_offset_type", QV, q_sel(USERS, new=True, returns=[U_ID], limit=("i64", 1), offset=("f64", 1.0))),
    ("err_fetch_and_limit", QV, q_sel(USERS, new=True, returns=[U_ID], limit=("i64", 1), fetch=(("i64", 1), False))),
    ("err_fetch_ties_no_order", QV, q_sel(USERS, new=True, returns=[U_ID], fetch=(("i64", 1), True))),
    ("err_first_with_source", QV, q_sel(USERS, new=True, returns=[U_ID], first=sel(USERS, new=True, returns=[U_ID]))),
    (
        "err_junction_mismatch",
        QV,
        q_sel(USERS, new=True, returns=[U_ID], junctions=[("union", sel(USERS, new=True, returns=[U_NAME]))]),
    ),
    (
        "err_junction_width",
        QV,
        q_sel(USERS, new=True, returns=[U_ID], junctions=[("union", sel(USERS, new=True, returns=[U_ID, U_NAME]))]),
    ),
    ("err_result_no_name", QV, q_sel(USERS, new=True, returns=[U_ID, ("expr", ("bin", "plus", U_POINTS, ("i64", 1)))])),
    ("err_result_dup_name", QV, q_sel(USERS, new=True, returns=[U_ID, ("named", "id", U_POINTS)])),
    ("err_result_named_res_empty", QV, q_sel(USERS, new=True, returns=[("expr", ("i64", 1))], res_name="R")),
    ("err_subsel_no_alias", QV, q_sel(("subsel", sel(USERS, new=True, returns=[U_ID])), returns=[("fref", "", "id")])),
    ("err_unnest_no_alias", QV, q_sel(("unnest", "ids", [("i64",)], False, []), returns=[("fref", "", "ids")])),
    (
        "err_unnest_columns",
        QV,
        q_sel(("unnest", "ids", [("i64",)], False, ["a", "b"]), alias="u", returns=[("fref", "u", "a")]),
    ),
    (
        "err_unnest_dup_columns",
        QV,
        q_sel(("unnest", "ids", [("i64",), ("str",)], False, ["a", "a"]), alias="u", returns=[("fref", "u", "a")]),
    ),
    (
        "err_join_using_missing",
        QV,
        q_sel(ONE, alias="a", returns=[("fref", "a", "x")], joins=[("inner", POSTS, "b", ("using", ["x"]))]),
    ),
    (
        "err_join_on_not_bool",
        QV,
        q_sel(ONE, alias="a", returns=[("fref", "a", "x")], joins=[("inner", ONE, "b", ("on", ("str", "x")))]),
    ),
    (
        "err_cte_type",
        QV,
        q_sel(
            ("table_id", "c"),
            alias="c",
            returns=[("fref", "c", "v")],
            with_=(False, [("c", [("v", ("str",))], sel(ONE, new=True, returns=[O_X]))]),
        ),
    ),
    (
        "err_cte_columns",
        QV,
        q_sel(
            ("table_id", "c"),
            alias="c",
            returns=[("fref", "c", "v")],
            with_=(False, [("c", [("v", None), ("w", None)], sel(ONE, new=True, returns=[O_X]))]),
        ),
    ),
    ("err_case_mismatch", QV, u_sel(("case", None, [(U_FLAG, ("str", "y"))], ("anyint", 1)))),
    ("err_case_cond", QV, u_sel(("case", None, [(U_NAME, ("str", "y"))], None))),
    ("err_between_types", QV, u_sel(("between", U_POINTS, False, ("str", "a"), ("anyint", 3)))),
    ("err_like_type", QV, u_sel(("like", U_POINTS, False, ("str", "a%"), None))),
    ("err_cast_args", QV, u_sel(("cast", U_POINTS, ("i64",), [3]))),
    ("err_cast_decimal_args", QV, u_sel(("cast", U_POINTS, ("decimal",), [1, 2, 3]))),
    ("unchecked_extract_unit", QV, u_sel(("extract", "fortnight", U_CREATED))),
    ("unchecked_extract_type", QV, u_sel(("extract", "year", U_NAME))),
    ("err_interval_outside", QV, u_sel(("interval", ("anyint", 1), "day"))),
    ("unchecked_interval_unit", QV, u_sel(("bin", "plus", U_CREATED, ("interval", ("anyint", 1), "eon")))),
    ("unchecked_trim_type", QV, u_sel(("trim", None, None, U_POINTS))),
    ("unchecked_window_unknown", QV, u_sel(("window", ("fn", "rank"), ("named", "nope")))),
    (
        "unchecked_window_frame_type",
        QV,
        u_sel(
            ("window", ("fn", "rank"), ("spec", None, [], [(U_ID, "asc")], ("rows", ("preceding", ("str", "x")), None)))
        ),
    ),
    ("err_fn_sum_string", QV, u_sel(("fn", "sum", U_NAME))),
    ("err_fn_abs_string", QV, u_sel(("fn", "abs", U_NAME))),
    ("err_fn_length_number", QV, u_sel(("fn", "length", U_POINTS))),
    ("err_fn_coalesce_mismatch", QV, u_sel(("fn", "coalesce", [U_NICK, U_POINTS]))),
    ("err_fn_coalesce_empty", QV, u_sel(("fn", "coalesce", []))),
    ("err_fn_if_cond", QV, u_sel(("fn", "if", U_NAME, U_POINTS, U_POINTS))),
    ("unchecked_fn_mod_args", QV, u_sel(("fn", "mod", [U_POINTS]))),
    ("err_fn_values_outside", QV, u_sel(("fn", "values", U_POINTS))),
    (
        "unchecked_fn_date_add_type",
        QV,
        u_sel(("fn", "date_add", "date_add", [U_POINTS, ("interval", ("anyint", 1), "day")])),
    ),
    (
        "err_fn_window_value_args",
        QV,
        u_sel(("window", ("fn", "window_value", "lag", []), ("spec", None, [], [], None))),
    ),
    ("err_group_concat_limit", QV, u_sel(("group_concat", False, [U_NAME], [], None, ("str", "x")))),
    ("unchecked_decimal_literal", QV, e_sel(("decimal", "abc"))),
    ("unchecked_date_literal", QV, e_sel(("date", "2024-13-01"))),
    ("unchecked_time_literal", QV, e_sel(("time", "25:00"))),
    ("unchecked_timestamp_literal", QV, e_sel(("timestamp", "yesterday"))),
    ("err_param_mismatch", QV, u_sel(("bin", "equals", U_NAME, ("param", "c", ("i64",))))),
    (
        "err_insert_unknown_field",
        QV,
        ("insert", "posts", [("author", ("fref", "posts", "nope")), ("title", ("str", "x"))], {}, "none"),
    ),
    ("err_insert_type", QV, ("insert", "posts", [("author", ("str", "x")), ("title", ("str", "x"))], {}, "none")),
    ("err_insert_missing", QV, ("insert", "posts", [("title", ("str", "x"))], {}, "none")),
    (
        "err_insert_null_required",
        QV,
        ("insert", "posts", [("author", ("null", "i64")), ("title", ("str", "x"))], {}, "none"),
    ),
    ("err_insert_rows_width", QV, ("insert", "posts", [], {"rows": (["author", "title"], [[("i64", 1)]])}, "none")),
    (
        "err_insert_select_width",
        QV,
        ("insert", "posts", [], {"select": (["author", "title"], sel(USERS, new=True, returns=[U_ID]))}, "none"),
    ),
    (
        "err_insert_returning_count",
        QV,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "x"))], {}, "one"),
    ),
    (
        "unchecked_insert_dku_and_replace",
        QV,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", ("str", "x"))],
            {"dku": [("likes", ("i32", 1))], "replace": True},
            "none",
        ),
    ),
    (
        "err_values_outside_dku",
        QV,
        ("insert", "posts", [("author", ("fn", "values", P_AUTHOR)), ("title", ("str", "x"))], {}, "none"),
    ),
    ("err_update_unknown_field", QV, ("update", "users", [("points", ("fref", "users", "nope"))], {})),
    ("err_update_type", QV, ("update", "users", [("points", ("str", "x"))], {})),
    ("err_update_where", QV, ("update", "users", [("points", ("i64", 1))], {"where": ("str", "x")})),
    ("err_update_limit", QV, ("update", "users", [("points", ("i64", 1))], {"limit": ("str", "x")})),
    ("err_delete_where_type", QV, ("delete", "users", {"where": ("str", "x")}, "none")),
    ("err_delete_target", QV, ("delete", "users", {"targets": ["zz"]}, "none")),
    ("err_delete_returning_count", QV, ("delete", "users", {}, "one")),
    ("err_assign_u8_overflow", QV, ("update", "users", [("tiny", ("anyint", 300))], {})),
    ("err_assign_unsigned_negative", QV, ("update", "users", [("big", ("anyint", -1))], {})),
    (
        "unchecked_assign_small_computed",
        QV,
        ("update", "users", [("small", ("bin", "plus", U_POINTS, ("i64", 1)))], {}),
    ),
    ("err_assign_opt_to_required", QV, ("update", "users", [("name", U_NICK)], {})),
]

CV = [
    ("custom", "status", "Status", ("i32",)),
    ("custom", "level", "Level", ("i64", "opt")),
    ("custom", "stamp", "Stamp", ("datetime",)),
    ("table", "t"),
    ("field", "t", "s", ("ct:status",)),
    ("field", "t", "l", ("ct:level",)),
    ("field", "t", "n", ("i32",)),
    ("field", "t", "at", ("datetime",)),
    ("field", "t", "d", ("date", "opt")),
    ("field", "t", "tm", ("time",)),
    ("field", "t", "ts", ("timestamp",)),
    ("field", "t", "st", ("ct:stamp",)),
]
T_S = F("t", "s")
T_L = F("t", "l")
T_N = F("t", "n")
T_AT = F("t", "at")
T_D = F("t", "d")
T_TM = F("t", "tm")
T_TS = F("t", "ts")
T_ST = F("t", "st")
TT = ("table", "t")

QUERIES += [
    (
        "custom_types",
        CV,
        q_sel(
            TT,
            alias="t",
            returns=[
                T_S,
                T_L,
                T_ST,
                ("named", "a", ("bin", "plus", T_S, ("i32", 1))),
                ("named", "b", ("cast", T_N, ("ct:level",), [])),
                ("named", "c", ("fn", "coalesce", [T_L, ("param", "dl", ("ct:level",))])),
                ("named", "e", ("fn", "max", T_S)),
            ],
            where=(
                "chain",
                "and",
                [("bin", "equals", T_S, ("param", "ps", ("ct:status",))), ("bin", "equals", T_L, ("anyint", 2))],
            ),
        ),
    ),
    (
        "custom_in_list",
        CV,
        q_sel(TT, alias="t", returns=[T_N], where=("bin", "in", T_S, ("plist", "ss", [("ct:status",)]))),
    ),
    ("err_custom_mismatch", CV, q_sel(TT, alias="t", returns=[T_N], where=("bin", "equals", T_S, T_L))),
    ("err_custom_assign", CV, ("update", "t", [("s", ("param", "x", ("ct:level",)))], {})),
    ("err_custom_plain", CV, ("update", "t", [("s", ("param", "x", ("i32",)))], {})),
    (
        "time_types",
        CV,
        q_sel(
            TT,
            alias="t",
            returns=[
                T_AT,
                T_D,
                T_TM,
                T_TS,
                ("named", "a", ("bin", "less_than", T_AT, ("timestamp", "2024-01-01 00:00:00"))),
                ("named", "b", ("bin", "greater_than", T_TS, ("param", "since", ("datetime",)))),
                ("named", "c", ("fn", "max", T_AT)),
                ("named", "e", ("bin", "equals", T_ST, ("param", "st", ("ct:stamp",)))),
                ("named", "f", ("bin", "equals", T_D, ("date", "2024-02-29"))),
                ("named", "g", ("bin", "less_than", T_TM, ("time", "838:59:59"))),
                ("named", "h", ("bin", "equals", T_AT, T_TS)),
                ("named", "i", ("bin", "less_than", T_AT, T_D)),
                ("named", "j", ("fn", "date_add", "date_add", [T_TS, ("interval", ("anyint", 1), "second")])),
            ],
            where=("between", T_AT, False, ("datetime", 0), ("param", "until", ("datetime",))),
        ),
    ),
    ("err_time_mismatch", CV, q_sel(TT, alias="t", returns=[T_N], where=("bin", "equals", T_AT, T_TM))),
    (
        "time_insert",
        CV,
        (
            "insert",
            "t",
            [
                ("s", ("i32", 1)),
                ("l", ("null", "i32")),
                ("n", ("i32", 2)),
                ("at", ("datetime", 1000)),
                ("d", ("param", "d", ("date", "opt"))),
                ("tm", ("time", "01:02:03")),
                ("ts", ("timestamp", "2024-01-01 00:00:00")),
                ("st", ("param", "st", ("ct:stamp",))),
            ],
            {},
            "none",
        ),
    ),
]
