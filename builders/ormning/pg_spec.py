"""Test cases for good-ormning-pg.atz, written once and rendered twice: into the test module (`pg_test.py`, logging
what the port produces) and into a Rust program over the original crate (`pg_oracle.py`, printing what the crate
produces: the `.expected` file of tests/ormning/).

A schema version is a list of ops:
- `("custom", id, rust_type, base prim)`, `("custom", id, rust_type, base prim, renamed_from)`
- `("table", name)`, `("table", name, renamed_from)`
- `("field", table, name, type)`, type `(prim or "ct:<custom id>", mods...)` with mods `"opt"`, `("fill", expr)`,
  `("renamed", old)`
- `("index", table, name, [fields], unique, renamed_from or None)`
- `("pk", table, name, [fields], renamed_from or None)`
- `("fk", table, name, remote_table, [(local, remote)], renamed_from or None)`
A migration case is `(name, [version, ...])` (the versions are numbered from 0) or `(name, ("rename", swap,
reverse))` for the crate test's `rename_versions`.

Expressions (`expr`, the migration defaults): `("str", text)`, `("i16"|"i32"|"i64"|"u32"|"auto", n)`,
`("f32"|"f64", x)`, `("bool", b)`, `("bytes", [..])`, `("null", prim)`, `("utc", ms)` (`LitUtcTimeChrono`),
`("fixed", ms, offset_minutes)` (`LitFixedOffsetTimeChrono`).
"""

from .spec_common import rename_versions


def peel_bananna(primary_key_field, foreign_key_local, foreign_key_remote_table="bananna"):
    return [
        ("table", "bananna"),
        ("field", "bananna", "hizat", ("str",)),
        ("pk", "bananna", "hizat_pk", [primary_key_field], None),
        ("table", "peel"),
        ("field", "peel", "bananna_hizat", ("str",)),
        ("fk", "peel", "peel_bananna", foreign_key_remote_table, [(foreign_key_local, primary_key_field)], None),
    ]


