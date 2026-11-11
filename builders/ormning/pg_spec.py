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


def peel_bananna(pk_field, fk_local, fk_remote_table="bananna"):
    return [
        ("table", "bananna"),
        ("field", "bananna", "hizat", ("str",)),
        ("pk", "bananna", "hizat_pk", [pk_field], None),
        ("table", "peel"),
        ("field", "peel", "bananna_hizat", ("str",)),
        ("fk", "peel", "peel_bananna", fk_remote_table, [(fk_local, pk_field)], None),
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

QV = [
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
QV = [op if op[0] != "unique_index" else ("index", op[1], op[2], op[3], True, None) for op in QV]

U_ID = ("field", "users", "id")
U_NAME = ("field", "users", "name")
U_POINTS = ("field", "users", "points")
U_NICK = ("field", "users", "nick")
U_SCORE = ("field", "users", "score")
U_SMALL = ("field", "users", "small")
P_AUTHOR = ("field", "posts", "author")
P_TITLE = ("field", "posts", "title")
P_LIKES = ("field", "posts", "likes")
P_BODY = ("field", "posts", "body")
USERS = ("table", "users")
POSTS = ("table", "posts")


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


QUERIES = [
    (
        "select_basic",
        QV,
        q_sel(USERS, returns=[U_NAME, U_POINTS], where=("fn", "field_eq", "name_p", "users", "name"), alias="users"),
    ),
    ("select_new", QV, q_sel(USERS, new=True, returns=[U_ID, U_NAME], where=("bin", "equals", U_ID, ("i64", 3)))),
    (
        "select_clauses",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[("named", "total", ("bin", "plus", U_POINTS, ("i64", 1))), U_NICK],
            order=[(U_POINTS, "desc"), (U_NAME, "asc_nulls_last"), (U_NICK, "desc_nulls_first")],
            limit=("param", "lim", ("i64",)),
            offset=("i64", 10),
            distinct=True,
        ),
    ),
    ("select_unaliased", QV, q_sel(USERS, returns=[U_NAME], order=[(U_ID, "asc"), (U_POINTS, "asc_nulls_first")])),
    (
        "select_literals",
        QV,
        q_sel(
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
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("bin", "plus", U_POINTS, ("i64", 1)),
                ("bin", "minus", U_POINTS, ("anyint", 1)),
                ("bin", "multiply", U_SCORE, ("anyfloat", 2.0)),
                ("bin", "divide", U_SCORE, ("f64", 3.0)),
                ("bin", "mod", U_POINTS, ("i64", 7)),
                ("bin", "bitwise_and", U_POINTS, ("i64", 3)),
                ("bin", "bitwise_or", U_POINTS, ("i64", 4)),
                ("bin", "bitwise_xor", U_POINTS, ("i64", 5)),
                ("bin", "bitwise_shift_left", U_POINTS, ("i64", 1)),
                ("bin", "bitwise_shift_right", U_POINTS, ("i64", 2)),
                ("bin", "string_concat", U_NAME, U_NICK),
                ("bin", "plus", U_SMALL, ("anyint", 1)),
                ("bin", "plus", ("anyint", 1), U_SMALL),
                ("bin", "plus", ("bin", "multiply", U_POINTS, ("i64", 2)), ("bin", "minus", U_POINTS, ("i64", 1))),
                ("bin", "plus", ("anyint", 1), ("anyfloat", 0.5)),
                ("bin", "multiply", ("anyfloat", 2.5), ("f32", 1.0)),
            ),
        ),
    ),
    (
        "binops_compare",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("bin", "equals", U_POINTS, ("i64", 1)),
                ("bin", "not_equals", U_NAME, ("str", "x")),
                ("bin", "less_than", U_POINTS, ("anyint", 2)),
                ("bin", "less_than_equal_to", U_SCORE, ("anyfloat", 2.5)),
                ("bin", "greater_than", U_NICK, ("str", "m")),
                ("bin", "greater_than_equal_to", U_POINTS, ("i64", 0)),
                ("bin", "is", U_NICK, ("null", "str")),
                ("bin", "is_not", ("null", "str"), U_NICK),
                ("bin", "is_distinct_from", U_NICK, ("str", "x")),
                ("bin", "is_not_distinct_from", U_NICK, ("str", "y")),
                ("bin", "like", U_NAME, ("str", "a%")),
                ("bin", "ilike", U_NICK, ("str", "A%")),
                ("bin", "glob", U_NAME, ("str", "a*")),
                ("bin", "regexp", U_NAME, ("str", "^a")),
                ("bin", "match", U_NAME, ("str", "a")),
                ("bin", "equals", ("bin", "plus", U_POINTS, ("i64", 1)), ("i64", 2)),
            ),
        ),
    ),
    (
        "exprs_misc",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("case", None, [(("bin", "greater_than", U_POINTS, ("i64", 5)), ("str", "big"))], ("str", "small")),
                ("case", U_POINTS, [(("i64", 1), ("i32", 10)), (("i64", 2), ("i32", 20))], None),
                ("cast", U_POINTS, ("f64",)),
                ("cast", U_NAME, ("auto",)),
                ("cast", U_NICK, ("i32", "opt")),
                ("collate", U_NAME, "C"),
                ("collate", U_NAME, 'we"ird'),
                ("between", U_POINTS, True, ("i64", 1), ("i64", 9)),
                ("between", U_SCORE, False, ("anyfloat", 0.5), ("f64", 9.5)),
                ("paren", ("bin", "multiply", ("paren", ("bin", "minus", U_POINTS, ("i64", 1))), ("anyint", 2))),
                ("prefix", "not", ("bin", "is", U_NICK, ("null", "str"))),
                ("prefix", "minus", U_POINTS),
                ("prefix", "bitwise_not", U_POINTS),
                ("chain", "and", [("bool", True), ("bin", "equals", U_POINTS, ("i64", 1)), ("bool", False)]),
                (
                    "chain",
                    "or",
                    [("bin", "equals", U_NAME, ("str", "a")), ("bin", "and", ("bool", True), ("bool", False))],
                ),
                ("chain", "and", [("chain", "or", [("bool", True), ("bool", False)]), ("bool", True)]),
            ),
        ),
    ),
    (
        "helper_fns",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("fn", "coalesce", [U_NICK, ("str", "none")]),
                ("fn", "coalesce", [U_NICK, ("null", "str")]),
                ("fn", "nullif", U_NAME, ("str", "")),
                ("fn", "length", U_NICK),
                ("fn", "abs", U_POINTS),
                ("fn", "abs", U_SCORE),
                ("fn", "str_to_str", "lower", U_NAME),
                ("fn", "str_to_str", "upper", U_NICK),
                ("fn", "fixed", "random", [], "f64", "never"),
                ("fn", "fixed", "char_length", [U_NICK], "i32", "any_arg"),
                ("fn", "fixed", "now", [], "utctime_ms", "always"),
                ("fn", "same_as_first", "round", [U_SCORE, ("i32", 2)]),
                ("fn", "same_as_first", "greatest", [U_NICK, U_NAME]),
            ),
        ),
    ),
    (
        "aggregates",
        QV,
        q_sel(
            POSTS,
            alias="posts",
            returns=letters(
                ("fn", "count", P_TITLE),
                ("fn", "count_distinct", P_AUTHOR),
                ("fn", "sum", P_LIKES),
                ("fn", "sum", P_AUTHOR),
                ("fn", "avg", P_LIKES),
                ("fn", "max", P_TITLE),
                ("fn", "min", P_AUTHOR),
                ("call", "string_agg", [P_TITLE, ("str", ", ")], ("str", "opt"), None, False, [(P_TITLE, "desc")]),
                ("call", "count", [P_AUTHOR], ("i64",), ("bin", "greater_than", P_LIKES, ("i32", 3)), True, []),
                (
                    "call",
                    "array_agg",
                    [P_LIKES],
                    ("i32", "opt", "arr"),
                    ("bool", True),
                    False,
                    [(P_AUTHOR, "asc"), (P_TITLE, "desc_nulls_last")],
                ),
            ),
        ),
    ),
    (
        "like_forms",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("like", U_NAME, ("param", "pat", ("str",)), None, False),
                ("like", U_NICK, ("str", "a!%%"), ("str", "!"), False),
                ("like", U_NAME, ("str", "A%"), None, True),
                ("like", U_NICK, U_NAME, ("str", "\\"), True),
            ),
        ),
    ),
    (
        "is_json",
        QV,
        q_sel(
            POSTS,
            alias="posts",
            returns=letters(
                ("is_json", P_BODY, False, None, None),
                ("is_json", P_TITLE, True, None, None),
                ("is_json", P_BODY, False, "value", None),
                ("is_json", P_BODY, False, "scalar", True),
                ("is_json", P_BODY, True, "array", False),
                ("is_json", P_BODY, False, "object", True),
                ("is_json", P_TITLE, False, None, False),
                ("is_json", ("bin", "string_concat", P_TITLE, ("str", "x")), False, "object", None),
            ),
        ),
    ),
    (
        "tuples",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                (
                    "bin",
                    "equals",
                    ("tuple", [U_NAME, U_POINTS]),
                    ("tuple", [("param", "n", ("str",)), ("param", "p", ("i64",))]),
                ),
                ("bin", "less_than", ("tuple", [U_POINTS, U_SCORE]), ("tuple", [("i64", 1), ("f64", 2.0)])),
                ("bin", "is_distinct_from", ("tuple", [U_NICK, U_NAME]), ("tuple", [("str", "a"), ("str", "b")])),
                (
                    "bin",
                    "in",
                    ("tuple", [U_NAME, U_POINTS]),
                    ("tuple", [("tuple", [("str", "a"), ("i64", 1)]), ("tuple", [("str", "b"), ("i64", 2)])]),
                ),
                ("bin", "equals", ("tuple", [U_POINTS]), ("tuple", [("i64", 4)])),
            ),
        ),
    ),
    (
        "in_forms",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("bin", "in", U_POINTS, ("tuple", [("i64", 1), ("i64", 2), ("anyint", 3)])),
                ("bin", "not_in", U_NAME, ("tuple", [("str", "a")])),
                ("bin", "in", U_ID, ("param", "ids", ("auto", "arr"))),
                ("bin", "in", U_POINTS, ("tuple", [("param", "pts", ("i64", "arr"))])),
                ("bin", "not_in", U_NAME, ("array", [("str", "a"), ("str", "b")])),
                ("bin", "not_in", U_NICK, ("param", "nicks", ("str", "arr"))),
                ("bin", "in", U_POINTS, ("subsel", sel(POSTS, alias="posts", returns=[P_AUTHOR]))),
                ("bin", "not_in", U_ID, ("subsel", sel(POSTS, alias="posts", returns=[P_AUTHOR]))),
            ),
        ),
    ),
    (
        "arrays",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=letters(
                ("array", [("i32", 1), ("i32", 2), ("anyint", 3)]),
                ("array", [U_NAME, U_NICK]),
                ("array", [("param", "x", ("f64",))]),
                ("array", [("anyint", 1), ("anyfloat", 2.5)]),
                ("param", "y", ("str", "arr")),
                ("param", "z", ("i64", "opt", "arr")),
            ),
        ),
    ),
    (
        "params_reuse",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[
                U_NAME,
                ("named", "again", ("param", "b", ("i64",))),
                ("named", "g", ("fn", "field_param", "g", "users", "id")),
            ],
            where=(
                "chain",
                "and",
                [
                    ("bin", "equals", U_POINTS, ("param", "b", ("i64",))),
                    ("bin", "equals", U_NAME, ("param", "a", ("str",))),
                    ("bin", "not_equals", U_NICK, ("param", "a", ("str",))),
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
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            where=("fn", "or", [("fn", "and", [("bool", True), ("bool", False)]), ("bool", True)]),
        ),
    ),
    (
        "window",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[
                U_NAME,
                ("named", "rn", ("window", ("fn", "row_number"), [U_NICK], [(U_POINTS, "desc")], None)),
                (
                    "named",
                    "run",
                    (
                        "window",
                        ("fn", "sum", U_POINTS),
                        [],
                        [(U_ID, "asc")],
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
                        [U_NAME, U_NICK],
                        [(U_SCORE, "asc"), (U_ID, "desc")],
                        ("groups", ("current_row",), ("unbounded_following",), "group"),
                    ),
                ),
                (
                    "named",
                    "mx",
                    (
                        "window",
                        ("fn", "max", U_SCORE),
                        [],
                        [(U_ID, "asc")],
                        ("rows", ("unbounded_preceding",), ("following", ("i64", 3)), "no_others"),
                    ),
                ),
                (
                    "named",
                    "mn",
                    (
                        "window",
                        ("fn", "min", U_SCORE),
                        [U_SMALL],
                        [],
                        ("range", ("preceding", ("anyint", 1)), ("following", ("anyint", 1)), "current_row"),
                    ),
                ),
            ],
        ),
    ),
    (
        "subselect",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[
                U_NAME,
                (
                    "named",
                    "best",
                    (
                        "subsel",
                        sel(
                            POSTS,
                            alias="posts",
                            returns=[("expr", ("fn", "max", P_LIKES))],
                            where=("bin", "equals", P_AUTHOR, U_ID),
                        ),
                    ),
                ),
            ],
            where=(
                "bin",
                "greater_than",
                U_POINTS,
                ("subsel", sel(USERS, alias="u2", returns=[("expr", ("fn", "min", ("fref", "u2", "points")))])),
            ),
        ),
    ),
    (
        "exists",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME, ("named", "e", ("exists", sel(("empty",), returns=[("expr", ("i32", 1))])))],
            where=(
                "prefix",
                "not",
                (
                    "exists",
                    sel(POSTS, alias="posts", returns=[("expr", ("i32", 1))], where=("bin", "equals", P_AUTHOR, U_ID)),
                ),
            ),
        ),
    ),
    (
        "group_having",
        QV,
        q_sel(
            POSTS,
            alias="posts",
            returns=[P_AUTHOR, ("named", "n", ("fn", "count", P_TITLE)), ("named", "s", ("fn", "sum", P_LIKES))],
            group=[P_AUTHOR, P_LIKES],
            having=("bin", "greater_than", ("fn", "count", P_TITLE), ("anyint", 1)),
            order=[(("fref", "", "n"), "desc"), (("fref", "", "s"), "asc")],
        ),
    ),
    (
        "join_types",
        QV,
        q_sel(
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
        QV,
        q_sel(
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
        QV,
        q_sel(
            USERS,
            returns=[U_NAME, P_TITLE],
            joins=[("inner", POSTS, None, ("bin", "equals", P_AUTHOR, U_ID))],
            where=("bin", "equals", ("fref", "", "title"), ("str", "t")),
        ),
    ),
    (
        "join_lateral",
        QV,
        q_sel(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name")), ("named", "t", ("fref", "lp", "title"))],
            joins=[
                (
                    "left",
                    (
                        "lateral",
                        sel(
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
        QV,
        q_sel(
            ("subsel", sel(USERS, alias="users", returns=[("named", "nm", U_NAME), U_POINTS])),
            alias="s",
            returns=[("fref", "s", "nm")],
            where=("bin", "greater_than", ("fref", "s", "points"), ("i64", 3)),
        ),
    ),
    (
        "source_lateral",
        QV,
        q_sel(
            ("lateral", sel(USERS, alias="users", returns=[("named", "nm", U_NAME)])),
            alias="s",
            returns=[("fref", "s", "nm")],
        ),
    ),
    (
        "func_unnest",
        QV,
        q_sel(
            ("func", "unnest", [("param", "vals", ("i64", "arr"))], False, []),
            alias="v",
            returns=[("fref", "v", "v")],
        ),
    ),
    (
        "func_unnest_unaliased",
        QV,
        q_sel(
            ("func", "unnest", [("param", "vals", ("str", "arr"))], False, []), returns=[("fref", "unnest", "unnest")]
        ),
    ),
    (
        "func_unnest_columns",
        QV,
        q_sel(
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
        QV,
        q_sel(
            ("func", "unnest", [("param", "a", ("i64", "arr")), ("param", "b", ("str", "arr"))], True, ["x"]),
            alias="t",
            returns=[("fref", "t", "x"), ("fref", "t", "unnest"), ("fref", "t", "ordinality")],
        ),
    ),
    (
        "func_unnest_ordinality",
        QV,
        q_sel(
            ("func", "unnest", [("array", [("i32", 1), ("i32", 2)])], True, []),
            alias="u",
            returns=[("fref", "u", "u"), ("fref", "u", "ordinality")],
        ),
    ),
    (
        "func_generate_series",
        QV,
        q_sel(
            ("func", "generate_series", [("i64", 1), ("param", "n", ("i64", "opt")), ("i64", 2)], False, []),
            alias="g",
            returns=[("fref", "g", "g")],
        ),
    ),
    (
        "func_generate_series_cols",
        QV,
        q_sel(
            ("func", "generate_series", [("i32", 1), ("i32", 5)], True, ["i", "o"]),
            alias="g",
            returns=[("fref", "g", "i"), ("fref", "g", "o")],
        ),
    ),
    (
        "func_join",
        QV,
        q_sel(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name")), ("named", "x", ("fref", "s", "s"))],
            joins=[("cross", ("func", "generate_series", [("i64", 1), ("fref", "u", "points")], False, []), "s", None)],
        ),
    ),
    (
        "err_func_unsupported",
        QV,
        q_sel(("func", "foo", [("i32", 1)], False, []), alias="f", returns=[("fref", "f", "foo")]),
    ),
    (
        "err_func_unnest_scalar",
        QV,
        q_sel(("func", "unnest", [("i32", 1)], False, []), alias="f", returns=[("fref", "f", "f")]),
    ),
    (
        "err_func_series_empty",
        QV,
        q_sel(("func", "generate_series", [], False, []), alias="f", returns=[("expr", ("i32", 1))]),
    ),
    (
        "err_func_columns_no_alias",
        QV,
        q_sel(("func", "unnest", [("param", "a", ("i64", "arr"))], False, ["x"]), returns=[("fref", "unnest", "x")]),
    ),
    (
        "err_func_too_many_columns",
        QV,
        q_sel(
            ("func", "unnest", [("param", "a", ("i64", "arr"))], False, ["x", "y"]),
            alias="f",
            returns=[("fref", "f", "x")],
        ),
    ),
    (
        "err_func_dup_columns",
        QV,
        q_sel(
            ("func", "unnest", [("param", "a", ("i64", "arr")), ("param", "b", ("i64", "arr"))], False, []),
            alias="f",
            returns=[("expr", ("i32", 1))],
        ),
    ),
    (
        "distinct_on",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME, U_POINTS],
            distinct_on=[U_NAME, ("bin", "plus", U_POINTS, ("i64", 1))],
            order=[(U_NAME, "asc"), (U_POINTS, "desc")],
        ),
    ),
    (
        "fetch_only",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            order=[(U_POINTS, "desc")],
            fetch=(("param", "n", ("i64",)), False),
            offset=("i64", 5),
        ),
    ),
    (
        "fetch_ties",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], order=[(U_POINTS, "desc")], fetch=(("i32", 3), True)),
    ),
    ("fetch_no_quantity", QV, q_sel(USERS, alias="users", returns=[U_NAME], fetch=(None, False))),
    (
        "err_fetch_and_limit",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], limit=("i64", 1), fetch=(("i64", 2), False)),
    ),
    ("err_fetch_ties_no_order", QV, q_sel(USERS, alias="users", returns=[U_NAME], fetch=(("i64", 2), True))),
    (
        "err_fetch_type",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], fetch=(("param", "n", ("i64", "opt")), False)),
    ),
    (
        "locks",
        QV,
        q_sel(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name"))],
            joins=[("inner", POSTS, None, ("bin", "equals", P_AUTHOR, ("fref", "u", "id")))],
            locks=[("update", ["u", "posts"], "nowait"), ("share", [], "skip_locked"), ("share", ["u"], "wait")],
        ),
    ),
    ("lock_plain", QV, q_sel(USERS, returns=[U_NAME], locks=[("update", ["users"], "wait")])),
    (
        "err_lock_distinct",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], distinct=True, locks=[("update", [], "wait")]),
    ),
    (
        "err_lock_group",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], group=[U_NAME], locks=[("share", [], "nowait")]),
    ),
    (
        "err_lock_unknown",
        QV,
        q_sel(USERS, alias="u", returns=[("named", "n", ("fref", "u", "name"))], locks=[("update", ["users"], "wait")]),
    ),
    (
        "junctions",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            junctions=[
                ("union", sel(POSTS, alias="posts", returns=[P_TITLE])),
                ("union_all", sel(USERS, alias="users", returns=[U_NICK])),
                ("intersect", sb(POSTS, alias="posts", returns=[P_TITLE])),
                ("intersect_all", sel(("empty",), returns=[("expr", ("str", "x"))])),
                ("except", sel(USERS, alias="users", returns=[U_NAME], where=("bin", "equals", U_POINTS, ("i64", 0)))),
                ("except_all", sb(USERS, alias="users", returns=[U_NAME], distinct=True)),
            ],
            order=[(("fref", "", "name"), "asc")],
            limit=("i64", 5),
        ),
    ),
    (
        "select_body",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_ID],
            junctions=[
                (
                    "union",
                    sb(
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
                        junctions=[("except", sel(USERS, alias="users", returns=[U_ID]))],
                    ),
                )
            ],
        ),
    ),
    (
        "select_body_sources",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            junctions=[
                (
                    "union",
                    sb(
                        ("subsel", sel(USERS, alias="users", returns=[U_NAME])),
                        alias="s",
                        returns=[("fref", "s", "name")],
                    ),
                ),
                ("union", sb(("empty",), returns=[("named", "name", ("str", "x"))])),
                (
                    "union",
                    sb(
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
        QV,
        q_sel(
            ("table_id", "rich"),
            returns=[("fref", "rich", "n")],
            with_=(
                False,
                [
                    (
                        "rich",
                        [("n", None)],
                        sel(
                            USERS,
                            alias="users",
                            returns=[("named", "n", U_NAME)],
                            where=("bin", "greater_than", U_POINTS, ("i64", 100)),
                        ),
                    ),
                    (
                        "poor",
                        [("n", ("str",)), ("p", None)],
                        sb(USERS, alias="users", returns=[("named", "n", U_NAME), ("named", "p", U_POINTS)]),
                    ),
                ],
            ),
        ),
    ),
    (
        "cte_alias",
        QV,
        q_sel(
            ("table_id", "c"),
            alias="x",
            returns=[("fref", "x", "v")],
            with_=(False, [("c", [("v", ("i64",))], sel(("empty",), returns=[("named", "v", ("i64", 1))]))]),
        ),
    ),
    (
        "cte_recursive",
        QV,
        q_sel(
            ("table_id", "cnt"),
            returns=[("fref", "cnt", "x")],
            with_=(
                True,
                [
                    (
                        "cnt",
                        [("x", ("i64",))],
                        sel(
                            ("empty",),
                            returns=[("named", "x", ("i64", 1))],
                            junctions=[
                                (
                                    "union_all",
                                    sel(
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
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            junctions=[
                (
                    "union_all",
                    sb(USERS, new=True, returns=[U_NICK], where=("bin", "greater_than", U_POINTS, ("i64", 0))),
                )
            ],
        ),
    ),
    (
        "cte_writes",
        QV,
        q_sel(
            ("table_id", "ins"),
            returns=[
                ("fref", "ins", "nid"),
                (
                    "named",
                    "u",
                    ("subsel", sel(("table_id", "upd"), returns=[("expr", ("fn", "count", ("fref", "upd", "pts")))])),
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
                                "where": ("bin", "equals", U_ID, ("param", "uid", ("auto",))),
                                "returns": [("named", "pts", U_POINTS)],
                            },
                            "many",
                        ),
                    ),
                    ("del", [("gone", None)], ("delete", "posts", {"returns": [("named", "gone", P_TITLE)]}, "many")),
                ],
            ),
        ),
    ),
    (
        "insert_values",
        QV,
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
            {"returns": [U_ID, ("named", "n2", ("bin", "plus", U_POINTS, ("i64", 1)))]},
            "one",
        ),
    ),
    ("insert_missing_bad", QV, ("insert", "users", [("name", ("str", "x")), ("points", ("i64", 0))], {}, "none")),
    (
        "insert_do_nothing",
        QV,
        ("insert", "posts", [("author", ("i64", 1)), ("title", ("str", "t"))], {"conflict": ("do_nothing",)}, "none"),
    ),
    (
        "insert_do_nothing_on",
        QV,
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
        QV,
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
                        ("points", ("bin", "plus", U_POINTS, ("fref", "excluded", "points"))),
                        ("nick", ("fref", "excluded", "nick")),
                    ],
                ),
                "returns": [U_POINTS],
            },
            "one",
        ),
    ),
    (
        "err_insert_do_update_no_target",
        QV,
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
        QV,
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
        QV,
        (
            "insert",
            "posts",
            [],
            {
                "select": (
                    ["author", "title"],
                    sel(
                        USERS,
                        alias="users",
                        returns=[U_POINTS, U_NAME],
                        where=("bin", "greater_than", U_POINTS, ("i64", 1)),
                    ),
                )
            },
            "none",
        ),
    ),
    ("err_insert_row_len", QV, ("insert", "posts", [], {"rows": (["author", "title"], [[("i64", 1)]])}, "none")),
    ("err_insert_type", QV, ("insert", "posts", [("author", ("str", "x")), ("title", ("str", "t"))], {}, "none")),
    (
        "update_basic",
        QV,
        (
            "update",
            "users",
            [
                ("points", ("bin", "plus", U_POINTS, ("param", "inc", ("i64",)))),
                ("nick", ("param", "nick", ("str", "opt"))),
            ],
            {"where": ("bin", "equals", U_ID, ("param", "id", ("auto",))), "returns": [U_POINTS, U_NICK]},
            "maybe_one",
        ),
    ),
    (
        "update_from",
        QV,
        (
            "update",
            "users",
            [
                ("points", ("fn", "coalesce", [("fref", "p", "author"), ("i64", 0)])),
                ("small", ("cast", ("fn", "coalesce", [("fref", "p", "likes"), ("i32", 0)]), ("i16",))),
            ],
            {
                "alias": "u",
                "from": [(POSTS, "p"), (("subsel", sel(USERS, alias="users", returns=[U_ID])), "s")],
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
    ("update_all", QV, ("update", "posts", [("likes", ("null", "i32")), ("body", ("str", "{}"))], {}, "none")),
    (
        "delete_like",
        QV,
        (
            "delete",
            "users",
            {
                "where": ("like", U_NAME, ("param", "pat", ("str",)), ("str", "\\"), False),
                "returns": [("named", "gone", U_NAME)],
            },
            "many",
        ),
    ),
    (
        "delete_alias_ilike",
        QV,
        (
            "delete",
            "users",
            {"alias": "x", "where": ("like", ("fref", "x", "name"), ("str", "a%"), None, True)},
            "none",
        ),
    ),
    (
        "delete_using",
        QV,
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
        QV,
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
                            sel(
                                USERS,
                                alias="users",
                                returns=[("named", "a", U_ID)],
                                where=("bin", "less_than", U_POINTS, ("i64", 0)),
                            ),
                        )
                    ],
                ),
                "where": ("bin", "in", P_AUTHOR, ("subsel", sel(("table_id", "old"), returns=[("fref", "old", "a")]))),
            },
            "none",
        ),
    ),
    ("delete_all", QV, ("delete", "posts", {}, "none")),
    (
        "err_type_mismatch",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], where=("bin", "equals", U_NAME, ("i64", 1))),
    ),
    ("err_where_not_bool", QV, q_sel(USERS, alias="users", returns=[U_NAME], where=U_POINTS)),
    ("err_unknown_field", QV, q_sel(USERS, alias="users", returns=[("fref", "users", "nope")])),
    ("err_unknown_unqualified", QV, q_sel(USERS, alias="users", returns=[("fref", "", "nope")])),
    ("err_unknown_table", QV, q_sel(("table_id", "nope"), returns=[("expr", ("i32", 1))])),
    ("err_res_count_none", QV, q_sel(USERS, "none", alias="users", returns=[U_NAME])),
    ("err_no_returns", QV, q_sel(USERS, alias="users")),
    (
        "err_param_types",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            where=(
                "chain",
                "or",
                [
                    ("bin", "equals", U_NAME, ("param", "x", ("str",))),
                    ("bin", "equals", U_POINTS, ("param", "x", ("i64",))),
                ],
            ),
        ),
    ),
    (
        "err_unnamed_result",
        QV,
        q_sel(USERS, alias="users", returns=[("expr", ("bin", "plus", U_POINTS, ("i64", 1))), U_NAME]),
    ),
    ("err_dup_result", QV, q_sel(USERS, alias="users", returns=[U_NAME, ("named", "name", U_NICK)])),
    ("err_optional_assign", QV, ("update", "users", [("points", ("param", "p", ("i64", "opt")))], {}, "none")),
    (
        "err_null_compare",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], where=("bin", "is", U_NAME, ("null", "str"))),
    ),
    (
        "err_null_compare_left",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], where=("bin", "is_not", ("null", "i64"), U_POINTS)),
    ),
    ("err_limit_type", QV, q_sel(USERS, alias="users", returns=[U_NAME], limit=("str", "x"))),
    ("err_offset_opt", QV, q_sel(USERS, alias="users", returns=[U_NAME], offset=("param", "o", ("i64", "opt")))),
    (
        "err_logic_type",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], where=("chain", "and", [U_NAME, ("bool", True)])),
    ),
    (
        "err_chain_op",
        QV,
        q_sel(USERS, alias="users", returns=[("named", "x", ("chain", "plus", [U_POINTS, ("i64", 1)]))]),
    ),
    ("err_not_type", QV, q_sel(USERS, alias="users", returns=[("named", "x", ("prefix", "not", U_POINTS))])),
    (
        "err_ambiguous",
        QV,
        q_sel(USERS, alias="users", returns=[("fref", "", "name")], joins=[("cross", USERS, "u2", None)]),
    ),
    ("err_tuple_misuse", QV, q_sel(USERS, alias="users", returns=[("named", "x", ("tuple", [U_NAME, U_POINTS]))])),
    (
        "err_in_scalar",
        QV,
        q_sel(USERS, alias="users", returns=[U_NAME], where=("bin", "in", U_NAME, ("param", "n", ("str",)))),
    ),
    (
        "err_in_len",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            where=("bin", "in", ("tuple", [U_NAME, U_POINTS]), ("tuple", [("str", "a"), ("i64", 1), ("str", "b")])),
        ),
    ),
    (
        "err_row_compare_len",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            where=("bin", "equals", ("tuple", [U_NAME, U_POINTS]), ("tuple", [("str", "a"), ("i64", 1), ("i64", 2)])),
        ),
    ),
    (
        "err_row_compare_type",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            where=("bin", "equals", ("tuple", [U_NAME, U_POINTS]), ("tuple", [("str", "a"), ("str", "b")])),
        ),
    ),
    (
        "err_is_json_type",
        QV,
        q_sel(USERS, alias="users", returns=[("named", "x", ("is_json", U_POINTS, False, None, None))]),
    ),
    (
        "err_like_type",
        QV,
        q_sel(USERS, alias="users", returns=[("named", "x", ("like", U_POINTS, ("str", "a"), None, False))]),
    ),
    (
        "err_array_mixed",
        QV,
        q_sel(USERS, alias="users", returns=[("named", "x", ("array", [("str", "a"), ("i32", 1)]))]),
    ),
    (
        "err_between_type",
        QV,
        q_sel(USERS, alias="users", returns=[("named", "x", ("between", U_NAME, False, ("i64", 1), ("i64", 2)))]),
    ),
    (
        "err_case_type",
        QV,
        q_sel(
            USERS, alias="users", returns=[("named", "x", ("case", None, [(("bool", True), ("str", "a"))], ("i32", 1)))]
        ),
    ),
    (
        "err_case_cond",
        QV,
        q_sel(USERS, alias="users", returns=[("named", "x", ("case", None, [(U_NAME, ("str", "a"))], None))]),
    ),
    (
        "err_cast_multi",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[
                ("named", "x", ("cast", ("subsel", sel(USERS, alias="users", returns=[U_NAME, U_POINTS])), ("str",)))
            ],
        ),
    ),
    ("err_sum_type", QV, q_sel(USERS, alias="users", returns=[("named", "x", ("fn", "abs", U_NAME))])),
    (
        "err_join_on_type",
        QV,
        q_sel(
            USERS,
            alias="u",
            returns=[("named", "n", ("fref", "u", "name"))],
            joins=[("inner", POSTS, "p", ("fref", "p", "title"))],
        ),
    ),
    (
        "err_junction_len",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            junctions=[("union", sel(USERS, alias="users", returns=[U_NAME, U_POINTS]))],
        ),
    ),
    (
        "err_junction_type",
        QV,
        q_sel(
            USERS, alias="users", returns=[U_NAME], junctions=[("union", sb(USERS, alias="users", returns=[U_POINTS]))]
        ),
    ),
    (
        "err_cte_len",
        QV,
        q_sel(
            ("table_id", "c"),
            returns=[("fref", "c", "a")],
            with_=(
                False,
                [("c", [("a", None), ("b", None)], sel(USERS, alias="users", returns=[("named", "a", U_NAME)]))],
            ),
        ),
    ),
    (
        "err_cte_type",
        QV,
        q_sel(
            ("table_id", "c"),
            returns=[("fref", "c", "a")],
            with_=(False, [("c", [("a", ("i64",))], sel(USERS, alias="users", returns=[("named", "a", U_NAME)]))]),
        ),
    ),
    (
        "err_sb_limit_type",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[U_NAME],
            junctions=[("union", sb(USERS, alias="users", returns=[U_NAME], limit=("str", "x")))],
        ),
    ),
    (
        "err_subsel_multi",
        QV,
        q_sel(
            USERS,
            alias="users",
            returns=[("named", "x", ("subsel", sel(USERS, alias="users", returns=[U_NAME, U_POINTS])))],
        ),
    ),
    ("err_update_unknown_field", QV, ("update", "users", [("points", ("fref", "users", "nope"))], {}, "none")),
    ("err_delete_where_type", QV, ("delete", "users", {"where": ("str", "x")}, "none")),
]

