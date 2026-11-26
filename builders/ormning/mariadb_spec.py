"""Test cases for good_ormning_mariadb.atz, rendered into the test module (`mariadb_test.py`) and into a Rust program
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


def bounded_string(name, length=100):
    """A string field with a maximum length (keys need one)."""
    return ("str", ("max_len", length))


def auto_case(name, first, second):
    return (name, [[("table", "t"), *first], [("table", "t"), *second]])


I64_AUTO = ("i64", "auto")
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
            ("field", "t", "id", I64_AUTO),
            ("field", "t", "other", ("i32",)),
            ("pk", "t", ["other"], None),
            ("index", "t", "t_id", ["id"], False, None),
        ],
        [("field", "t", "id", I64_AUTO), ("field", "t", "other", ("i32",)), ("pk", "t", ["id"], None)],
    ),
    auto_case(
        "auto_same_name",
        [
            ("field", "t", "id", I64_AUTO),
            ("field", "t", "other", ("i32",)),
            ("index", "t", "t_key", ["id"], False, None),
        ],
        [
            ("field", "t", "id", I64_AUTO),
            ("field", "t", "other", ("i32",)),
            ("index", "t", "t_key", ["id", "other"], False, None),
        ],
    ),
    auto_case(
        "auto_drop_auto",
        [
            ("field", "t", "id", I64_AUTO),
            ("field", "t", "other", ("i32",)),
            ("index", "t", "t_id", ["id"], False, None),
        ],
        [("field", "t", "id", ("i64",)), ("field", "t", "other", ("i32",))],
    ),
    auto_case(
        "auto_drop_column",
        [
            ("field", "t", "id", I64_AUTO),
            ("field", "t", "other", ("i32",)),
            ("index", "t", "t_id", ["id"], False, None),
        ],
        [("field", "t", "other", ("i32",))],
    ),
    auto_case(
        "auto_new_column",
        [("field", "t", "other", ("i32",))],
        [("field", "t", "id", I64_AUTO), ("field", "t", "other", ("i32",)), ("pk", "t", ["id"], None)],
    ),
    auto_case(
        "auto_add_auto_new_key",
        [("field", "t", "id", ("i64",)), ("field", "t", "other", ("i32",))],
        [("field", "t", "id", I64_AUTO), ("field", "t", "other", ("i32",)), ("index", "t", "t_id", ["id"], True, None)],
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
            [("table", "bananna"), ("field", "bananna", "hizat", bounded_string("hizat"))],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", bounded_string("hizat")),
                ("pk", "bananna", ["hizat"], None),
            ],
        ],
    ),
    (
        "remove_constraint_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", bounded_string("hizat")),
                ("pk", "bananna", ["hizat"], None),
            ],
            [("table", "bananna"), ("field", "bananna", "hizat", bounded_string("hizat"))],
        ],
    ),
    (
        "rebuild_table_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", bounded_string("hizat")),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", ["hizat"], None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", bounded_string("hizat")),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", ["hizat"], None),
                ("table", "bananna_new"),
                ("field", "bananna_new", "hizat", bounded_string("hizat")),
                ("field", "bananna_new", "zomzom", ("i32",)),
                ("pk", "bananna_new", ["zomzom"], None),
            ],
            [
                ("table", "bananna", "bananna_new"),
                ("field", "bananna", "hizat", bounded_string("hizat")),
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

QUERY_VERSION = [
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


def field(table, name):
    return ("field", table, name)


USERS_ID = field("users", "id")
USERS_NAME = field("users", "name")
USERS_POINTS = field("users", "points")
USERS_NICK = field("users", "nick")
USERS_SCORE = field("users", "score")
USERS_DATA = field("users", "data")
USERS_SMALL = field("users", "small")
USERS_FLAG = field("users", "flag")
USERS_CREATED = field("users", "created")
USERS_PRICE = field("users", "price")
USERS_DAY = field("users", "day")
USERS_AT = field("users", "at")
USERS_TINY = field("users", "tiny")
USERS_BIG = field("users", "big")
USERS_RATIO = field("users", "ratio")
POSTS_ID = field("posts", "id")
POSTS_AUTHOR = field("posts", "author")
POSTS_TITLE = field("posts", "title")
POSTS_LIKES = field("posts", "likes")
POSTS_BODY = field("posts", "body")
ONE_X = field("one", "x")
USERS = ("table", "users")
POSTS = ("table", "posts")
ONE = ("table", "one")
EMPTY = ("empty",)


def inner_select(source, **clauses):
    return ("select", source, clauses)


def select_body(source, **clauses):
    return ("select_body", source, clauses)


def query_select(source, result_count="many", **clauses):
    return ("select", source, clauses, result_count)


def named(*pairs):
    return [("named", name, expression) for name, expression in pairs]


def letters(*expressions):
    return named(*[(chr(ord("a") + i), expression) for i, expression in enumerate(expressions)])


def users_select(*expressions, **clauses):
    """A select over users (aliased) returning the expressions as a, b, ..."""
    return query_select(USERS, alias="users", returns=letters(*expressions), **clauses)


def empty_select(*expressions):
    """A select without a source returning the expressions as a, b, ..."""
    return query_select(EMPTY, "one", returns=letters(*expressions))


def parameter(name, *type_):
    return ("param", name, type_)


QUERIES = [
    # ---- selects
    (
        "select_basic",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME, USERS_POINTS],
            where=("fn", "eq_field", "name_p", "users", "name"),
        ),
    ),
    (
        "select_new",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID, USERS_NAME], where=("bin", "equals", USERS_ID, ("i64", 3))),
    ),
    (
        "select_unaliased",
        QUERY_VERSION,
        query_select(USERS, returns=[USERS_NAME], order=[(USERS_ID, "asc"), (USERS_POINTS, "desc")]),
    ),
    (
        "select_single_one",
        QUERY_VERSION,
        query_select(USERS, "one", new=True, returns=[USERS_NAME], where=("fn", "field_param", "id", "users", "id")),
    ),
    (
        "select_maybe_one",
        QUERY_VERSION,
        query_select(USERS, "maybe_one", new=True, returns=[USERS_NICK], limit=("i64", 1)),
    ),
    (
        "select_return_fields",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[("fields", "users", ["id", "name", "nick"])]),
    ),
    (
        "select_return_expr_unnamed_single",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[("expr", ("bin", "plus", USERS_POINTS, ("i64", 1)))]),
    ),
    ("select_named_res", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], res_name="UserId")),
    (
        "select_clauses",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[("named", "total", ("bin", "plus", USERS_POINTS, ("i64", 1))), USERS_NICK],
            order=[(USERS_POINTS, "desc"), (USERS_NAME, "asc")],
            limit=parameter("lim", "i64"),
            offset=("i64", 10),
            distinct=True,
        ),
    ),
    ("select_offset_only", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], offset=("anyint", 5))),
    ("select_limit_u32", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], limit=("u32", 5))),
    (
        "select_group_having",
        QUERY_VERSION,
        query_select(
            POSTS,
            new=True,
            returns=[
                POSTS_AUTHOR,
                ("named", "n", ("fn", "count", ("star",))),
                ("named", "s", ("fn", "sum", POSTS_LIKES)),
            ],
            group=[POSTS_AUTHOR],
            having=("bin", "greater_than", ("fn", "count", ("star",)), ("anyint", 1)),
            order=[(("fref", "", "n"), "desc")],
        ),
    ),
    (
        "select_order_by_output",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[("named", "p2", ("bin", "multiply", USERS_POINTS, ("i64", 2)))],
            order=[(("fref", "", "p2"), "asc")],
        ),
    ),
    ("err_chain_plus", QUERY_VERSION, users_select(("chain", "plus", [USERS_POINTS, ("i64", 1), ("i64", 2)]))),
    ("err_cast_u32", QUERY_VERSION, users_select(("cast", USERS_POINTS, ("u32",), []))),
    ("err_cast_bool", QUERY_VERSION, users_select(("cast", USERS_POINTS, ("bool",), []))),
    (
        "divide_literals",
        QUERY_VERSION,
        users_select(
            ("bin", "divide", USERS_PRICE, ("decimal", "0.5")),
            ("bin", "divide", USERS_PRICE, ("decimal", "1e-400")),
            ("bin", "divide", USERS_POINTS, ("anyint", 3)),
            ("bin", "mod", USERS_POINTS, ("i64", -2)),
            ("bin", "divide", USERS_SCORE, ("anyfloat", 0.25)),
            ("bin", "int_divide", USERS_POINTS, ("u32", 2)),
        ),
    ),
    ("divide_zero_int", QUERY_VERSION, users_select(("bin", "divide", USERS_POINTS, ("anyint", 0)))),
    ("divide_zero_decimal", QUERY_VERSION, users_select(("bin", "divide", USERS_PRICE, ("decimal", "0.000")))),
    ("divide_zero_float", QUERY_VERSION, users_select(("bin", "divide", USERS_SCORE, ("anyfloat", 0.0)))),
    ("mod_zero", QUERY_VERSION, users_select(("bin", "mod", USERS_POINTS, ("i64", 0)))),
    ("int_divide_zero", QUERY_VERSION, users_select(("bin", "int_divide", USERS_POINTS, ("i32", 0)))),
    ("divide_decimal_abc", QUERY_VERSION, users_select(("bin", "divide", USERS_PRICE, ("decimal", "abc")))),
    ("divide_decimal_tiny", QUERY_VERSION, users_select(("bin", "divide", USERS_PRICE, ("decimal", "1e-330")))),
    ("err_unknown_field_quoted", QUERY_VERSION, query_select(USERS, new=True, returns=[("fref", "users", 'a"b\\c')])),
    ("err_unknown_local_quoted", QUERY_VERSION, query_select(USERS, new=True, returns=[("fref", "", "q'x\"y")])),
    ("err_assign_u64_big_to_i64", QUERY_VERSION, ("update", "users", [("points", ("u64", 18446744073709551615))], {})),
    ("assign_u64_big", QUERY_VERSION, ("update", "users", [("big", ("u64", 9223372036854775808))], {})),
    ("err_assign_any_int_u8_negative", QUERY_VERSION, ("update", "users", [("tiny", ("anyint", -1))], {})),
    ("err_star_return", QUERY_VERSION, query_select(ONE, new=True, returns=[("star",)])),
    ("select_empty_source", QUERY_VERSION, empty_select(("i32", 1), ("str", "x"))),
    ("select_table_id", QUERY_VERSION, query_select(("table_id", "one"), alias="o", returns=[("fref", "o", "x")])),
    (
        "select_subsel_source",
        QUERY_VERSION,
        query_select(
            (
                "subsel",
                inner_select(
                    USERS,
                    new=True,
                    returns=[USERS_ID, USERS_NAME],
                    where=("bin", "greater_than", USERS_POINTS, ("anyint", 0)),
                ),
            ),
            alias="s",
            returns=[("fref", "s", "id"), ("fref", "s", "name")],
        ),
    ),
    (
        "select_fetch",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], order=[(USERS_ID, "asc")], fetch=(("i64", 5), False)),
    ),
    (
        "select_fetch_ties",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], order=[(USERS_POINTS, "desc")], fetch=(("anyint", 3), True)),
    ),
    ("select_fetch_no_quantity", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], fetch=(None, False))),
    ("select_lock_update", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], lock="for_update")),
    (
        "select_lock_nowait",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=("bin", "equals", USERS_ID, parameter("id", "i64")),
            lock="for_update_nowait",
        ),
    ),
    (
        "select_lock_skip",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], lock="for_update_skip_locked"),
    ),
    (
        "select_first",
        QUERY_VERSION,
        query_select(
            EMPTY,
            first=inner_select(USERS, new=True, returns=[USERS_ID], order=[(USERS_ID, "asc")], limit=("i64", 2)),
            junctions=[("union", inner_select(POSTS, new=True, returns=[POSTS_AUTHOR]))],
            order=[(("fref", "", "id"), "desc")],
        ),
    ),
    (
        "select_windows",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("window", ("fn", "row_number"), ("named", "w")),
                (
                    "window",
                    ("fn", "sum", USERS_POINTS),
                    ("spec", "w", [], [], ("rows", ("unbounded_preceding",), ("current_row",))),
                ),
                ("window", ("fn", "rank"), ("spec", None, [USERS_FLAG], [(USERS_SCORE, "desc")], None)),
            ),
            windows=[
                ("w", None, [USERS_NAME], [(USERS_ID, "asc")], None),
                ("w2", "w", [], [], ("range", ("preceding", ("anyint", 1)), ("following", ("anyint", 2)))),
            ],
        ),
    ),
    (
        "window_frames",
        QUERY_VERSION,
        users_select(
            ("window", ("fn", "dense_rank"), ("spec", None, [], [(USERS_ID, "asc")], ("rows", ("current_row",), None))),
            (
                "window",
                ("fn", "max", USERS_SCORE),
                (
                    "spec",
                    None,
                    [USERS_FLAG, USERS_SMALL],
                    [(USERS_ID, "desc")],
                    ("rows", ("preceding", ("anyint", 3)), ("unbounded_following",)),
                ),
            ),
            (
                "window",
                ("fn", "window_value", "lag", [USERS_POINTS, ("anyint", 1)]),
                ("spec", None, [], [(USERS_ID, "asc")], None),
            ),
            (
                "window",
                ("fn", "window_value", "first_value", [USERS_NICK]),
                ("spec", None, [], [(USERS_ID, "asc")], None),
            ),
            (
                "window",
                ("fn", "avg", USERS_POINTS),
                ("spec", None, [], [], ("range", ("unbounded_preceding",), ("unbounded_following",))),
            ),
        ),
    ),
    # ---- joins
    (
        "join_kinds",
        QUERY_VERSION,
        query_select(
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
        QUERY_VERSION,
        query_select(
            USERS,
            alias="u",
            returns=[("fref", "u", "id"), ("named", "pid", ("fref", "p", "id")), ("named", "ox", ("fref", "o", "x"))],
            joins=[("comma", POSTS, "p", None), ("cross", ONE, "o", None)],
        ),
    ),
    (
        "join_unaliased",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_NAME, POSTS_TITLE],
            joins=[("inner", POSTS, None, ("on", ("bin", "equals", POSTS_AUTHOR, USERS_ID)))],
        ),
    ),
    (
        "join_subsel",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME, ("named", "c", ("fref", "pc", "c"))],
            joins=[
                (
                    "left",
                    (
                        "subsel",
                        inner_select(
                            POSTS,
                            new=True,
                            returns=[POSTS_AUTHOR, ("named", "c", ("fn", "count", ("star",)))],
                            group=[POSTS_AUTHOR],
                        ),
                    ),
                    "pc",
                    ("on", ("bin", "equals", ("fref", "pc", "author"), USERS_ID)),
                )
            ],
        ),
    ),
    (
        "join_using_one",
        QUERY_VERSION,
        query_select(ONE, alias="a", returns=[("fref", "a", "x")], joins=[("inner", ONE, "b", ("using", ["x"]))]),
    ),
    (
        "join_natural_one",
        QUERY_VERSION,
        query_select(ONE, alias="a", returns=[("fref", "", "x")], joins=[("inner", ONE, "b", ("natural",))]),
    ),
    (
        "join_unnest",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME, ("named", "v", ("fref", "ids", "ids"))],
            joins=[
                (
                    "inner",
                    ("unnest", "ids", [("i64",)], False, []),
                    "ids",
                    ("on", ("bin", "equals", ("fref", "ids", "ids"), USERS_ID)),
                )
            ],
        ),
    ),
    (
        "unnest_multi",
        QUERY_VERSION,
        query_select(
            ("unnest", "rows", [("i64",), ("str",)], True, ["k", "v"]),
            alias="r",
            returns=[("fref", "r", "k"), ("fref", "r", "v"), ("fref", "r", "ordinality")],
        ),
    ),
    (
        "unnest_decimal",
        QUERY_VERSION,
        query_select(
            ("unnest", "ds", [("decimal",), ("i32",)], False, ["a", "b"]),
            alias="d",
            returns=[("fref", "d", "a"), ("fref", "d", "b")],
        ),
    ),
    # ---- junctions and bodies
    (
        "junctions_all",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            junctions=[
                ("union", inner_select(POSTS, new=True, returns=[POSTS_AUTHOR])),
                ("union_all", select_body(POSTS, new=True, returns=[POSTS_ID])),
                ("intersect", select_body(ONE, new=True, returns=[("named", "id", ("cast", ONE_X, ("i64",), []))])),
                ("intersect_all", inner_select(POSTS, new=True, returns=[POSTS_ID])),
                ("except", inner_select(POSTS, new=True, returns=[POSTS_AUTHOR])),
                ("except_all", inner_select(POSTS, new=True, returns=[POSTS_AUTHOR])),
            ],
            order=[(("fref", "", "id"), "asc")],
            limit=("i64", 10),
        ),
    ),
    (
        "select_body_clauses",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            junctions=[
                (
                    "union",
                    select_body(
                        POSTS,
                        new=True,
                        returns=[("named", "id", POSTS_AUTHOR)],
                        where=("bin", "greater_than", POSTS_LIKES, ("anyint", 3)),
                        group=[POSTS_AUTHOR],
                        having=("bin", "greater_than", ("fn", "count", ("star",)), ("anyint", 1)),
                        order=[(POSTS_AUTHOR, "desc")],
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
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            junctions=[
                (
                    "union",
                    select_body(
                        POSTS,
                        new=True,
                        returns=[POSTS_ID],
                        junctions=[("except", select_body(POSTS, new=True, returns=[POSTS_AUTHOR]))],
                        order=[(POSTS_ID, "asc")],
                    ),
                )
            ],
        ),
    ),
    (
        "select_body_joined",
        QUERY_VERSION,
        query_select(
            ONE,
            new=True,
            returns=[("named", "id", ("cast", ONE_X, ("i64",), []))],
            junctions=[
                (
                    "union",
                    select_body(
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
        QUERY_VERSION,
        query_select(
            ("table_id", "top"),
            alias="top",
            returns=[("fref", "top", "id"), ("fref", "top", "n")],
            with_=(
                False,
                [
                    (
                        "top",
                        [("id", ("i64",)), ("n", None)],
                        inner_select(USERS, new=True, returns=[USERS_ID, ("named", "n", USERS_NAME)], limit=("i64", 3)),
                    )
                ],
            ),
        ),
    ),
    (
        "cte_recursive",
        QUERY_VERSION,
        query_select(
            ("table_id", "nums"),
            alias="nums",
            returns=[("fref", "nums", "n")],
            with_=(
                True,
                [
                    (
                        "nums",
                        [("n", ("i64",))],
                        inner_select(
                            EMPTY,
                            returns=[("named", "n", ("i64", 1))],
                            junctions=[
                                (
                                    "union_all",
                                    select_body(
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
        QUERY_VERSION,
        query_select(
            ("table_id", "a"),
            alias="a",
            returns=[("fref", "a", "x"), ("named", "y", ("fref", "b", "y"))],
            joins=[
                ("inner", ("table_id", "b"), "b", ("on", ("bin", "equals", ("fref", "a", "x"), ("fref", "b", "y"))))
            ],
            with_=(
                False,
                [
                    ("a", [("x", None)], inner_select(ONE, new=True, returns=[ONE_X])),
                    (
                        "b",
                        [("y", ("i32",))],
                        select_body(("table_id", "a"), alias="a", returns=[("named", "y", ("fref", "a", "x"))]),
                    ),
                ],
            ),
        ),
    ),
    # ---- literals
    (
        "literals",
        QUERY_VERSION,
        empty_select(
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
    (
        "literals_null",
        QUERY_VERSION,
        empty_select(("null", "i32"), ("null", "string"), ("null", "any_null"), ("null", "date")),
    ),
    (
        "literals_float_special",
        QUERY_VERSION,
        empty_select(("f64", 1e-7), ("f32", 3.0), ("anyfloat", 123456789.0), ("f64", -2.5e300)),
    ),
    ("literal_str_unicode", QUERY_VERSION, empty_select(("str", "héllo 世"), ("str", "a\nb\tc"), ("str", 'q"uote'))),
    # ---- operators
    (
        "binops_arith",
        QUERY_VERSION,
        users_select(
            ("bin", "plus", USERS_POINTS, ("i64", 1)),
            ("bin", "minus", USERS_POINTS, ("anyint", 1)),
            ("bin", "multiply", USERS_SCORE, ("anyfloat", 2.0)),
            ("bin", "divide", USERS_SCORE, ("f64", 3.0)),
            ("bin", "int_divide", USERS_POINTS, ("anyint", 2)),
            ("bin", "mod", USERS_POINTS, ("i64", 7)),
            ("bin", "plus", USERS_SMALL, ("anyint", 1)),
            ("bin", "plus", ("anyint", 1), USERS_SMALL),
            ("bin", "plus", ("bin", "multiply", USERS_POINTS, ("i64", 2)), ("bin", "minus", USERS_POINTS, ("i64", 1))),
            ("bin", "plus", ("anyint", 1), ("anyfloat", 0.5)),
            ("bin", "multiply", USERS_RATIO, USERS_SCORE),
            ("bin", "plus", USERS_PRICE, ("decimal", "1.5")),
            ("bin", "plus", USERS_PRICE, ("anyint", 1)),
            ("bin", "plus", USERS_TINY, ("anyint", 1)),
            ("bin", "plus", USERS_BIG, USERS_TINY),
            ("bin", "plus", USERS_FLAG, ("anyint", 1)),
            ("bin", "divide", USERS_POINTS, USERS_SMALL),
        ),
    ),
    (
        "binops_bitwise",
        QUERY_VERSION,
        users_select(
            ("bin", "bitwise_and", USERS_POINTS, ("i64", 3)),
            ("bin", "bitwise_or", USERS_POINTS, ("anyint", 4)),
            ("bin", "bitwise_xor", USERS_POINTS, ("i64", 5)),
            ("bin", "bitwise_shift_left", USERS_POINTS, ("anyint", 1)),
            ("bin", "bitwise_shift_right", USERS_BIG, ("anyint", 2)),
            ("prefix", "bitwise_not", USERS_POINTS),
            ("prefix", "minus", USERS_SCORE),
            ("prefix", "minus", ("anyint", 3)),
        ),
    ),
    (
        "binops_compare",
        QUERY_VERSION,
        users_select(
            ("bin", "equals", USERS_POINTS, ("i64", 1)),
            ("bin", "not_equals", USERS_NAME, ("str", "x")),
            ("bin", "less_than", USERS_POINTS, ("anyint", 2)),
            ("bin", "less_than_equal_to", USERS_SCORE, ("anyfloat", 2.5)),
            ("bin", "greater_than", USERS_NICK, ("str", "m")),
            ("bin", "greater_than_equal_to", USERS_SMALL, ("i16", 2)),
            ("bin", "null_safe_equals", USERS_NICK, ("null", "string")),
            ("bin", "is", USERS_NICK, ("null", "string")),
            ("bin", "is_not", USERS_NICK, ("null", "string")),
            ("bin", "is", USERS_FLAG, ("bool", True)),
            ("bin", "is_not", USERS_FLAG, ("bool", False)),
            ("bin", "like", USERS_NAME, ("str", "a%")),
            ("bin", "regexp", USERS_NAME, ("str", "^a")),
            ("bin", "not_regexp", USERS_NAME, ("str", "^b")),
            ("bin", "equals", USERS_CREATED, ("timestamp", "2024-01-01 00:00:00")),
            ("bin", "less_than", USERS_DAY, ("date", "2024-01-01")),
            ("bin", "greater_than", USERS_AT, ("time", "10:00:00")),
            ("bin", "equals", USERS_CREATED, ("datetime", 1700000000000000)),
            ("bin", "equals", USERS_DATA, ("bytes", [0, 1])),
            ("bin", "equals", USERS_PRICE, ("decimal", "3.25")),
        ),
    ),
    (
        "binops_logic",
        QUERY_VERSION,
        users_select(
            ("bin", "and", USERS_FLAG, ("bin", "equals", USERS_POINTS, ("anyint", 1))),
            ("bin", "or", USERS_FLAG, ("bool", False)),
            ("bin", "xor", USERS_FLAG, ("bool", True)),
            ("prefix", "not", USERS_FLAG),
            ("chain", "and", [USERS_FLAG, ("bool", True), ("bin", "less_than", USERS_ID, ("anyint", 3))]),
            ("chain", "or", [USERS_FLAG]),
            ("chain", "and", []),
            ("fn", "and", [USERS_FLAG, ("bool", True)]),
            ("fn", "or", [USERS_FLAG, ("prefix", "not", USERS_FLAG)]),
            ("fn", "and", []),
            ("fn", "or", [USERS_FLAG]),
        ),
    ),
    (
        "in_lists",
        QUERY_VERSION,
        users_select(
            ("bin", "in", USERS_ID, ("array", [("i64", 1), ("i64", 2)])),
            ("bin", "not_in", USERS_NAME, ("array", [("str", "a")])),
            ("bin", "in", USERS_ID, ("plist", "ids", [("i64",)])),
            ("bin", "in", ("array", [USERS_ID, USERS_NAME]), ("plist", "pairs", [("i64",), ("str",)])),
            ("bin", "in", USERS_ID, ("subsel", inner_select(POSTS, new=True, returns=[POSTS_AUTHOR]))),
            ("bin", "equals", ("array", [USERS_ID, USERS_POINTS]), ("array", [("i64", 1), ("anyint", 2)])),
            (
                "bin",
                "in",
                ("array", [USERS_ID, USERS_POINTS]),
                ("array", [("array", [("i64", 1), ("i64", 2)]), ("array", [("i64", 3), ("i64", 4)])]),
            ),
            ("bin", "in", USERS_PRICE, ("plist", "prices", [("decimal",)])),
            ("bin", "in", USERS_ID, ("plist", "ids", [("i64",)])),
            ("fn", "in_field", "names", "users", "name"),
        ),
    ),
    (
        "between_like_case",
        QUERY_VERSION,
        users_select(
            ("between", USERS_POINTS, False, ("anyint", 1), ("i64", 10)),
            ("between", USERS_SCORE, True, parameter("lo", "f64"), parameter("hi", "f64")),
            (
                "between",
                USERS_CREATED,
                False,
                ("timestamp", "2024-01-01 00:00:00"),
                ("timestamp", "2025-01-01 00:00:00"),
            ),
            ("like", USERS_NAME, False, ("str", "a%"), None),
            ("like", USERS_NICK, True, parameter("pat", "str"), ("str", "!")),
            (
                "case",
                None,
                [(USERS_FLAG, ("str", "y")), (("bin", "less_than", USERS_POINTS, ("anyint", 0)), ("str", "n"))],
                ("str", "z"),
            ),
            ("case", USERS_POINTS, [(("i64", 1), ("i32", 10)), (("anyint", 2), ("anyint", 20))], None),
            ("case", None, [(USERS_FLAG, USERS_NICK)], ("null", "string")),
            ("case", USERS_NAME, [(("str", "a"), USERS_SCORE)], ("anyint", 0)),
        ),
    ),
    (
        "casts",
        QUERY_VERSION,
        users_select(
            ("cast", USERS_POINTS, ("str",), []),
            ("cast", USERS_NAME, ("i64",), []),
            ("cast", USERS_SCORE, ("decimal",), [10, 2]),
            ("cast", USERS_NAME, ("str",), [20]),
            ("cast", USERS_POINTS, ("f32",), []),
            ("cast", USERS_POINTS, ("f64",), []),
            ("cast", USERS_NAME, ("bytes",), [4]),
            ("cast", USERS_NAME, ("datetime",), []),
            ("cast", USERS_NAME, ("date",), []),
            ("cast", USERS_NAME, ("time",), []),
            ("cast", USERS_NICK, ("i64", "opt"), []),
            ("cast", USERS_FLAG, ("i64",), []),
            ("cast", USERS_CREATED, ("datetime",), [3]),
        ),
    ),
    (
        "misc_exprs",
        QUERY_VERSION,
        users_select(
            ("collate", USERS_NAME, "utf8mb4_bin"),
            ("paren", ("bin", "plus", USERS_POINTS, ("i64", 1))),
            ("extract", "year", USERS_CREATED),
            ("extract", "day", USERS_DAY),
            ("bin", "plus", USERS_CREATED, ("interval", ("anyint", 1), "day")),
            ("bin", "minus", USERS_DAY, ("interval", parameter("days", "i32"), "month")),
            ("trim", None, None, USERS_NAME),
            ("trim", "both", ("str", "x"), USERS_NAME),
            ("trim", "leading", None, USERS_NICK),
            ("trim", "trailing", ("str", " "), USERS_NAME),
            (
                "exists",
                inner_select(POSTS, new=True, returns=[POSTS_ID], where=("bin", "equals", POSTS_AUTHOR, USERS_ID)),
            ),
            (
                "subsel",
                inner_select(
                    POSTS,
                    new=True,
                    returns=[("fn", "max", POSTS_LIKES)],
                    where=("bin", "equals", POSTS_AUTHOR, USERS_ID),
                ),
            ),
            ("call", "uuid", [], ("str",), False),
            ("call", "char_length", [USERS_NAME], ("i64", "opt"), True),
        ),
    ),
    (
        "group_concat",
        QUERY_VERSION,
        users_select(
            ("group_concat", False, [USERS_NAME], [], None, None),
            (
                "group_concat",
                True,
                [USERS_NAME, USERS_NICK],
                [(USERS_ID, "desc"), (USERS_NAME, "asc")],
                ", ",
                ("anyint", 3),
            ),
            ("group_concat", False, [USERS_NAME], [], "a'b\\c", None),
            ("group_concat", False, [USERS_POINTS], [], "", parameter("gl", "i64")),
        ),
    ),
    # ---- helpers
    (
        "fns_aggregate",
        QUERY_VERSION,
        users_select(
            ("fn", "avg", USERS_POINTS),
            ("fn", "avg", USERS_SCORE),
            ("fn", "sum", USERS_SMALL),
            ("fn", "sum", USERS_SCORE),
            ("fn", "sum", USERS_PRICE),
            ("fn", "sum", USERS_BIG),
            ("fn", "max", USERS_NAME),
            ("fn", "min", USERS_CREATED),
            ("fn", "count", USERS_ID),
            ("fn", "count", ("star",)),
            ("fn", "count_distinct", USERS_NAME),
            ("fn", "avg", USERS_PRICE),
        ),
    ),
    (
        "fns_scalar",
        QUERY_VERSION,
        users_select(
            ("fn", "coalesce", [USERS_NICK, USERS_NAME]),
            ("fn", "coalesce", [USERS_NICK, ("null", "string")]),
            ("fn", "nullif", USERS_NAME, ("str", "")),
            ("fn", "str_to_str", "lower", USERS_NAME),
            ("fn", "str_to_str", "upper", USERS_NICK),
            ("fn", "length", USERS_NAME),
            ("fn", "length", USERS_DATA),
            ("fn", "abs", USERS_POINTS),
            ("fn", "abs", USERS_RATIO),
            ("fn", "abs", USERS_PRICE),
            ("fn", "if", USERS_FLAG, USERS_POINTS, ("anyint", 0)),
            ("fn", "if", USERS_FLAG, USERS_NICK, USERS_NAME),
            ("fn", "mod", [USERS_POINTS, ("anyint", 3)]),
            ("fn", "mod", [USERS_SCORE, ("anyfloat", 1.5)]),
            ("fn", "greatest_least", "greatest", [USERS_POINTS, USERS_SMALL, ("anyint", 3)]),
            ("fn", "greatest_least", "least", [USERS_NAME, USERS_NICK]),
            ("fn", "same_as_first", "round", [USERS_SCORE, ("anyint", 2)]),
        ),
    ),
    (
        "fns_fixed_string",
        QUERY_VERSION,
        users_select(
            ("fn", "fixed", "rand", [], "f64", "never"),
            ("fn", "fixed", "char_length", [USERS_NICK], "i64", "any_arg"),
            ("fn", "fixed", "inet_aton", [USERS_NAME], "u32", "always"),
            ("fn", "fixed", "ascii", [USERS_NICK, USERS_NAME], "i32", "first_arg"),
            ("fn", "fixed", "str_to_date", [USERS_NAME, ("str", "%Y")], "date", "any_arg_or_parsed"),
            ("fn", "string", "concat", [USERS_NAME, USERS_NICK], "any_arg"),
            ("fn", "string", "replace", [USERS_NAME, ("str", "a"), ("str", "b")], "never"),
            ("fn", "string", "substring", [USERS_NICK, ("anyint", 1), ("anyint", 2)], "first_arg"),
        ),
    ),
    (
        "fns_date",
        QUERY_VERSION,
        users_select(
            ("fn", "date_add", "date_add", [USERS_CREATED, ("interval", ("anyint", 1), "day")]),
            ("fn", "date_add", "date_sub", [USERS_DAY, ("interval", ("anyint", 2), "month")]),
            ("fn", "date_add", "adddate", [USERS_CREATED, ("interval", ("anyint", 3), "hour")]),
            ("fn", "date_add", "date_add", [("date", "2024-01-01"), ("interval", ("anyint", 1), "week")]),
        ),
    ),
    (
        "param_helpers",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=(
                "fn",
                "and",
                [
                    ("fn", "eq_field", "n", "users", "name"),
                    ("fn", "gt_field", "p1", "users", "points"),
                    ("fn", "gte_field", "p2", "users", "points"),
                    ("fn", "lt_field", "s1", "users", "score"),
                    ("fn", "lte_field", "s2", "users", "score"),
                    ("bin", "equals", USERS_NICK, ("fn", "field_param", "nick", "users", "nick")),
                ],
            ),
        ),
    ),
    (
        "params_types",
        QUERY_VERSION,
        empty_select(
            parameter("a", "bool"),
            parameter("b", "bytes"),
            parameter("c", "date"),
            parameter("d", "datetime"),
            parameter("e", "decimal"),
            parameter("f", "f32"),
            parameter("g", "f64"),
            parameter("h", "i8"),
            parameter("i", "i16"),
            parameter("j", "i32"),
            parameter("k", "i64"),
            parameter("l", "str"),
            parameter("m", "time"),
            parameter("n", "u8"),
            parameter("o", "u16"),
            parameter("p", "u32"),
            parameter("q", "u64"),
            parameter("r", "i64", "opt"),
            parameter("s", "decimal", "opt"),
        ),
    ),
    (
        "params_reused",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=(
                "bin",
                "or",
                ("bin", "equals", USERS_ID, parameter("x", "i64")),
                ("bin", "equals", USERS_POINTS, parameter("x", "i64")),
            ),
        ),
    ),
    (
        "params_list_reused",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=(
                "bin",
                "or",
                ("bin", "in", USERS_ID, ("plist", "ids", [("i64",)])),
                ("bin", "in", USERS_POINTS, ("plist", "ids", [("i64",)])),
            ),
        ),
    ),
    # ---- inserts
    (
        "insert_basic",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", parameter("title", "str")), ("likes", ("null", "i32"))],
            {},
            "none",
        ),
    ),
    (
        "insert_set_field",
        QUERY_VERSION,
        ("insert", "posts", [("set_field", "a", "author"), ("set_field", "t", "title")], {}, "none"),
    ),
    (
        "insert_returning",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", ("str", "x"))],
            {"returns": [POSTS_ID, POSTS_TITLE]},
            "one",
        ),
    ),
    (
        "insert_ignore",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "x"))], {"ignore": True}, "none"),
    ),
    (
        "insert_replace",
        QUERY_VERSION,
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
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", parameter("t", "str")), ("likes", ("i32", 1))],
            {
                "dku": [
                    ("likes", ("bin", "plus", POSTS_LIKES, ("fn", "values", POSTS_LIKES))),
                    ("author", ("fn", "values", POSTS_AUTHOR)),
                ]
            },
            "none",
        ),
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
                    [[("i64", 1), ("str", "a")], [parameter("a2", "i64"), parameter("t2", "str")]],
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
            {"select": (["author", "title"], inner_select(USERS, new=True, returns=[USERS_ID, USERS_NAME]))},
            "none",
        ),
    ),
    (
        "insert_named_res",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", ("str", "x"))],
            {"returns": [POSTS_ID, POSTS_AUTHOR], "res_name": "NewPost"},
            "one",
        ),
    ),
    (
        "insert_values_types",
        QUERY_VERSION,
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
        QUERY_VERSION,
        (
            "update",
            "users",
            [("points", ("bin", "plus", USERS_POINTS, ("i64", 1))), ("nick", parameter("nick", "str", "opt"))],
            {"where": ("fn", "eq_field", "id", "users", "id")},
        ),
    ),
    (
        "update_alias_order_limit",
        QUERY_VERSION,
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
        QUERY_VERSION,
        (
            "update",
            "posts",
            [("title", ("fref", "u", "name"))],
            {
                "joins": [("inner", USERS, "u", ("on", ("bin", "equals", ("fref", "u", "id"), POSTS_AUTHOR)))],
                "where": ("bin", "greater_than", ("fref", "u", "points"), ("anyint", 3)),
            },
        ),
    ),
    ("update_set_field", QUERY_VERSION, ("update", "users", [("set_field", "nm", "name")], {})),
    # ---- deletes
    ("delete_basic", QUERY_VERSION, ("delete", "users", {"where": ("fn", "eq_field", "id", "users", "id")}, "none")),
    ("delete_all", QUERY_VERSION, ("delete", "one", {}, "none")),
    (
        "delete_returning",
        QUERY_VERSION,
        (
            "delete",
            "users",
            {"where": ("bin", "less_than", USERS_POINTS, ("anyint", 0)), "returns": [USERS_ID, USERS_NAME]},
            "many",
        ),
    ),
    (
        "delete_order_limit",
        QUERY_VERSION,
        ("delete", "users", {"order": [(USERS_POINTS, "asc")], "limit": ("i64", 3)}, "none"),
    ),
    (
        "delete_join_targets",
        QUERY_VERSION,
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
        QUERY_VERSION,
        ("delete", "users", {"alias": "x", "where": ("bin", "equals", ("fref", "x", "id"), ("i64", 1))}, "none"),
    ),
    # ---- statements as bodies
    (
        "cte_insert_body",
        QUERY_VERSION,
        query_select(
            ONE,
            new=True,
            returns=[ONE_X],
            with_=(
                False,
                [("ins", [("x", None)], ("insert", "one", [("x", ("i32", 1))], {"returns": [ONE_X]}, "none"))],
            ),
        ),
    ),
    # ---- errors
    ("err_no_returns", QUERY_VERSION, query_select(USERS, new=True)),
    (
        "err_unknown_table",
        QUERY_VERSION,
        query_select(("table_id", "nope"), alias="n", returns=[("fref", "nope", "x")]),
    ),
    ("err_unknown_field", QUERY_VERSION, query_select(USERS, new=True, returns=[("fref", "users", "nope")])),
    (
        "err_ambiguous_field",
        QUERY_VERSION,
        query_select(ONE, alias="a", returns=[("fref", "", "x")], joins=[("inner", ONE, "b", None)]),
    ),
    ("err_where_not_bool", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], where=USERS_NAME)),
    (
        "err_having_not_bool",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], group=[USERS_ID], having=("str", "x")),
    ),
    ("err_type_mismatch", QUERY_VERSION, users_select(("bin", "equals", USERS_POINTS, USERS_NAME))),
    ("err_arith_string", QUERY_VERSION, users_select(("bin", "plus", USERS_NAME, ("anyint", 1)))),
    ("err_not_number", QUERY_VERSION, users_select(("prefix", "minus", USERS_NAME))),
    ("err_not_bool", QUERY_VERSION, users_select(("prefix", "not", USERS_NAME))),
    ("err_and_not_bool", QUERY_VERSION, users_select(("bin", "and", USERS_NAME, USERS_FLAG))),
    ("err_array_outside", QUERY_VERSION, users_select(("array", [("i64", 1)]))),
    ("err_array_empty", QUERY_VERSION, users_select(("bin", "in", USERS_ID, ("array", [])))),
    ("err_plist_outside", QUERY_VERSION, users_select(("bin", "equals", USERS_ID, ("plist", "ids", [("i64",)])))),
    ("err_plist_empty", QUERY_VERSION, users_select(("bin", "in", USERS_ID, ("plist", "ids", [])))),
    (
        "err_param_types",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=(
                "bin",
                "and",
                ("bin", "equals", USERS_ID, parameter("x", "i64")),
                ("bin", "equals", USERS_NAME, parameter("x", "str")),
            ),
        ),
    ),
    (
        "err_param_list_and_single",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=(
                "bin",
                "and",
                ("bin", "in", USERS_ID, ("plist", "x", [("i64",)])),
                ("bin", "equals", USERS_ID, parameter("x", "i64")),
            ),
        ),
    ),
    (
        "err_param_single_and_list",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=(
                "bin",
                "and",
                ("bin", "equals", USERS_ID, parameter("x", "i64")),
                ("bin", "in", USERS_ID, ("plist", "x", [("i64",)])),
            ),
        ),
    ),
    (
        "err_param_list_types",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            where=(
                "bin",
                "and",
                ("bin", "in", USERS_ID, ("plist", "x", [("i64",)])),
                ("bin", "in", USERS_NAME, ("plist", "x", [("str",)])),
            ),
        ),
    ),
    ("err_limit_type", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], limit=("str", "x"))),
    ("limit_negative", QUERY_VERSION, query_select(USERS, new=True, returns=[USERS_ID], limit=("anyint", -1))),
    (
        "err_limit_expr",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], limit=("bin", "plus", ("i64", 1), ("i64", 2))),
    ),
    (
        "err_offset_type",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], limit=("i64", 1), offset=("f64", 1.0)),
    ),
    (
        "err_fetch_and_limit",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], limit=("i64", 1), fetch=(("i64", 1), False)),
    ),
    (
        "err_fetch_ties_no_order",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], fetch=(("i64", 1), True)),
    ),
    (
        "err_first_with_source",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID], first=inner_select(USERS, new=True, returns=[USERS_ID])),
    ),
    (
        "err_junction_mismatch",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            junctions=[("union", inner_select(USERS, new=True, returns=[USERS_NAME]))],
        ),
    ),
    (
        "err_junction_width",
        QUERY_VERSION,
        query_select(
            USERS,
            new=True,
            returns=[USERS_ID],
            junctions=[("union", inner_select(USERS, new=True, returns=[USERS_ID, USERS_NAME]))],
        ),
    ),
    (
        "err_result_no_name",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID, ("expr", ("bin", "plus", USERS_POINTS, ("i64", 1)))]),
    ),
    (
        "err_result_dup_name",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID, ("named", "id", USERS_POINTS)]),
    ),
    (
        "err_result_named_res_empty",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[("expr", ("i64", 1))], res_name="R"),
    ),
    (
        "err_subsel_no_alias",
        QUERY_VERSION,
        query_select(("subsel", inner_select(USERS, new=True, returns=[USERS_ID])), returns=[("fref", "", "id")]),
    ),
    (
        "err_unnest_no_alias",
        QUERY_VERSION,
        query_select(("unnest", "ids", [("i64",)], False, []), returns=[("fref", "", "ids")]),
    ),
    (
        "err_unnest_columns",
        QUERY_VERSION,
        query_select(("unnest", "ids", [("i64",)], False, ["a", "b"]), alias="u", returns=[("fref", "u", "a")]),
    ),
    (
        "err_unnest_dup_columns",
        QUERY_VERSION,
        query_select(
            ("unnest", "ids", [("i64",), ("str",)], False, ["a", "a"]), alias="u", returns=[("fref", "u", "a")]
        ),
    ),
    (
        "err_join_using_missing",
        QUERY_VERSION,
        query_select(ONE, alias="a", returns=[("fref", "a", "x")], joins=[("inner", POSTS, "b", ("using", ["x"]))]),
    ),
    (
        "err_join_on_not_bool",
        QUERY_VERSION,
        query_select(ONE, alias="a", returns=[("fref", "a", "x")], joins=[("inner", ONE, "b", ("on", ("str", "x")))]),
    ),
    (
        "err_cte_type",
        QUERY_VERSION,
        query_select(
            ("table_id", "c"),
            alias="c",
            returns=[("fref", "c", "v")],
            with_=(False, [("c", [("v", ("str",))], inner_select(ONE, new=True, returns=[ONE_X]))]),
        ),
    ),
    (
        "err_cte_columns",
        QUERY_VERSION,
        query_select(
            ("table_id", "c"),
            alias="c",
            returns=[("fref", "c", "v")],
            with_=(False, [("c", [("v", None), ("w", None)], inner_select(ONE, new=True, returns=[ONE_X]))]),
        ),
    ),
    ("err_case_mismatch", QUERY_VERSION, users_select(("case", None, [(USERS_FLAG, ("str", "y"))], ("anyint", 1)))),
    ("err_case_cond", QUERY_VERSION, users_select(("case", None, [(USERS_NAME, ("str", "y"))], None))),
    ("err_between_types", QUERY_VERSION, users_select(("between", USERS_POINTS, False, ("str", "a"), ("anyint", 3)))),
    ("err_like_type", QUERY_VERSION, users_select(("like", USERS_POINTS, False, ("str", "a%"), None))),
    ("err_cast_args", QUERY_VERSION, users_select(("cast", USERS_POINTS, ("i64",), [3]))),
    ("err_cast_decimal_args", QUERY_VERSION, users_select(("cast", USERS_POINTS, ("decimal",), [1, 2, 3]))),
    ("unchecked_extract_unit", QUERY_VERSION, users_select(("extract", "fortnight", USERS_CREATED))),
    ("unchecked_extract_type", QUERY_VERSION, users_select(("extract", "year", USERS_NAME))),
    ("err_interval_outside", QUERY_VERSION, users_select(("interval", ("anyint", 1), "day"))),
    (
        "unchecked_interval_unit",
        QUERY_VERSION,
        users_select(("bin", "plus", USERS_CREATED, ("interval", ("anyint", 1), "eon"))),
    ),
    ("unchecked_trim_type", QUERY_VERSION, users_select(("trim", None, None, USERS_POINTS))),
    ("unchecked_window_unknown", QUERY_VERSION, users_select(("window", ("fn", "rank"), ("named", "nope")))),
    (
        "unchecked_window_frame_type",
        QUERY_VERSION,
        users_select(
            (
                "window",
                ("fn", "rank"),
                ("spec", None, [], [(USERS_ID, "asc")], ("rows", ("preceding", ("str", "x")), None)),
            )
        ),
    ),
    ("err_fn_sum_string", QUERY_VERSION, users_select(("fn", "sum", USERS_NAME))),
    ("err_fn_abs_string", QUERY_VERSION, users_select(("fn", "abs", USERS_NAME))),
    ("err_fn_length_number", QUERY_VERSION, users_select(("fn", "length", USERS_POINTS))),
    ("err_fn_coalesce_mismatch", QUERY_VERSION, users_select(("fn", "coalesce", [USERS_NICK, USERS_POINTS]))),
    ("err_fn_coalesce_empty", QUERY_VERSION, users_select(("fn", "coalesce", []))),
    ("err_fn_if_cond", QUERY_VERSION, users_select(("fn", "if", USERS_NAME, USERS_POINTS, USERS_POINTS))),
    ("unchecked_fn_mod_args", QUERY_VERSION, users_select(("fn", "mod", [USERS_POINTS]))),
    ("err_fn_values_outside", QUERY_VERSION, users_select(("fn", "values", USERS_POINTS))),
    (
        "unchecked_fn_date_add_type",
        QUERY_VERSION,
        users_select(("fn", "date_add", "date_add", [USERS_POINTS, ("interval", ("anyint", 1), "day")])),
    ),
    (
        "err_fn_window_value_args",
        QUERY_VERSION,
        users_select(("window", ("fn", "window_value", "lag", []), ("spec", None, [], [], None))),
    ),
    (
        "err_group_concat_limit",
        QUERY_VERSION,
        users_select(("group_concat", False, [USERS_NAME], [], None, ("str", "x"))),
    ),
    ("unchecked_decimal_literal", QUERY_VERSION, empty_select(("decimal", "abc"))),
    ("unchecked_date_literal", QUERY_VERSION, empty_select(("date", "2024-13-01"))),
    ("unchecked_time_literal", QUERY_VERSION, empty_select(("time", "25:00"))),
    ("unchecked_timestamp_literal", QUERY_VERSION, empty_select(("timestamp", "yesterday"))),
    ("err_param_mismatch", QUERY_VERSION, users_select(("bin", "equals", USERS_NAME, ("param", "c", ("i64",))))),
    (
        "err_insert_unknown_field",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("fref", "posts", "nope")), ("title", ("str", "x"))], {}, "none"),
    ),
    (
        "err_insert_type",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("str", "x")), ("title", ("str", "x"))], {}, "none"),
    ),
    ("err_insert_missing", QUERY_VERSION, ("insert", "posts", [("title", ("str", "x"))], {}, "none")),
    (
        "err_insert_null_required",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("null", "i64")), ("title", ("str", "x"))], {}, "none"),
    ),
    (
        "err_insert_rows_width",
        QUERY_VERSION,
        ("insert", "posts", [], {"rows": (["author", "title"], [[("i64", 1)]])}, "none"),
    ),
    (
        "err_insert_select_width",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [],
            {"select": (["author", "title"], inner_select(USERS, new=True, returns=[USERS_ID]))},
            "none",
        ),
    ),
    (
        "err_insert_returning_count",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "x"))], {}, "one"),
    ),
    (
        "unchecked_insert_dku_and_replace",
        QUERY_VERSION,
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
        QUERY_VERSION,
        ("insert", "posts", [("author", ("fn", "values", POSTS_AUTHOR)), ("title", ("str", "x"))], {}, "none"),
    ),
    ("err_update_unknown_field", QUERY_VERSION, ("update", "users", [("points", ("fref", "users", "nope"))], {})),
    ("err_update_type", QUERY_VERSION, ("update", "users", [("points", ("str", "x"))], {})),
    ("err_update_where", QUERY_VERSION, ("update", "users", [("points", ("i64", 1))], {"where": ("str", "x")})),
    ("err_update_limit", QUERY_VERSION, ("update", "users", [("points", ("i64", 1))], {"limit": ("str", "x")})),
    ("err_delete_where_type", QUERY_VERSION, ("delete", "users", {"where": ("str", "x")}, "none")),
    ("err_delete_target", QUERY_VERSION, ("delete", "users", {"targets": ["zz"]}, "none")),
    ("err_delete_returning_count", QUERY_VERSION, ("delete", "users", {}, "one")),
    ("err_assign_u8_overflow", QUERY_VERSION, ("update", "users", [("tiny", ("anyint", 300))], {})),
    ("err_assign_unsigned_negative", QUERY_VERSION, ("update", "users", [("big", ("anyint", -1))], {})),
    (
        "unchecked_assign_small_computed",
        QUERY_VERSION,
        ("update", "users", [("small", ("bin", "plus", USERS_POINTS, ("i64", 1)))], {}),
    ),
    ("err_assign_opt_to_required", QUERY_VERSION, ("update", "users", [("name", USERS_NICK)], {})),
]

CUSTOM_VERSION = [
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
CUSTOM_STATUS = field("t", "s")
CUSTOM_LEVEL = field("t", "l")
CUSTOM_NUMBER = field("t", "n")
CUSTOM_AT = field("t", "at")
CUSTOM_DATE = field("t", "d")
CUSTOM_TIME = field("t", "tm")
CUSTOM_TIMESTAMP = field("t", "ts")
CUSTOM_STAMP = field("t", "st")
CUSTOM_TABLE = ("table", "t")

QUERIES += [
    (
        "custom_types",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE,
            alias="t",
            returns=[
                CUSTOM_STATUS,
                CUSTOM_LEVEL,
                CUSTOM_STAMP,
                ("named", "a", ("bin", "plus", CUSTOM_STATUS, ("i32", 1))),
                ("named", "b", ("cast", CUSTOM_NUMBER, ("ct:level",), [])),
                ("named", "c", ("fn", "coalesce", [CUSTOM_LEVEL, ("param", "dl", ("ct:level",))])),
                ("named", "e", ("fn", "max", CUSTOM_STATUS)),
            ],
            where=(
                "chain",
                "and",
                [
                    ("bin", "equals", CUSTOM_STATUS, ("param", "ps", ("ct:status",))),
                    ("bin", "equals", CUSTOM_LEVEL, ("anyint", 2)),
                ],
            ),
        ),
    ),
    (
        "custom_in_list",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE,
            alias="t",
            returns=[CUSTOM_NUMBER],
            where=("bin", "in", CUSTOM_STATUS, ("plist", "ss", [("ct:status",)])),
        ),
    ),
    (
        "err_custom_mismatch",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE, alias="t", returns=[CUSTOM_NUMBER], where=("bin", "equals", CUSTOM_STATUS, CUSTOM_LEVEL)
        ),
    ),
    ("err_custom_assign", CUSTOM_VERSION, ("update", "t", [("s", ("param", "x", ("ct:level",)))], {})),
    ("err_custom_plain", CUSTOM_VERSION, ("update", "t", [("s", ("param", "x", ("i32",)))], {})),
    (
        "time_types",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE,
            alias="t",
            returns=[
                CUSTOM_AT,
                CUSTOM_DATE,
                CUSTOM_TIME,
                CUSTOM_TIMESTAMP,
                ("named", "a", ("bin", "less_than", CUSTOM_AT, ("timestamp", "2024-01-01 00:00:00"))),
                ("named", "b", ("bin", "greater_than", CUSTOM_TIMESTAMP, ("param", "since", ("datetime",)))),
                ("named", "c", ("fn", "max", CUSTOM_AT)),
                ("named", "e", ("bin", "equals", CUSTOM_STAMP, ("param", "st", ("ct:stamp",)))),
                ("named", "f", ("bin", "equals", CUSTOM_DATE, ("date", "2024-02-29"))),
                ("named", "g", ("bin", "less_than", CUSTOM_TIME, ("time", "838:59:59"))),
                ("named", "h", ("bin", "equals", CUSTOM_AT, CUSTOM_TIMESTAMP)),
                ("named", "i", ("bin", "less_than", CUSTOM_AT, CUSTOM_DATE)),
                (
                    "named",
                    "j",
                    ("fn", "date_add", "date_add", [CUSTOM_TIMESTAMP, ("interval", ("anyint", 1), "second")]),
                ),
            ],
            where=("between", CUSTOM_AT, False, ("datetime", 0), ("param", "until", ("datetime",))),
        ),
    ),
    (
        "err_time_mismatch",
        CUSTOM_VERSION,
        query_select(CUSTOM_TABLE, alias="t", returns=[CUSTOM_NUMBER], where=("bin", "equals", CUSTOM_AT, CUSTOM_TIME)),
    ),
    (
        "time_insert",
        CUSTOM_VERSION,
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