MIGRATIONS = [
    # ---- the crate's pg/graph/test.rs
    (
        "rename_constraint_parts_good",
        [
            peel_bananna("hizat", "bananna_hizat"),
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
        "change_referenced_pk_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["hizat"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str",)),
                ("field", "peel", "bananna_zomzom", ("i32",)),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None),
            ],
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_pk", ["zomzom"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str",)),
                ("field", "peel", "bananna_zomzom", ("i32",)),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_zomzom", "zomzom")], None),
            ],
        ],
    ),
    (
        "new_tables_fk_good",
        [
            [
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("pk", "bananna", "bananna_pk", ["hizat"], None),
                ("table", "peel"),
                ("field", "peel", "bananna_hizat", ("str",)),
                ("fk", "peel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None),
            ]
        ],
    ),
    (
        "add_pk_and_fk_good",
        [
            [
                ("table", "aapeel"),
                ("field", "aapeel", "bananna_hizat", ("str",)),
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
            ],
            [
                ("table", "aapeel"),
                ("field", "aapeel", "bananna_hizat", ("str",)),
                ("table", "bananna"),
                ("field", "bananna", "hizat", ("str",)),
                ("pk", "bananna", "bananna_pk", ["hizat"], None),
                ("fk", "aapeel", "peel_bananna", "bananna", [("bananna_hizat", "hizat")], None),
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
    ("rename_chain_good", ("rename", False, False)),
    ("rename_chain_reverse_good", ("rename", False, True)),
    ("rename_swap_bad", ("rename", True, False)),
    (
        "add_field_null_default_bad",
        [
            [("table", "t"), ("field", "t", "a", ("str",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i32", ("fill", ("null", "i32"))))],
        ],
    ),
    # ---- the migration cases of the sqlite port that apply to pg
    (
        "add_constraint_good",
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
        "change_constraint_good",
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
        "remove_constraint_good",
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
                ("pk", "bananna_new", "bananna_new_pk", ["zomzom"], None),
            ],
            [
                ("table", "bananna", "bananna_new"),
                ("field", "bananna", "hizat", ("str",)),
                ("field", "bananna", "zomzom", ("i32",)),
                ("pk", "bananna", "bananna_new_pk", ["zomzom"], None),
            ],
        ],
    ),
    (
        "pk_relation_name_clash",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", "a_pk", ["x"], None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", "a_pk", ["x"], None),
                ("table", "b"),
                ("field", "b", "x", ("i32",)),
                ("pk", "b", "a_pk", ["x"], None),
            ],
        ],
    ),
    (
        "rename_index_three_versions_good",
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
        "remove_and_change_field_good",
        [
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("i32",))],
            [("table", "t"), ("field", "t", "a", ("str",)), ("field", "t", "b", ("str", ("fill", ("str", "x"))))],
            [("table", "t"), ("field", "t", "a", ("str",))],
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
                ("field", "t", "k", ("utctime_s",)),
                ("field", "t", "l", ("utctime_ms", "opt")),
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
                ("field", "t", "k", ("utctime_s",)),
                ("field", "t", "l", ("utctime_ms", "opt")),
                ("field", "t", "m", ("str", ("fill", ("str", "it's")))),
                ("field", "t", "n", ("bytes", ("fill", ("bytes", [0, 15, 255])))),
                ("field", "t", "o", ("f64", ("fill", ("f64", 1.5)))),
                ("field", "t", "p", ("bool", ("fill", ("bool", True)))),
                ("field", "t", "q", ("i64", ("fill", ("i64", -3)))),
                ("field", "t", "r", ("i16", ("fill", ("i16", 7)))),
                ("field", "t", "s", ("u32", ("fill", ("u32", 4000000000)))),
                ("field", "t", "u", ("f32", ("fill", ("f32", 0.25)))),
                ("field", "t", "v", ("bool", ("fill", ("bool", False)))),
                ("field", "t", "w", ("f64", ("fill", ("f64", 1e21)))),
                ("index", "t", "t_gh", ["g", "h"], True, None),
                ("pk", "t", "t_pk", ["a", "b"], None),
            ],
        ],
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
                ("pk", "a", "a_pk", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "x")], None),
            ],
            [("table", "a"), ("field", "a", "x", ("i32",)), ("pk", "a", "a_pk", ["x"], None)],
            [],
        ],
    ),
    (
        "drop_both_tables_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", "a_pk", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "x")], None),
            ],
            [],
        ],
    ),
    (
        "fk_renamed_remote_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", "a_pk", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "x")], None),
            ],
            [
                ("table", "a2", "a"),
                ("field", "a2", "x2", ("i32", ("renamed", "x"))),
                ("pk", "a2", "a_pk", ["x2"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a2", [("y", "x2")], None),
            ],
        ],
    ),
    (
        "custom_fields_good",
        [
            [("custom", "status", "Status", "i32"), ("table", "t"), ("field", "t", "n", ("i32",))],
            [
                ("custom", "status2", "Status", "i32", "status"),
                ("table", "t"),
                ("field", "t", "n", ("i32",)),
                ("field", "t", "s", ("ct:status2", ("fill", ("i32", 3)))),
                ("field", "t", "o", ("ct:status2", "opt")),
            ],
        ],
    ),
    # ---- pg specific
    (
        "field_changes_good",
        [
            [
                ("table", "t"),
                ("field", "t", "a", ("i32",)),
                ("field", "t", "b", ("i32", "opt")),
                ("field", "t", "c", ("str",)),
                ("field", "t", "d", ("i16", "opt")),
                ("field", "t", "e", ("str",)),
            ],
            [
                ("table", "t"),
                ("field", "t", "a", ("i64",)),
                ("field", "t", "b", ("i32",)),
                ("field", "t", "c", ("str", "opt")),
                ("field", "t", "d2", ("i64", ("renamed", "d"))),
                ("field", "t", "e2", ("str", ("renamed", "e"))),
            ],
            [
                ("table", "t2", "t"),
                ("field", "t2", "a", ("i64", "opt")),
                ("field", "t2", "b", ("i32",)),
                ("field", "t2", "c", ("str", "opt")),
                ("field", "t2", "d3", ("f64", ("renamed", "d2"))),
                ("field", "t2", "e2", ("str",)),
            ],
        ],
    ),
    (
        "constraint_changes_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "y", ("i32",)),
                ("pk", "a", "a_pk", ["x"], None),
                ("table", "b"),
                ("field", "b", "x", ("i32",)),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("x", "x")], None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "y", ("i32",)),
                ("pk", "a", "a_pk2", ["x"], "a_pk"),
                ("table", "b"),
                ("field", "b", "x", ("i32",)),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a2", "a", [("x", "x")], "b_a"),
                ("pk", "b", "b_pk", ["x", "y"], None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "y", ("i32",)),
                ("pk", "a", "a_pk2", ["x"], None),
                ("table", "b"),
                ("field", "b", "x", ("i32",)),
                ("field", "b", "y", ("i32",)),
            ],
        ],
    ),
    (
        "index_changes_good",
        [
            [
                ("table", "t"),
                ("field", "t", "a", ("i32",)),
                ("field", "t", "b", ("i32",)),
                ("index", "t", "ia", ["a"], False, None),
                ("index", "t", "ib", ["b"], True, None),
                ("index", "t", "ic", ["a", "b"], False, None),
            ],
            [
                ("table", "t"),
                ("field", "t", "a", ("i32",)),
                ("field", "t", "b", ("i32",)),
                ("index", "t", "ia", ["b"], False, None),
                ("index", "t", "ib2", ["b"], True, "ib"),
                ("index", "t", "id", ["b", "a"], True, None),
            ],
        ],
    ),
    (
        "fk_unique_index_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "y", ("i32",)),
                ("index", "a", "a_xy", ["x", "y"], True, None),
                ("table", "b"),
                ("field", "b", "x", ("i32",)),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "y"), ("x", "x")], None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "y", ("i32",)),
                ("index", "a", "a_xy", ["y", "x"], True, None),
                ("table", "b"),
                ("field", "b", "x", ("i32",)),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "y"), ("x", "x")], None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("field", "a", "y", ("i32",)),
                ("index", "a", "a_xy2", ["y", "x"], True, "a_xy"),
                ("table", "b"),
                ("field", "b", "x", ("i32",)),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "y"), ("x", "x")], None),
            ],
        ],
    ),
    (
        "self_fk_good",
        [
            [
                ("table", "node"),
                ("field", "node", "id", ("i64",)),
                ("field", "node", "parent", ("i64", "opt")),
                ("pk", "node", "node_pk", ["id"], None),
                ("fk", "node", "node_parent", "node", [("parent", "id")], None),
            ],
            [
                ("table", "tree", "node"),
                ("field", "tree", "id", ("i64",)),
                ("field", "tree", "parent", ("i64", "opt")),
                ("pk", "tree", "node_pk", ["id"], None),
                ("fk", "tree", "node_parent", "tree", [("parent", "id")], None),
            ],
            [],
        ],
    ),
    (
        "fk_new_remote_table_good",
        [
            [("table", "b"), ("field", "b", "y", ("i32",))],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", "a_pk", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("field", "b", "z", ("i32", ("fill", ("i32", 0)))),
                ("fk", "b", "b_a", "a", [("z", "x")], None),
            ],
        ],
    ),
    (
        "drop_referenced_pk_good",
        [
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("pk", "a", "a_pk", ["x"], None),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
                ("fk", "b", "b_a", "a", [("y", "x")], None),
            ],
            [
                ("table", "a"),
                ("field", "a", "x", ("i32",)),
                ("table", "b"),
                ("field", "b", "y", ("i32",)),
            ],
        ],
    ),
    (
        "default_type_mismatch_bad",
        [
            [("table", "t"), ("field", "t", "a", ("str",))],
            [
                ("table", "t"),
                ("field", "t", "a", ("str",)),
                ("field", "t", "b", ("i32", ("fill", ("str", "x")))),
                ("field", "t", "c", ("i32", ("fill", ("i16", 1)))),
                ("field", "t", "d", ("i64", ("fill", ("i32", 1)))),
            ],
        ],
    ),
    (
        "default_custom_null_bad",
        [
            [("custom", "status", "Status", "i32"), ("table", "t"), ("field", "t", "a", ("str",))],
            [
                ("custom", "status", "Status", "i32"),
                ("table", "t"),
                ("field", "t", "a", ("str",)),
                ("field", "t", "b", ("ct:status", ("fill", ("null", "i64")))),
                ("field", "t", "c", ("auto", "opt")),
            ],
        ],
    ),
    # ---- time-typed migration defaults (`LitUtcTimeChrono` is typed UtcTimeS; no user field type takes a
    # FixedOffsetTime)
    (
        "time_defaults_good",
        [
            [("custom", "stamp", "Stamp", "utctime_s"), ("table", "t"), ("field", "t", "n", ("i32",))],
            [
                ("custom", "stamp", "Stamp", "utctime_s"),
                ("table", "t"),
                ("field", "t", "n", ("i32",)),
                ("field", "t", "at", ("utctime_s", ("fill", ("utc", 1700000000000)))),
                ("field", "t", "st", ("ct:stamp", ("fill", ("utc", 1700000000123)))),
            ],
        ],
    ),
    (
        "utc_default_ms_field_bad",
        [
            [("table", "t"), ("field", "t", "n", ("i32",))],
            [
                ("table", "t"),
                ("field", "t", "n", ("i32",)),
                ("field", "t", "atms", ("utctime_ms", ("fill", ("utc", 1700000000123)))),
            ],
        ],
    ),
    (
        "fixed_offset_default_bad",
        [
            [("table", "t"), ("field", "t", "n", ("i32",))],
            [
                ("table", "t"),
                ("field", "t", "n", ("i32",)),
                ("field", "t", "at", ("utctime_s", ("fill", ("fixed", 1700000000000, -90)))),
            ],
        ],
    ),
    (
        "fixed_offset_default_custom_bad",
        [
            [("custom", "stamp", "Stamp", "utctime_s"), ("table", "t"), ("field", "t", "n", ("i32",))],
            [
                ("custom", "stamp", "Stamp", "utctime_s"),
                ("table", "t"),
                ("field", "t", "n", ("i32",)),
                ("field", "t", "st", ("ct:stamp", ("fill", ("fixed", 1700000000000, 120)))),
            ],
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
# ("null", prim), ("utc", ms), ("fixed", ms, offset_minutes), ("bin", op, a, b), ("chain", op, [x...]),
# ("prefix", op, x), ("array", [x...]), ("tuple", [x...]), ("paren", x), ("between", x, negated, low, high),
# ("like", x, pattern, escape or None, ilike), ("is_json", x, negated, kind or None, unique_keys or None),
# ("case", operand or None, [(cond, res)...], else or None), ("cast", x, type), ("collate", x, name),
# ("exists", select), ("subsel", select), ("fn", name, x...) for the helper functions (`fn_<name>`, and the
# `field_eq`.. param helpers), ("call", func, [args], result type, filter or None, distinct, [(x, order)...]) for a raw
# `Expr::Call` with a constant result type, ("window", x, [partition...], [(x, order)...], frame or None) with frame
# (type, start, end or None, exclude or None) and bounds ("current_row",) / ("preceding", x) / ...
# Types: (prim or "ct:<custom id>", mods...) with mods "opt", "arr".
#
# Queries: ("select", source, clauses, res_count) with sources ("table", t) | ("table_id", id) | ("empty",) |
# ("subsel", select) | ("lateral", select) | ("func", name, [args], with_ordinality, [column aliases]) and an optional
# alias via clauses["alias"] (clauses["new"] instead makes the select with `new_select(table)`, aliased by the table
# id); clauses keys: returns ([("field", t, f) | ("expr", x) | ("named", name, x)]), where, joins ([(type, source,
# alias, on)]), group, having, order ([(x, order)]), limit, offset, distinct, distinct_on ([x...]), fetch ((quantity or
# None, with_ties)), locks ([(strength, [of...], wait)]), junctions ([(op, select or select body)]), with ((recursive,
# [(id, [(column, type or None)], body)])) where the body is a select or a select body.
# A select body is ("select_body", source, clauses) with the select's sources and the clauses returns, where, joins,
# group, having, order, limit, offset, distinct, junctions.
# ("insert", t, values [(field, x)], clauses) with clauses returns, conflict ("do_nothing",) / ("do_nothing_on",
# [fields]) / ("do_update", [fields], [(field, x)]), rows ([fields], [[x...]...]) or select ([fields], select) replacing
# values.
# ("update", t, values, clauses) clauses where, returns, alias, from ([(source, alias)]).
# ("delete", t, clauses) clauses where, returns, alias, using ([(source, alias)]), with.
# A select used as an expression or source is the 3-tuple ("select", source, clauses).

QUERY_VERSION = [
    ("table", "users"),
    ("field", "users", "id", ("auto",)),
    ("field", "users", "name", ("str",)),
    ("field", "users", "points", ("i64",)),
    ("field", "users", "nick", ("str", "opt")),
    ("field", "users", "score", ("f64",)),
    ("field", "users", "data", ("bytes", "opt")),
    ("field", "users", "small", ("i16",)),
    ("pk", "users", "users_pk", ["id"], None),
    ("table", "posts"),
    ("field", "posts", "id", ("auto",)),
    ("field", "posts", "author", ("i64",)),
    ("field", "posts", "title", ("str",)),
    ("field", "posts", "likes", ("i32", "opt")),
    ("field", "posts", "body", ("str", "opt")),
    ("unique_index", "posts", "posts_title", ["title"]),
]
QUERY_VERSION = [
    operation if operation[0] != "unique_index" else ("index", operation[1], operation[2], operation[3], True, None)
    for operation in QUERY_VERSION
]

USERS_ID = ("field", "users", "id")
USERS_NAME = ("field", "users", "name")
USERS_POINTS = ("field", "users", "points")
USERS_NICK = ("field", "users", "nick")
USERS_SCORE = ("field", "users", "score")
USERS_SMALL = ("field", "users", "small")
POSTS_AUTHOR = ("field", "posts", "author")
POSTS_TITLE = ("field", "posts", "title")
POSTS_LIKES = ("field", "posts", "likes")
POSTS_BODY = ("field", "posts", "body")
USERS = ("table", "users")
POSTS = ("table", "posts")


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


QUERIES = [
    (
        "select_basic",
        QUERY_VERSION,
        query_select(
            USERS,
            returns=[USERS_NAME, USERS_POINTS],
            where=("fn", "field_eq", "name_p", "users", "name"),
            alias="users",
        ),
    ),
    (
        "select_new",
        QUERY_VERSION,
        query_select(USERS, new=True, returns=[USERS_ID, USERS_NAME], where=("bin", "equals", USERS_ID, ("i64", 3))),
    ),
    (
        "select_clauses",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[("named", "total", ("bin", "plus", USERS_POINTS, ("i64", 1))), USERS_NICK],
            order=[(USERS_POINTS, "desc"), (USERS_NAME, "asc_nulls_last"), (USERS_NICK, "desc_nulls_first")],
            limit=("param", "lim", ("i64",)),
            offset=("i64", 10),
            distinct=True,
        ),
    ),
    (
        "select_unaliased",
        QUERY_VERSION,
        query_select(USERS, returns=[USERS_NAME], order=[(USERS_ID, "asc"), (USERS_POINTS, "asc_nulls_first")]),
    ),
    (
        "select_literals",
        QUERY_VERSION,
        query_select(
            ("empty",),
            "one",
            returns=letters(
                ("anyfloat", 1.5),
                ("anyfloat", 1e20),
                ("anyfloat", 0.00001),
                ("f32", 2.25),
                ("f64", 1e21),
                ("bytes", [1, 171, 255]),
                ("str", "it's"),
                ("bool", False),
                ("anyint", -7),
                ("u32", 4000000000),
                ("i16", -3),
                ("anyfloat", 100.0),
                ("f64", 0.1),
                ("bool", True),
                ("i32", 5),
                ("i64", -9000000000),
                ("auto", 12),
                ("null", "i32"),
                ("utc", 1700000000000),
                ("utc", 1700000000123),
                ("fixed", 1700000000000, 330),
                ("fixed", 1700000000500, -480),
                ("bytes", []),
                ("str", ""),
            ),
        ),
    ),
    (
        "binops_arith",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("bin", "plus", USERS_POINTS, ("i64", 1)),
                ("bin", "minus", USERS_POINTS, ("anyint", 1)),
                ("bin", "multiply", USERS_SCORE, ("anyfloat", 2.0)),
                ("bin", "divide", USERS_SCORE, ("f64", 3.0)),
                ("bin", "mod", USERS_POINTS, ("i64", 7)),
                ("bin", "bitwise_and", USERS_POINTS, ("i64", 3)),
                ("bin", "bitwise_or", USERS_POINTS, ("i64", 4)),
                ("bin", "bitwise_xor", USERS_POINTS, ("i64", 5)),
                ("bin", "bitwise_shift_left", USERS_POINTS, ("i64", 1)),
                ("bin", "bitwise_shift_right", USERS_POINTS, ("i64", 2)),
                ("bin", "string_concat", USERS_NAME, USERS_NICK),
                ("bin", "plus", USERS_SMALL, ("anyint", 1)),
                ("bin", "plus", ("anyint", 1), USERS_SMALL),
                (
                    "bin",
                    "plus",
                    ("bin", "multiply", USERS_POINTS, ("i64", 2)),
                    ("bin", "minus", USERS_POINTS, ("i64", 1)),
                ),
                ("bin", "plus", ("anyint", 1), ("anyfloat", 0.5)),
                ("bin", "multiply", ("anyfloat", 2.5), ("f32", 1.0)),
            ),
        ),
    ),
    (
        "binops_compare",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("bin", "equals", USERS_POINTS, ("i64", 1)),
                ("bin", "not_equals", USERS_NAME, ("str", "x")),
                ("bin", "less_than", USERS_POINTS, ("anyint", 2)),
                ("bin", "less_than_equal_to", USERS_SCORE, ("anyfloat", 2.5)),
                ("bin", "greater_than", USERS_NICK, ("str", "m")),
                ("bin", "greater_than_equal_to", USERS_POINTS, ("i64", 0)),
                ("bin", "is", USERS_NICK, ("null", "str")),
                ("bin", "is_not", ("null", "str"), USERS_NICK),
                ("bin", "is_distinct_from", USERS_NICK, ("str", "x")),
                ("bin", "is_not_distinct_from", USERS_NICK, ("str", "y")),
                ("bin", "like", USERS_NAME, ("str", "a%")),
                ("bin", "ilike", USERS_NICK, ("str", "A%")),
                ("bin", "glob", USERS_NAME, ("str", "a*")),
                ("bin", "regexp", USERS_NAME, ("str", "^a")),
                ("bin", "match", USERS_NAME, ("str", "a")),
                ("bin", "equals", ("bin", "plus", USERS_POINTS, ("i64", 1)), ("i64", 2)),
            ),
        ),
    ),
    (
        "exprs_misc",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("case", None, [(("bin", "greater_than", USERS_POINTS, ("i64", 5)), ("str", "big"))], ("str", "small")),
                ("case", USERS_POINTS, [(("i64", 1), ("i32", 10)), (("i64", 2), ("i32", 20))], None),
                ("cast", USERS_POINTS, ("f64",)),
                ("cast", USERS_NAME, ("auto",)),
                ("cast", USERS_NICK, ("i32", "opt")),
                ("collate", USERS_NAME, "C"),
                ("collate", USERS_NAME, 'we"ird'),
                ("between", USERS_POINTS, True, ("i64", 1), ("i64", 9)),
                ("between", USERS_SCORE, False, ("anyfloat", 0.5), ("f64", 9.5)),
                ("paren", ("bin", "multiply", ("paren", ("bin", "minus", USERS_POINTS, ("i64", 1))), ("anyint", 2))),
                ("prefix", "not", ("bin", "is", USERS_NICK, ("null", "str"))),
                ("prefix", "minus", USERS_POINTS),
                ("prefix", "bitwise_not", USERS_POINTS),
                ("chain", "and", [("bool", True), ("bin", "equals", USERS_POINTS, ("i64", 1)), ("bool", False)]),
                (
                    "chain",
                    "or",
                    [("bin", "equals", USERS_NAME, ("str", "a")), ("bin", "and", ("bool", True), ("bool", False))],
                ),
                ("chain", "and", [("chain", "or", [("bool", True), ("bool", False)]), ("bool", True)]),
            ),
        ),
    ),
    (
        "helper_fns",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("fn", "coalesce", [USERS_NICK, ("str", "none")]),
                ("fn", "coalesce", [USERS_NICK, ("null", "str")]),
                ("fn", "nullif", USERS_NAME, ("str", "")),
                ("fn", "length", USERS_NICK),
                ("fn", "abs", USERS_POINTS),
                ("fn", "abs", USERS_SCORE),
                ("fn", "str_to_str", "lower", USERS_NAME),
                ("fn", "str_to_str", "upper", USERS_NICK),
                ("fn", "fixed", "random", [], "f64", "never"),
                ("fn", "fixed", "char_length", [USERS_NICK], "i32", "any_arg"),
                ("fn", "fixed", "now", [], "utctime_ms", "always"),
                ("fn", "same_as_first", "round", [USERS_SCORE, ("i32", 2)]),
                ("fn", "same_as_first", "greatest", [USERS_NICK, USERS_NAME]),
            ),
        ),
    ),
    (
        "aggregates",
        QUERY_VERSION,
        query_select(
            POSTS,
            alias="posts",
            returns=letters(
                ("fn", "count", POSTS_TITLE),
                ("fn", "count_distinct", POSTS_AUTHOR),
                ("fn", "sum", POSTS_LIKES),
                ("fn", "sum", POSTS_AUTHOR),
                ("fn", "avg", POSTS_LIKES),
                ("fn", "max", POSTS_TITLE),
                ("fn", "min", POSTS_AUTHOR),
                (
                    "call",
                    "string_agg",
                    [POSTS_TITLE, ("str", ", ")],
                    ("str", "opt"),
                    None,
                    False,
                    [(POSTS_TITLE, "desc")],
                ),
                ("call", "count", [POSTS_AUTHOR], ("i64",), ("bin", "greater_than", POSTS_LIKES, ("i32", 3)), True, []),
                (
                    "call",
                    "array_agg",
                    [POSTS_LIKES],
                    ("i32", "opt", "arr"),
                    ("bool", True),
                    False,
                    [(POSTS_AUTHOR, "asc"), (POSTS_TITLE, "desc_nulls_last")],
                ),
            ),
        ),
    ),
    (
        "like_forms",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("like", USERS_NAME, ("param", "pat", ("str",)), None, False),
                ("like", USERS_NICK, ("str", "a!%%"), ("str", "!"), False),
                ("like", USERS_NAME, ("str", "A%"), None, True),
                ("like", USERS_NICK, USERS_NAME, ("str", "\\"), True),
            ),
        ),
    ),
    (
        "is_json",
        QUERY_VERSION,
        query_select(
            POSTS,
            alias="posts",
            returns=letters(
                ("is_json", POSTS_BODY, False, None, None),
                ("is_json", POSTS_TITLE, True, None, None),
                ("is_json", POSTS_BODY, False, "value", None),
                ("is_json", POSTS_BODY, False, "scalar", True),
                ("is_json", POSTS_BODY, True, "array", False),
                ("is_json", POSTS_BODY, False, "object", True),
                ("is_json", POSTS_TITLE, False, None, False),
                ("is_json", ("bin", "string_concat", POSTS_TITLE, ("str", "x")), False, "object", None),
            ),
        ),
    ),
    (
        "tuples",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                (
                    "bin",
                    "equals",
                    ("tuple", [USERS_NAME, USERS_POINTS]),
                    ("tuple", [("param", "n", ("str",)), ("param", "p", ("i64",))]),
                ),
                ("bin", "less_than", ("tuple", [USERS_POINTS, USERS_SCORE]), ("tuple", [("i64", 1), ("f64", 2.0)])),
                (
                    "bin",
                    "is_distinct_from",
                    ("tuple", [USERS_NICK, USERS_NAME]),
                    ("tuple", [("str", "a"), ("str", "b")]),
                ),
                (
                    "bin",
                    "in",
                    ("tuple", [USERS_NAME, USERS_POINTS]),
                    ("tuple", [("tuple", [("str", "a"), ("i64", 1)]), ("tuple", [("str", "b"), ("i64", 2)])]),
                ),
                ("bin", "equals", ("tuple", [USERS_POINTS]), ("tuple", [("i64", 4)])),
            ),
        ),
    ),
    (
        "in_forms",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("bin", "in", USERS_POINTS, ("tuple", [("i64", 1), ("i64", 2), ("anyint", 3)])),
                ("bin", "not_in", USERS_NAME, ("tuple", [("str", "a")])),
                ("bin", "in", USERS_ID, ("param", "ids", ("auto", "arr"))),
                ("bin", "in", USERS_POINTS, ("tuple", [("param", "pts", ("i64", "arr"))])),
                ("bin", "not_in", USERS_NAME, ("array", [("str", "a"), ("str", "b")])),
                ("bin", "not_in", USERS_NICK, ("param", "nicks", ("str", "arr"))),
                ("bin", "in", USERS_POINTS, ("subsel", inner_select(POSTS, alias="posts", returns=[POSTS_AUTHOR]))),
                ("bin", "not_in", USERS_ID, ("subsel", inner_select(POSTS, alias="posts", returns=[POSTS_AUTHOR]))),
            ),
        ),
    ),
    (
        "arrays",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=letters(
                ("array", [("i32", 1), ("i32", 2), ("anyint", 3)]),
                ("array", [USERS_NAME, USERS_NICK]),
                ("array", [("param", "x", ("f64",))]),
                ("array", [("anyint", 1), ("anyfloat", 2.5)]),
                ("param", "y", ("str", "arr")),
                ("param", "z", ("i64", "opt", "arr")),
            ),
        ),
    ),
    (
        "params_reuse",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[
                USERS_NAME,
                ("named", "again", ("param", "b", ("i64",))),
                ("named", "g", ("fn", "field_param", "g", "users", "id")),
            ],
            where=(
                "chain",
                "and",
                [
                    ("bin", "equals", USERS_POINTS, ("param", "b", ("i64",))),
                    ("bin", "equals", USERS_NAME, ("param", "a", ("str",))),
                    ("bin", "not_equals", USERS_NICK, ("param", "a", ("str",))),
                    ("fn", "field_gt", "c", "users", "score"),
                    ("fn", "field_gte", "d", "users", "points"),
                    ("fn", "field_lt", "e", "users", "small"),
                    ("fn", "field_lte", "f", "users", "nick"),
                ],
            ),
        ),
    ),
    (
        "helper_and_or",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            where=("fn", "or", [("fn", "and", [("bool", True), ("bool", False)]), ("bool", True)]),
        ),
    ),
    (
        "window",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[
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
                ("named", "rk", ("window", ("fn", "rank"), [], [], ("range", ("unbounded_preceding",), None, None))),
                (
                    "named",
                    "dr",
                    (
                        "window",
                        ("fn", "dense_rank"),
                        [USERS_NAME, USERS_NICK],
                        [(USERS_SCORE, "asc"), (USERS_ID, "desc")],
                        ("groups", ("current_row",), ("unbounded_following",), "group"),
                    ),
                ),
                (
                    "named",
                    "mx",
                    (
                        "window",
                        ("fn", "max", USERS_SCORE),
                        [],
                        [(USERS_ID, "asc")],
                        ("rows", ("unbounded_preceding",), ("following", ("i64", 3)), "no_others"),
                    ),
                ),
                (
                    "named",
                    "mn",
                    (
                        "window",
                        ("fn", "min", USERS_SCORE),
                        [USERS_SMALL],
                        [],
                        ("range", ("preceding", ("anyint", 1)), ("following", ("anyint", 1)), "current_row"),
                    ),
                ),
            ],
        ),
    ),
    (
        "subselect",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[
                USERS_NAME,
                (
                    "named",
                    "best",
                    (
                        "subsel",
                        inner_select(
                            POSTS,
                            alias="posts",
                            returns=[("expr", ("fn", "max", POSTS_LIKES))],
                            where=("bin", "equals", POSTS_AUTHOR, USERS_ID),
                        ),
                    ),
                ),
            ],
            where=(
                "bin",
                "greater_than",
                USERS_POINTS,
                (
                    "subsel",
                    inner_select(USERS, alias="u2", returns=[("expr", ("fn", "min", ("fref", "u2", "points")))]),
                ),
            ),
        ),
    ),
    (
        "exists",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME, ("named", "e", ("exists", inner_select(("empty",), returns=[("expr", ("i32", 1))])))],
            where=(
                "prefix",
                "not",
                (
                    "exists",
                    inner_select(
                        POSTS,
                        alias="posts",
                        returns=[("expr", ("i32", 1))],
                        where=("bin", "equals", POSTS_AUTHOR, USERS_ID),
                    ),
                ),
            ),
        ),
    ),
    (
        "group_having",
        QUERY_VERSION,
        query_select(
            POSTS,
            alias="posts",
            returns=[
                POSTS_AUTHOR,
                ("named", "n", ("fn", "count", POSTS_TITLE)),
                ("named", "s", ("fn", "sum", POSTS_LIKES)),
            ],
            group=[POSTS_AUTHOR, POSTS_LIKES],
            having=("bin", "greater_than", ("fn", "count", POSTS_TITLE), ("anyint", 1)),
            order=[(("fref", "", "n"), "desc"), (("fref", "", "s"), "asc")],
        ),
    ),
    (
        "join_types",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="u",
            returns=[
                ("named", "n", ("fref", "u", "name")),
                ("named", "a", ("fref", "pi", "title")),
                ("named", "b", ("fref", "pl", "title")),
                ("named", "c", ("fref", "pl", "likes")),
                ("named", "d", ("fref", "pc", "title")),
            ],
            joins=[
                ("inner", POSTS, "pi", ("bin", "equals", ("fref", "pi", "author"), ("fref", "u", "id"))),
                ("left", POSTS, "pl", ("bin", "equals", ("fref", "pl", "author"), ("fref", "u", "id"))),
                ("cross", POSTS, "pc", None),
            ],
        ),
    ),
    (
        "join_right_full",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="u",
            returns=[
                ("named", "n", ("fref", "u", "name")),
                ("named", "t", ("fref", "pr", "title")),
                ("named", "f", ("fref", "pf", "title")),
                ("named", "k", ("fref", "u", "nick")),
            ],
            joins=[
                ("right", POSTS, "pr", ("bin", "equals", ("fref", "pr", "author"), ("fref", "u", "id"))),
                ("full", POSTS, "pf", ("bin", "equals", ("fref", "pf", "author"), ("fref", "u", "points"))),
            ],
        ),
    ),
    (
        "join_unaliased",
        QUERY_VERSION,
        query_select(
            USERS,
            returns=[USERS_NAME, POSTS_TITLE],
            joins=[("inner", POSTS, None, ("bin", "equals", POSTS_AUTHOR, USERS_ID))],
            where=("bin", "equals", ("fref", "", "title"), ("str", "t")),
        ),
    ),
    (
        "join_lateral",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name")), ("named", "t", ("fref", "lp", "title"))],
            joins=[
                (
                    "left",
                    (
                        "lateral",
                        inner_select(
                            POSTS,
                            alias="p",
                            returns=[("named", "title", ("fref", "p", "title"))],
                            where=("bin", "equals", ("fref", "p", "author"), ("fref", "u", "id")),
                            limit=("i64", 1),
                        ),
                    ),
                    "lp",
                    ("bool", True),
                )
            ],
        ),
    ),
    (
        "source_subsel",
        QUERY_VERSION,
        query_select(
            ("subsel", inner_select(USERS, alias="users", returns=[("named", "nm", USERS_NAME), USERS_POINTS])),
            alias="s",
            returns=[("fref", "s", "nm")],
            where=("bin", "greater_than", ("fref", "s", "points"), ("i64", 3)),
        ),
    ),
    (
        "source_lateral",
        QUERY_VERSION,
        query_select(
            ("lateral", inner_select(USERS, alias="users", returns=[("named", "nm", USERS_NAME)])),
            alias="s",
            returns=[("fref", "s", "nm")],
        ),
    ),
    (
        "func_unnest",
        QUERY_VERSION,
        query_select(
            ("func", "unnest", [("param", "vals", ("i64", "arr"))], False, []),
            alias="v",
            returns=[("fref", "v", "v")],
        ),
    ),
    (
        "func_unnest_unaliased",
        QUERY_VERSION,
        query_select(
            ("func", "unnest", [("param", "vals", ("str", "arr"))], False, []), returns=[("fref", "unnest", "unnest")]
        ),
    ),
    (
        "func_unnest_columns",
        QUERY_VERSION,
        query_select(
            (
                "func",
                "unnest",
                [("param", "a", ("i64", "arr")), ("param", "b", ("str", "opt", "arr"))],
                True,
                ["x", "y", "n"],
            ),
            alias="t",
            returns=[("fref", "t", "x"), ("fref", "t", "y"), ("fref", "t", "n")],
        ),
    ),
    (
        "func_unnest_partial_columns",
        QUERY_VERSION,
        query_select(
            ("func", "unnest", [("param", "a", ("i64", "arr")), ("param", "b", ("str", "arr"))], True, ["x"]),
            alias="t",
            returns=[("fref", "t", "x"), ("fref", "t", "unnest"), ("fref", "t", "ordinality")],
        ),
    ),
    (
        "func_unnest_ordinality",
        QUERY_VERSION,
        query_select(
            ("func", "unnest", [("array", [("i32", 1), ("i32", 2)])], True, []),
            alias="u",
            returns=[("fref", "u", "u"), ("fref", "u", "ordinality")],
        ),
    ),
    (
        "func_generate_series",
        QUERY_VERSION,
        query_select(
            ("func", "generate_series", [("i64", 1), ("param", "n", ("i64", "opt")), ("i64", 2)], False, []),
            alias="g",
            returns=[("fref", "g", "g")],
        ),
    ),
    (
        "func_generate_series_cols",
        QUERY_VERSION,
        query_select(
            ("func", "generate_series", [("i32", 1), ("i32", 5)], True, ["i", "o"]),
            alias="g",
            returns=[("fref", "g", "i"), ("fref", "g", "o")],
        ),
    ),
    (
        "func_join",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name")), ("named", "x", ("fref", "s", "s"))],
            joins=[("cross", ("func", "generate_series", [("i64", 1), ("fref", "u", "points")], False, []), "s", None)],
        ),
    ),
    (
        "err_func_unsupported",
        QUERY_VERSION,
        query_select(("func", "foo", [("i32", 1)], False, []), alias="f", returns=[("fref", "f", "foo")]),
    ),
    (
        "err_func_unnest_scalar",
        QUERY_VERSION,
        query_select(("func", "unnest", [("i32", 1)], False, []), alias="f", returns=[("fref", "f", "f")]),
    ),
    (
        "err_func_series_empty",
        QUERY_VERSION,
        query_select(("func", "generate_series", [], False, []), alias="f", returns=[("expr", ("i32", 1))]),
    ),
    (
        "err_func_columns_no_alias",
        QUERY_VERSION,
        query_select(
            ("func", "unnest", [("param", "a", ("i64", "arr"))], False, ["x"]), returns=[("fref", "unnest", "x")]
        ),
    ),
    (
        "err_func_too_many_columns",
        QUERY_VERSION,
        query_select(
            ("func", "unnest", [("param", "a", ("i64", "arr"))], False, ["x", "y"]),
            alias="f",
            returns=[("fref", "f", "x")],
        ),
    ),
    (
        "err_func_dup_columns",
        QUERY_VERSION,
        query_select(
            ("func", "unnest", [("param", "a", ("i64", "arr")), ("param", "b", ("i64", "arr"))], False, []),
            alias="f",
            returns=[("expr", ("i32", 1))],
        ),
    ),
    (
        "distinct_on",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME, USERS_POINTS],
            distinct_on=[USERS_NAME, ("bin", "plus", USERS_POINTS, ("i64", 1))],
            order=[(USERS_NAME, "asc"), (USERS_POINTS, "desc")],
        ),
    ),
    (
        "fetch_only",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            order=[(USERS_POINTS, "desc")],
            fetch=(("param", "n", ("i64",)), False),
            offset=("i64", 5),
        ),
    ),
    (
        "fetch_ties",
        QUERY_VERSION,
        query_select(
            USERS, alias="users", returns=[USERS_NAME], order=[(USERS_POINTS, "desc")], fetch=(("i32", 3), True)
        ),
    ),
    ("fetch_no_quantity", QUERY_VERSION, query_select(USERS, alias="users", returns=[USERS_NAME], fetch=(None, False))),
    (
        "err_fetch_and_limit",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], limit=("i64", 1), fetch=(("i64", 2), False)),
    ),
    (
        "err_fetch_ties_no_order",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], fetch=(("i64", 2), True)),
    ),
    (
        "err_fetch_type",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], fetch=(("param", "n", ("i64", "opt")), False)),
    ),
    (
        "locks",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name"))],
            joins=[("inner", POSTS, None, ("bin", "equals", POSTS_AUTHOR, ("fref", "u", "id")))],
            locks=[("update", ["u", "posts"], "nowait"), ("share", [], "skip_locked"), ("share", ["u"], "wait")],
        ),
    ),
    ("lock_plain", QUERY_VERSION, query_select(USERS, returns=[USERS_NAME], locks=[("update", ["users"], "wait")])),
    (
        "err_lock_distinct",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], distinct=True, locks=[("update", [], "wait")]),
    ),
    (
        "err_lock_group",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], group=[USERS_NAME], locks=[("share", [], "nowait")]),
    ),
    (
        "err_lock_unknown",
        QUERY_VERSION,
        query_select(
            USERS, alias="u", returns=[("named", "n", ("fref", "u", "name"))], locks=[("update", ["users"], "wait")]
        ),
    ),
    (
        "junctions",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            junctions=[
                ("union", inner_select(POSTS, alias="posts", returns=[POSTS_TITLE])),
                ("union_all", inner_select(USERS, alias="users", returns=[USERS_NICK])),
                ("intersect", select_body(POSTS, alias="posts", returns=[POSTS_TITLE])),
                ("intersect_all", inner_select(("empty",), returns=[("expr", ("str", "x"))])),
                (
                    "except",
                    inner_select(
                        USERS, alias="users", returns=[USERS_NAME], where=("bin", "equals", USERS_POINTS, ("i64", 0))
                    ),
                ),
                ("except_all", select_body(USERS, alias="users", returns=[USERS_NAME], distinct=True)),
            ],
            order=[(("fref", "", "name"), "asc")],
            limit=("i64", 5),
        ),
    ),
    (
        "select_body",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_ID],
            junctions=[
                (
                    "union",
                    select_body(
                        POSTS,
                        alias="p",
                        returns=[("named", "id", ("fref", "u", "id"))],
                        joins=[
                            ("inner", USERS, "u", ("bin", "equals", ("fref", "u", "id"), ("fref", "p", "author"))),
                            ("left", POSTS, "p2", ("bin", "equals", ("fref", "p2", "author"), ("fref", "p", "id"))),
                        ],
                        where=("bin", "greater_than", ("fref", "p", "likes"), ("i32", 1)),
                        group=[("fref", "u", "id")],
                        having=("bin", "greater_than", ("fn", "count", ("fref", "p", "title")), ("i64", 1)),
                        order=[(("fref", "u", "id"), "desc")],
                        limit=("i64", 10),
                        offset=("param", "off", ("i64",)),
                        distinct=True,
                        junctions=[("except", inner_select(USERS, alias="users", returns=[USERS_ID]))],
                    ),
                )
            ],
        ),
    ),
    (
        "select_body_sources",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            junctions=[
                (
                    "union",
                    select_body(
                        ("subsel", inner_select(USERS, alias="users", returns=[USERS_NAME])),
                        alias="s",
                        returns=[("fref", "s", "name")],
                    ),
                ),
                ("union", select_body(("empty",), returns=[("named", "name", ("str", "x"))])),
                (
                    "union",
                    select_body(
                        ("func", "unnest", [("param", "ns", ("str", "arr"))], False, []),
                        alias="f",
                        returns=[("fref", "f", "f")],
                    ),
                ),
            ],
        ),
    ),
    (
        "cte_plain",
        QUERY_VERSION,
        query_select(
            ("table_id", "rich"),
            returns=[("fref", "rich", "n")],
            with_=(
                False,
                [
                    (
                        "rich",
                        [("n", None)],
                        inner_select(
                            USERS,
                            alias="users",
                            returns=[("named", "n", USERS_NAME)],
                            where=("bin", "greater_than", USERS_POINTS, ("i64", 100)),
                        ),
                    ),
                    (
                        "poor",
                        [("n", ("str",)), ("p", None)],
                        select_body(
                            USERS, alias="users", returns=[("named", "n", USERS_NAME), ("named", "p", USERS_POINTS)]
                        ),
                    ),
                ],
            ),
        ),
    ),
    (
        "cte_alias",
        QUERY_VERSION,
        query_select(
            ("table_id", "c"),
            alias="x",
            returns=[("fref", "x", "v")],
            with_=(False, [("c", [("v", ("i64",))], inner_select(("empty",), returns=[("named", "v", ("i64", 1))]))]),
        ),
    ),
    (
        "cte_recursive",
        QUERY_VERSION,
        query_select(
            ("table_id", "cnt"),
            returns=[("fref", "cnt", "x")],
            with_=(
                True,
                [
                    (
                        "cnt",
                        [("x", ("i64",))],
                        inner_select(
                            ("empty",),
                            returns=[("named", "x", ("i64", 1))],
                            junctions=[
                                (
                                    "union_all",
                                    inner_select(
                                        ("table_id", "cnt"),
                                        returns=[("named", "x", ("bin", "plus", ("fref", "cnt", "x"), ("i64", 1)))],
                                        where=("bin", "less_than", ("fref", "cnt", "x"), ("i64", 10)),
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
        "select_body_new",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            junctions=[
                (
                    "union_all",
                    select_body(
                        USERS, new=True, returns=[USERS_NICK], where=("bin", "greater_than", USERS_POINTS, ("i64", 0))
                    ),
                )
            ],
        ),
    ),
    (
        "cte_writes",
        QUERY_VERSION,
        query_select(
            ("table_id", "ins"),
            returns=[
                ("fref", "ins", "nid"),
                (
                    "named",
                    "u",
                    (
                        "subsel",
                        inner_select(("table_id", "upd"), returns=[("expr", ("fn", "count", ("fref", "upd", "pts")))]),
                    ),
                ),
            ],
            with_=(
                False,
                [
                    (
                        "ins",
                        [("nid", None)],
                        (
                            "insert",
                            "posts",
                            [("author", ("i64", 1)), ("title", ("param", "t", ("str",)))],
                            {"returns": [("named", "nid", ("field", "posts", "id"))]},
                            "one",
                        ),
                    ),
                    (
                        "upd",
                        [("pts", ("i64",))],
                        (
                            "update",
                            "users",
                            [("points", ("i64", 0))],
                            {
                                "where": ("bin", "equals", USERS_ID, ("param", "uid", ("auto",))),
                                "returns": [("named", "pts", USERS_POINTS)],
                            },
                            "many",
                        ),
                    ),
                    (
                        "del",
                        [("gone", None)],
                        ("delete", "posts", {"returns": [("named", "gone", POSTS_TITLE)]}, "many"),
                    ),
                ],
            ),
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
                ("small", ("anyint", 2)),
            ],
            {"returns": [USERS_ID, ("named", "n2", ("bin", "plus", USERS_POINTS, ("i64", 1)))]},
            "one",
        ),
    ),
    (
        "insert_missing_bad",
        QUERY_VERSION,
        ("insert", "users", [("name", ("str", "x")), ("points", ("i64", 0))], {}, "none"),
    ),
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
            {"conflict": ("do_nothing_on", ["title", "author"]), "returns": [("field", "posts", "id")]},
            "maybe_one",
        ),
    ),
    (
        "insert_do_update",
        QUERY_VERSION,
        (
            "insert",
            "users",
            [
                ("name", ("param", "name", ("str",))),
                ("points", ("i64", 1)),
                ("score", ("f64", 2.0)),
                ("small", ("i16", 0)),
            ],
            {
                "conflict": (
                    "do_update",
                    ["name"],
                    [
                        ("points", ("bin", "plus", USERS_POINTS, ("fref", "excluded", "points"))),
                        ("nick", ("fref", "excluded", "nick")),
                    ],
                ),
                "returns": [USERS_POINTS],
            },
            "one",
        ),
    ),
    (
        "err_insert_do_update_no_target",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [("author", ("i64", 1)), ("title", ("str", "t"))],
            {"conflict": ("do_update", [], [("likes", ("i32", 1))])},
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
                    [[("i64", 1), ("str", "a")], [("param", "a2", ("i64",)), ("param", "t2", ("str",))]],
                ),
                "returns": [("field", "posts", "id")],
            },
            "many",
        ),
    ),
    (
        "insert_select",
        QUERY_VERSION,
        (
            "insert",
            "posts",
            [],
            {
                "select": (
                    ["author", "title"],
                    inner_select(
                        USERS,
                        alias="users",
                        returns=[USERS_POINTS, USERS_NAME],
                        where=("bin", "greater_than", USERS_POINTS, ("i64", 1)),
                    ),
                )
            },
            "none",
        ),
    ),
    (
        "err_insert_row_len",
        QUERY_VERSION,
        ("insert", "posts", [], {"rows": (["author", "title"], [[("i64", 1)]])}, "none"),
    ),
    (
        "err_insert_type",
        QUERY_VERSION,
        ("insert", "posts", [("author", ("str", "x")), ("title", ("str", "t"))], {}, "none"),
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
            {"where": ("bin", "equals", USERS_ID, ("param", "id", ("auto",))), "returns": [USERS_POINTS, USERS_NICK]},
            "maybe_one",
        ),
    ),
    (
        "update_from",
        QUERY_VERSION,
        (
            "update",
            "users",
            [
                ("points", ("fn", "coalesce", [("fref", "p", "author"), ("i64", 0)])),
                ("small", ("cast", ("fn", "coalesce", [("fref", "p", "likes"), ("i32", 0)]), ("i16",))),
            ],
            {
                "alias": "u",
                "from": [(POSTS, "p"), (("subsel", inner_select(USERS, alias="users", returns=[USERS_ID])), "s")],
                "where": (
                    "chain",
                    "and",
                    [
                        ("bin", "equals", ("fref", "u", "id"), ("fref", "p", "author")),
                        ("bin", "equals", ("fref", "s", "id"), ("fref", "u", "id")),
                    ],
                ),
                "returns": [("named", "pts", ("fref", "u", "points"))],
            },
            "many",
        ),
    ),
    (
        "update_all",
        QUERY_VERSION,
        ("update", "posts", [("likes", ("null", "i32")), ("body", ("str", "{}"))], {}, "none"),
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
        "delete_alias_ilike",
        QUERY_VERSION,
        (
            "delete",
            "users",
            {"alias": "x", "where": ("like", ("fref", "x", "name"), ("str", "a%"), None, True)},
            "none",
        ),
    ),
    (
        "delete_using",
        QUERY_VERSION,
        (
            "delete",
            "posts",
            {
                "alias": "p",
                "using": [(USERS, "u"), (("func", "unnest", [("param", "ids", ("i64", "arr"))], False, []), "i")],
                "where": (
                    "chain",
                    "and",
                    [
                        ("bin", "equals", ("fref", "u", "id"), ("fref", "p", "author")),
                        ("bin", "equals", ("fref", "i", "i"), ("fref", "u", "points")),
                    ],
                ),
                "returns": [("named", "t", ("fref", "p", "title")), ("named", "n", ("fref", "u", "name"))],
            },
            "many",
        ),
    ),
    (
        "delete_with",
        QUERY_VERSION,
        (
            "delete",
            "posts",
            {
                "with_": (
                    False,
                    [
                        (
                            "old",
                            [("a", None)],
                            inner_select(
                                USERS,
                                alias="users",
                                returns=[("named", "a", USERS_ID)],
                                where=("bin", "less_than", USERS_POINTS, ("i64", 0)),
                            ),
                        )
                    ],
                ),
                "where": (
                    "bin",
                    "in",
                    POSTS_AUTHOR,
                    ("subsel", inner_select(("table_id", "old"), returns=[("fref", "old", "a")])),
                ),
            },
            "none",
        ),
    ),
    ("delete_all", QUERY_VERSION, ("delete", "posts", {}, "none")),
    (
        "err_type_mismatch",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], where=("bin", "equals", USERS_NAME, ("i64", 1))),
    ),
    ("err_where_not_bool", QUERY_VERSION, query_select(USERS, alias="users", returns=[USERS_NAME], where=USERS_POINTS)),
    ("err_unknown_field", QUERY_VERSION, query_select(USERS, alias="users", returns=[("fref", "users", "nope")])),
    ("err_unknown_unqualified", QUERY_VERSION, query_select(USERS, alias="users", returns=[("fref", "", "nope")])),
    ("err_unknown_table", QUERY_VERSION, query_select(("table_id", "nope"), returns=[("expr", ("i32", 1))])),
    ("err_res_count_none", QUERY_VERSION, query_select(USERS, "none", alias="users", returns=[USERS_NAME])),
    ("err_no_returns", QUERY_VERSION, query_select(USERS, alias="users")),
    (
        "err_param_types",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            where=(
                "chain",
                "or",
                [
                    ("bin", "equals", USERS_NAME, ("param", "x", ("str",))),
                    ("bin", "equals", USERS_POINTS, ("param", "x", ("i64",))),
                ],
            ),
        ),
    ),
    (
        "err_unnamed_result",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("expr", ("bin", "plus", USERS_POINTS, ("i64", 1))), USERS_NAME]),
    ),
    (
        "err_dup_result",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME, ("named", "name", USERS_NICK)]),
    ),
    (
        "err_optional_assign",
        QUERY_VERSION,
        ("update", "users", [("points", ("param", "p", ("i64", "opt")))], {}, "none"),
    ),
    (
        "err_null_compare",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], where=("bin", "is", USERS_NAME, ("null", "str"))),
    ),
    (
        "err_null_compare_left",
        QUERY_VERSION,
        query_select(
            USERS, alias="users", returns=[USERS_NAME], where=("bin", "is_not", ("null", "i64"), USERS_POINTS)
        ),
    ),
    ("err_limit_type", QUERY_VERSION, query_select(USERS, alias="users", returns=[USERS_NAME], limit=("str", "x"))),
    (
        "err_offset_opt",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], offset=("param", "o", ("i64", "opt"))),
    ),
    (
        "err_logic_type",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[USERS_NAME], where=("chain", "and", [USERS_NAME, ("bool", True)])),
    ),
    (
        "err_chain_op",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("named", "x", ("chain", "plus", [USERS_POINTS, ("i64", 1)]))]),
    ),
    (
        "err_not_type",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("named", "x", ("prefix", "not", USERS_POINTS))]),
    ),
    (
        "err_ambiguous",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("fref", "", "name")], joins=[("cross", USERS, "u2", None)]),
    ),
    (
        "err_tuple_misuse",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("named", "x", ("tuple", [USERS_NAME, USERS_POINTS]))]),
    ),
    (
        "err_in_scalar",
        QUERY_VERSION,
        query_select(
            USERS, alias="users", returns=[USERS_NAME], where=("bin", "in", USERS_NAME, ("param", "n", ("str",)))
        ),
    ),
    (
        "err_in_len",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            where=(
                "bin",
                "in",
                ("tuple", [USERS_NAME, USERS_POINTS]),
                ("tuple", [("str", "a"), ("i64", 1), ("str", "b")]),
            ),
        ),
    ),
    (
        "err_row_compare_len",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            where=(
                "bin",
                "equals",
                ("tuple", [USERS_NAME, USERS_POINTS]),
                ("tuple", [("str", "a"), ("i64", 1), ("i64", 2)]),
            ),
        ),
    ),
    (
        "err_row_compare_type",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            where=("bin", "equals", ("tuple", [USERS_NAME, USERS_POINTS]), ("tuple", [("str", "a"), ("str", "b")])),
        ),
    ),
    (
        "err_is_json_type",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("named", "x", ("is_json", USERS_POINTS, False, None, None))]),
    ),
    (
        "err_like_type",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("named", "x", ("like", USERS_POINTS, ("str", "a"), None, False))]),
    ),
    (
        "err_array_mixed",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("named", "x", ("array", [("str", "a"), ("i32", 1)]))]),
    ),
    (
        "err_between_type",
        QUERY_VERSION,
        query_select(
            USERS, alias="users", returns=[("named", "x", ("between", USERS_NAME, False, ("i64", 1), ("i64", 2)))]
        ),
    ),
    (
        "err_case_type",
        QUERY_VERSION,
        query_select(
            USERS, alias="users", returns=[("named", "x", ("case", None, [(("bool", True), ("str", "a"))], ("i32", 1)))]
        ),
    ),
    (
        "err_case_cond",
        QUERY_VERSION,
        query_select(
            USERS, alias="users", returns=[("named", "x", ("case", None, [(USERS_NAME, ("str", "a"))], None))]
        ),
    ),
    (
        "err_cast_multi",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[
                (
                    "named",
                    "x",
                    (
                        "cast",
                        ("subsel", inner_select(USERS, alias="users", returns=[USERS_NAME, USERS_POINTS])),
                        ("str",),
                    ),
                )
            ],
        ),
    ),
    (
        "err_sum_type",
        QUERY_VERSION,
        query_select(USERS, alias="users", returns=[("named", "x", ("fn", "abs", USERS_NAME))]),
    ),
    (
        "err_join_on_type",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name"))],
            joins=[("inner", POSTS, "p", ("fref", "p", "title"))],
        ),
    ),
    (
        "err_junction_len",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            junctions=[("union", inner_select(USERS, alias="users", returns=[USERS_NAME, USERS_POINTS]))],
        ),
    ),
    (
        "err_junction_type",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            junctions=[("union", select_body(USERS, alias="users", returns=[USERS_POINTS]))],
        ),
    ),
    (
        "err_cte_len",
        QUERY_VERSION,
        query_select(
            ("table_id", "c"),
            returns=[("fref", "c", "a")],
            with_=(
                False,
                [
                    (
                        "c",
                        [("a", None), ("b", None)],
                        inner_select(USERS, alias="users", returns=[("named", "a", USERS_NAME)]),
                    )
                ],
            ),
        ),
    ),
    (
        "err_cte_type",
        QUERY_VERSION,
        query_select(
            ("table_id", "c"),
            returns=[("fref", "c", "a")],
            with_=(
                False,
                [("c", [("a", ("i64",))], inner_select(USERS, alias="users", returns=[("named", "a", USERS_NAME)]))],
            ),
        ),
    ),
    (
        "err_sb_limit_type",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[USERS_NAME],
            junctions=[("union", select_body(USERS, alias="users", returns=[USERS_NAME], limit=("str", "x")))],
        ),
    ),
    (
        "err_subsel_multi",
        QUERY_VERSION,
        query_select(
            USERS,
            alias="users",
            returns=[
                ("named", "x", ("subsel", inner_select(USERS, alias="users", returns=[USERS_NAME, USERS_POINTS])))
            ],
        ),
    ),
    (
        "err_update_unknown_field",
        QUERY_VERSION,
        ("update", "users", [("points", ("fref", "users", "nope"))], {}, "none"),
    ),
    ("err_delete_where_type", QUERY_VERSION, ("delete", "users", {"where": ("str", "x")}, "none")),
]