CV = [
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
T_S = ("field", "t", "s")
T_L = ("field", "t", "l")
T_N = ("field", "t", "n")
T_AT = ("field", "t", "at")
T_ATMS = ("field", "t", "atms")
T_ST = ("field", "t", "st")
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
                ("named", "b", ("cast", T_N, ("ct:level", "opt"))),
                ("named", "c", ("param", "pl", ("ct:level", "arr"))),
                ("named", "d", ("fn", "coalesce", [T_L, ("param", "dl", ("ct:level",))])),
            ],
            where=(
                "chain",
                "and",
                [("bin", "equals", T_S, ("param", "ps", ("ct:status",))), ("bin", "equals", T_L, ("anyint", 2))],
            ),
        ),
    ),
    ("err_custom_mismatch", CV, q_sel(TT, alias="t", returns=[T_N], where=("bin", "equals", T_S, T_L))),
    ("err_custom_assign", CV, ("update", "t", [("s", ("param", "x", ("ct:level",)))], {}, "none")),
    ("err_custom_array_mixed", CV, q_sel(TT, alias="t", returns=[("named", "x", ("array", [T_S, T_L]))])),
    (
        "time_types",
        CV,
        q_sel(
            TT,
            alias="t",
            returns=[
                T_AT,
                T_ATMS,
                ("named", "a", ("bin", "less_than", T_AT, ("utc", 1700000000000))),
                ("named", "b", ("bin", "greater_than", T_ATMS, ("param", "since", ("utctime_ms",)))),
                ("named", "c", ("fn", "max", T_AT)),
                ("named", "d", ("bin", "equals", T_ST, ("param", "st", ("ct:stamp",)))),
            ],
            where=("between", T_AT, False, ("utc", 0), ("param", "until", ("utctime_s",))),
        ),
    ),
    (
        "err_time_fixed_compare",
        CV,
        q_sel(TT, alias="t", returns=[T_N], where=("bin", "less_than", T_AT, ("fixed", 1700000000000, 60))),
    ),
    ("err_time_mismatch", CV, q_sel(TT, alias="t", returns=[T_N], where=("bin", "equals", T_AT, T_ATMS))),
    (
        "time_update_insert",
        CV,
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
            {"returns": [T_AT]},
            "one",
        ),
    ),
]