CUSTOM_VERSION = [
    ("custom", "status", "Status", "i32"),
    ("custom", "level", "Level", "i32"),
    ("custom", "stamp", "Stamp", "utctime_ms"),
    ("table", "t"),
    ("field", "t", "s", ("ct:status",)),
    ("field", "t", "l", ("ct:level", "opt")),
    ("field", "t", "n", ("i32",)),
    ("field", "t", "at", ("utctime_s",)),
    ("field", "t", "atms", ("utctime_ms", "opt")),
    ("field", "t", "st", ("ct:stamp",)),
]
CUSTOM_STATUS = ("field", "t", "s")
CUSTOM_LEVEL = ("field", "t", "l")
CUSTOM_NUMBER = ("field", "t", "n")
CUSTOM_AT = ("field", "t", "at")
CUSTOM_AT_MILLISECONDS = ("field", "t", "atms")
CUSTOM_STAMP = ("field", "t", "st")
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
                ("named", "b", ("cast", CUSTOM_NUMBER, ("ct:level", "opt"))),
                ("named", "c", ("param", "pl", ("ct:level", "arr"))),
                ("named", "d", ("fn", "coalesce", [CUSTOM_LEVEL, ("param", "dl", ("ct:level",))])),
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
        "err_custom_mismatch",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE, alias="t", returns=[CUSTOM_NUMBER], where=("bin", "equals", CUSTOM_STATUS, CUSTOM_LEVEL)
        ),
    ),
    ("err_custom_assign", CUSTOM_VERSION, ("update", "t", [("s", ("param", "x", ("ct:level",)))], {}, "none")),
    (
        "err_custom_array_mixed",
        CUSTOM_VERSION,
        query_select(CUSTOM_TABLE, alias="t", returns=[("named", "x", ("array", [CUSTOM_STATUS, CUSTOM_LEVEL]))]),
    ),
    (
        "time_types",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE,
            alias="t",
            returns=[
                CUSTOM_AT,
                CUSTOM_AT_MILLISECONDS,
                ("named", "a", ("bin", "less_than", CUSTOM_AT, ("utc", 1700000000000))),
                ("named", "b", ("bin", "greater_than", CUSTOM_AT_MILLISECONDS, ("param", "since", ("utctime_ms",)))),
                ("named", "c", ("fn", "max", CUSTOM_AT)),
                ("named", "d", ("bin", "equals", CUSTOM_STAMP, ("param", "st", ("ct:stamp",)))),
            ],
            where=("between", CUSTOM_AT, False, ("utc", 0), ("param", "until", ("utctime_s",))),
        ),
    ),
    (
        "err_time_fixed_compare",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE,
            alias="t",
            returns=[CUSTOM_NUMBER],
            where=("bin", "less_than", CUSTOM_AT, ("fixed", 1700000000000, 60)),
        ),
    ),
    (
        "err_time_mismatch",
        CUSTOM_VERSION,
        query_select(
            CUSTOM_TABLE, alias="t", returns=[CUSTOM_NUMBER], where=("bin", "equals", CUSTOM_AT, CUSTOM_AT_MILLISECONDS)
        ),
    ),
    (
        "time_update_insert",
        CUSTOM_VERSION,
        (
            "insert",
            "t",
            [
                ("s", ("i32", 1)),
                ("n", ("i32", 2)),
                ("at", ("utc", 1000)),
                ("atms", ("param", "ms", ("utctime_ms", "opt"))),
                ("st", ("param", "st", ("ct:stamp",))),
            ],
            {"returns": [CUSTOM_AT]},
            "one",
        ),
    ),
]
