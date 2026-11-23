"""The crate's `graphmigrate`: a schema version is a graph of nodes (tables, fields, indices, constraints, ...) keyed
by graph ids, each depending on others; migrating from the previous version to the next diffs the two graphs and
orders the creates, deletes and updates so every node exists while something depends on it. Emitted into each dialect
module (`migrate_graph`), like the crate's generic function is instantiated per dialect.

A version's graph is a list of `gentry` records `{key, deps, body}` in key order (the crate's `BTreeMap<GraphId,
Node>`): `key` the graph id's sortable text, `deps` the keys depended on, `body` the dialect's `node`. The dialect
supplies the node operations as functions of its set:
- `node_clone(node)`: a copy whose mutable parts are its own;
- `node_compare((new, old, created))` -> `cmp` (`created`: a `map(str, bool)` of the keys created so far);
- `node_create_coalesce((root, other))`, `node_delete_coalesce((root, other))` -> option(node): none when `root`
  absorbed `other`, else `other` back;
- `node_names((node, old))` -> list(str): the SQL names the node holds (old: in the previous version's naming);
- `node_renamed_from(node)` -> option(str): the key of the node this one was in the previous version;
- `node_apply((ctx, ops))`: emits the statements of a group of ops (several when they can't be ordered);
- `node_ordering((new, ops))` -> list(tup(int, int)): extra op ordering edges, when `ordering` is set.
"""

from ..eco_mb import entry
from .common import contains


def declare(L, ordering=False):
    """Records, unions and objects of the algorithm, then the `migrate_graph((ctx, prev, version))` function."""
    builder = L.builder
    L.record("gentry", [("key", "str"), ("deps", ("list", "str")), ("body", "node")])
    L.enum("cmp", ["do_nothing", "recreate", "update"])
    L.record("op_update", [("new", "node"), ("old", "node")])
    L.union("op", [("create", "node"), ("delete", "node"), ("update", "op_update")])
    L.record("diff_update", [("old", "node"), ("new", "node")])
    L.union("diff", [("create", "node"), ("update", "diff_update")])
    # an int stack: `items` holds `len` live elements
    L.obj("istack", [("items", ("list", "int")), ("len", "int")], getters=["len"])
    L.method(
        "istack",
        "push",
        "int",
        None,
        lambda: [
            L.ifel(
                L.lt(L.inner("len"), L.len_(L.inner("items"))),
                [L.lset(L.inner("items"), L.inner("len"), builder.use("arg"))],
                [L.push(L.inner("items"), builder.use("arg"))],
            ),
            builder.module_builder.set(L.inner("len"), L.add(L.inner("len"), L.int_(1))),
        ],
    )
    L.method(
        "istack",
        "pop",
        "()",
        "int",
        lambda: [
            builder.module_builder.set(L.inner("len"), L.sub(L.inner("len"), L.int_(1))),
            L.ret(L.get(L.inner("items"), L.inner("len"))),
        ],
    )
    L.method("istack", "top", "()", "int", lambda: [L.ret(L.get(L.inner("items"), L.sub(L.inner("len"), L.int_(1))))])
    L.func(
        "istack_new",
        "()",
        "istack",
        lambda: [L.ret(L.new("istack", entry("items", L.new_list("int")), entry("len", L.int_(0))))],
    )

    # The crate's TopoWalker: visits each node once every node pointing to it has been visited.
    L.obj("walker", [("dep_counts", ("list", "int")), ("stack", "istack")], getters=False)
    L.method(
        "walker",
        "has",
        "()",
        "bool",
        lambda: [L.ret(L.lt(L.int_(0), L.g(L.inner("stack"), "len")))],
    )
    L.method("walker", "get", "()", "int", lambda: [L.ret(L.m(L.inner("stack"), "top"))])
    L.method(
        "walker",
        "enter",
        ("list", ("list", "int")),
        None,
        lambda: [
            builder.let("source", L.m(L.inner("stack"), "pop")),
            L.each(
                L.get(builder.use("arg"), builder.use("source")),
                "dest",
                builder.let("c", L.sub(L.get(L.inner("dep_counts"), builder.use("dest")), L.int_(1))),
                L.lset(L.inner("dep_counts"), builder.use("dest"), builder.use("c")),
                L.if_(L.eq(builder.use("c"), L.int_(0)), L.m(L.inner("stack"), "push", builder.use("dest"))),
            ),
        ],
    )
    L.method(
        "walker",
        "skip",
        ("list", ("list", "int")),
        None,
        lambda: [
            builder.let("source", L.m(L.inner("stack"), "pop")),
            L.each(
                L.get(builder.use("arg"), builder.use("source")),
                "dest",
                L.lset(
                    L.inner("dep_counts"),
                    builder.use("dest"),
                    L.sub(L.get(L.inner("dep_counts"), builder.use("dest")), L.int_(1)),
                ),
            ),
        ],
    )

    def zeros(n_expr, name):
        return [
            builder.let(name, L.new_list("int")),
            L.range_(n_expr, name + "_i", L.push(builder.use(name), L.int_(0))),
        ]

    L.func(
        "walker_whole",
        ("list", ("list", "int")),
        "walker",
        lambda: [
            *zeros(L.len_(builder.use("arg")), "counts"),
            L.each(
                builder.use("arg"),
                "dests",
                L.each(
                    builder.use("dests"),
                    "dest",
                    L.lset(
                        builder.use("counts"),
                        builder.use("dest"),
                        L.add(L.get(builder.use("counts"), builder.use("dest")), L.int_(1)),
                    ),
                ),
            ),
            builder.let("stack", L.call("istack_new")),
            L.range_(
                L.len_(builder.use("arg")),
                "n",
                L.if_(
                    L.eq(L.get(builder.use("counts"), builder.use("n")), L.int_(0)),
                    L.m(builder.use("stack"), "push", builder.use("n")),
                ),
            ),
            L.ret(L.new("walker", entry("dep_counts", builder.use("counts")), entry("stack", builder.use("stack")))),
        ],
    )
    L.func(
        "walker_rooted",
        ("tup", ("list", ("list", "int")), "int"),
        "walker",
        lambda: [
            builder.let("edges", L.a(0)),
            *zeros(L.len_(builder.use("edges")), "counts"),
            *zeros(L.len_(builder.use("edges")), "seen"),
            builder.let("dfs", L.call("istack_new")),
            L.m(builder.use("dfs"), "push", L.a(1)),
            builder.module_builder.labeled(
                "dfsl",
                builder.module_builder.loop(
                    builder.sequence(
                        L.if_(
                            L.eq(L.g(builder.use("dfs"), "len"), L.int_(0)), builder.module_builder.return_label("dfsl")
                        ),
                        builder.let("source", L.m(builder.use("dfs"), "pop")),
                        L.if_(
                            L.eq(L.get(builder.use("seen"), builder.use("source")), L.int_(0)),
                            L.lset(builder.use("seen"), builder.use("source"), L.int_(1)),
                            L.each(
                                L.get(builder.use("edges"), builder.use("source")),
                                "dest",
                                L.m(builder.use("dfs"), "push", builder.use("dest")),
                                L.lset(
                                    builder.use("counts"),
                                    builder.use("dest"),
                                    L.add(L.get(builder.use("counts"), builder.use("dest")), L.int_(1)),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.let("stack", L.call("istack_new")),
            L.m(builder.use("stack"), "push", L.a(1)),
            L.ret(L.new("walker", entry("dep_counts", builder.use("counts")), entry("stack", builder.use("stack")))),
        ],
    )

    def walk(w, body_stmts):
        """`while let Some(k) = w.get()` with `k` bound to the walker's current node."""
        return _walk_named(L, w, "k", body_stmts)

    def opt_node():
        return ("opt", "node")

    def opt_diff():
        return ("opt", "diff")

    def lookup(map_, key):
        return builder.call_method(map_, "get", key)

    def ilookup(map_, key):
        return builder.module_builder.as_(builder.call_method(map_, "get", key), builder.module_builder.types_int())

    def body():
        prev = L.a(1)
        version = L.a(2)
        out = []
        # delete graph from the previous version
        out += [
            builder.let("dg_data", L.new_list(opt_node())),
            builder.let("dg_edges", L.new_list(("list", "int"))),
            builder.let("dg_lookup", L.new_map("str", "int_box")),
            builder.let("prev_nodes", L.new_list("gentry")),
            builder.match_of(
                prev,
                "pv",
                None,
                (
                    "some",
                    builder.sequence(
                        L.each(
                            builder.use("pv"),
                            "ent",
                            L.push(builder.use("prev_nodes"), builder.use("ent")),
                            builder.call_method(
                                builder.use("dg_lookup"),
                                "put",
                                builder.tuple(
                                    builder.field(builder.use("ent"), "key"),
                                    builder.module_builder.as_(L.len_(builder.use("dg_data")), L.TL("int_box")),
                                ),
                            ),
                            L.push(
                                builder.use("dg_data"),
                                L.some("node", L.call("node_clone", builder.field(builder.use("ent"), "body"))),
                            ),
                            L.push(builder.use("dg_edges"), L.new_list("int")),
                        ),
                    ),
                ),
                ("none", builder.sequence()),
            ),
            L.each(
                builder.use("prev_nodes"),
                "ent",
                builder.let("gk", ilookup(builder.use("dg_lookup"), builder.field(builder.use("ent"), "key"))),
                L.each(
                    builder.field(builder.use("ent"), "deps"),
                    "dep",
                    L.push(
                        L.get(builder.use("dg_edges"), ilookup(builder.use("dg_lookup"), builder.use("dep"))),
                        builder.use("gk"),
                    ),
                ),
            ),
            builder.let("has_prev", L.lt(L.int_(0), L.len_(builder.use("prev_nodes")))),
        ]
        # create/update graph of the new version
        out += [
            builder.let("cg_keys", L.new_list("str")),
            builder.let("cg_data", L.new_list(opt_diff())),
            builder.let("cg_edges", L.new_list(("list", "int"))),
            builder.let("cg_lookup", L.new_map("str", "int_box")),
            L.each(
                version,
                "ent",
                builder.call_method(
                    builder.use("cg_lookup"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("ent"), "key"),
                        builder.module_builder.as_(L.len_(builder.use("cg_keys")), L.TL("int_box")),
                    ),
                ),
                L.push(builder.use("cg_keys"), builder.field(builder.use("ent"), "key")),
                L.push(builder.use("cg_data"), L.none("diff")),
                L.push(builder.use("cg_edges"), L.new_list("int")),
            ),
            L.each(
                version,
                "ent",
                builder.let("gk", ilookup(builder.use("cg_lookup"), builder.field(builder.use("ent"), "key"))),
                L.each(
                    builder.field(builder.use("ent"), "deps"),
                    "dep",
                    L.push(
                        L.get(builder.use("cg_edges"), ilookup(builder.use("cg_lookup"), builder.use("dep"))),
                        builder.use("gk"),
                    ),
                ),
            ),
            builder.let("version_by_key", L.new_map("str", "gentry")),
            L.each(
                version,
                "ent",
                builder.call_method(
                    builder.use("version_by_key"),
                    "put",
                    builder.tuple(builder.field(builder.use("ent"), "key"), builder.use("ent")),
                ),
            ),
            builder.let("prev_by_key", L.new_map("str", "gentry")),
            L.each(
                builder.use("prev_nodes"),
                "ent",
                builder.call_method(
                    builder.use("prev_by_key"),
                    "put",
                    builder.tuple(builder.field(builder.use("ent"), "key"), builder.use("ent")),
                ),
            ),
        ]
        # compare: what each new node is
        out += [
            builder.let("recreated_old", L.new_list("int")),
            builder.let("recreated_new", L.new_list("int")),
            *zeros(L.len_(builder.use("cg_keys")), "updated_old"),
            L.range_(
                L.len_(builder.use("cg_keys")), "uo", L.lset(builder.use("updated_old"), builder.use("uo"), L.int_(-1))
            ),
            builder.let("created", L.new_map("str", "int_box")),
            builder.let("w", L.call("walker_whole", builder.use("cg_edges"))),
            walk(
                builder.use("w"),
                [
                    L.m(builder.use("w"), "enter", builder.use("cg_edges")),
                    builder.let("key", L.get(builder.use("cg_keys"), builder.use("k"))),
                    builder.let(
                        "node", builder.field(lookup(builder.use("version_by_key"), builder.use("key")), "body")
                    ),
                    builder.let(
                        "old_k",
                        builder.match_of(
                            L.call("node_renamed_from", builder.use("node")),
                            "rf",
                            None,
                            ("some", builder.use("rf")),
                            ("none", builder.use("key")),
                        ),
                    ),
                    L.cell("create_it", L.false()),
                    L.ifel(
                        builder.call_method(builder.use("prev_by_key"), "has", builder.use("old_k")),
                        [
                            builder.let(
                                "old_node",
                                builder.field(lookup(builder.use("prev_by_key"), builder.use("old_k")), "body"),
                            ),
                            builder.let("dk", ilookup(builder.use("dg_lookup"), builder.use("old_k"))),
                            builder.match_of(
                                L.call(
                                    "node_compare",
                                    builder.tuple(builder.use("node"), builder.use("old_node"), builder.use("created")),
                                ),
                                "_",
                                None,
                                ("do_nothing", L.lset(builder.use("dg_data"), builder.use("dk"), L.none("node"))),
                                (
                                    "update",
                                    builder.sequence(
                                        builder.let(
                                            "old_data",
                                            L.unwrap(
                                                L.get(builder.use("dg_data"), builder.use("dk")),
                                                "update of a consumed node",
                                            ),
                                        ),
                                        L.lset(builder.use("dg_data"), builder.use("dk"), L.none("node")),
                                        L.lset(
                                            builder.use("cg_data"),
                                            builder.use("k"),
                                            L.some(
                                                "diff",
                                                L.var(
                                                    "diff",
                                                    "update",
                                                    L.mk(
                                                        "diff_update",
                                                        entry("old", builder.use("old_data")),
                                                        entry("new", L.call("node_clone", builder.use("node"))),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        L.lset(builder.use("updated_old"), builder.use("k"), builder.use("dk")),
                                    ),
                                ),
                                (
                                    "recreate",
                                    builder.sequence(
                                        builder.module_builder.set(
                                            builder.field(builder.use("create_it"), "v"), L.true()
                                        ),
                                        L.push(builder.use("recreated_old"), builder.use("dk")),
                                        L.push(builder.use("recreated_new"), builder.use("k")),
                                    ),
                                ),
                            ),
                        ],
                        [builder.module_builder.set(builder.field(builder.use("create_it"), "v"), L.true())],
                    ),
                    L.if_(
                        builder.field(builder.use("create_it"), "v"),
                        builder.call_method(
                            builder.use("created"),
                            "put",
                            builder.tuple(builder.use("key"), builder.module_builder.as_(L.int_(1), L.TL("int_box"))),
                        ),
                        L.lset(
                            builder.use("cg_data"),
                            builder.use("k"),
                            L.some("diff", L.var("diff", "create", L.call("node_clone", builder.use("node")))),
                        ),
                    ),
                ],
            ),
        ]
        # coalesce deletes
        out += [
            *zeros(L.len_(builder.use("dg_data")), "delete_coalesced"),
            L.range_(
                L.len_(builder.use("dg_data")),
                "dc",
                L.lset(builder.use("delete_coalesced"), builder.use("dc"), L.int_(-1)),
            ),
            builder.let("w2", L.call("walker_whole", builder.use("dg_edges"))),
            walk(
                builder.use("w2"),
                [
                    L.m(builder.use("w2"), "enter", builder.use("dg_edges")),
                    builder.let("gk", builder.use("k")),
                    builder.match_of(
                        L.get(builder.use("dg_data"), builder.use("gk")),
                        "root0",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                L.lset(builder.use("dg_data"), builder.use("gk"), L.none("node")),
                                builder.let("root", builder.use("root0")),
                                builder.let(
                                    "ci",
                                    L.call("walker_rooted", builder.tuple(builder.use("dg_edges"), builder.use("gk"))),
                                ),
                                L.m(builder.use("ci"), "enter", builder.use("dg_edges")),
                                _walk_named(
                                    L,
                                    builder.use("ci"),
                                    "ok",
                                    [
                                        builder.match_of(
                                            L.get(builder.use("dg_data"), builder.use("ok")),
                                            "other",
                                            None,
                                            ("none", L.m(builder.use("ci"), "enter", builder.use("dg_edges"))),
                                            (
                                                "some",
                                                builder.sequence(
                                                    L.lset(builder.use("dg_data"), builder.use("ok"), L.none("node")),
                                                    builder.match_of(
                                                        L.call(
                                                            "node_delete_coalesce",
                                                            builder.tuple(builder.use("root"), builder.use("other")),
                                                        ),
                                                        "back",
                                                        None,
                                                        (
                                                            "some",
                                                            builder.sequence(
                                                                L.lset(
                                                                    builder.use("dg_data"),
                                                                    builder.use("ok"),
                                                                    L.some("node", builder.use("back")),
                                                                ),
                                                                L.m(builder.use("ci"), "skip", builder.use("dg_edges")),
                                                            ),
                                                        ),
                                                        (
                                                            "none",
                                                            builder.sequence(
                                                                L.lset(
                                                                    builder.use("delete_coalesced"),
                                                                    builder.use("ok"),
                                                                    builder.use("gk"),
                                                                ),
                                                                L.m(
                                                                    builder.use("ci"), "enter", builder.use("dg_edges")
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        )
                                    ],
                                ),
                                L.lset(builder.use("dg_data"), builder.use("gk"), L.some("node", builder.use("root"))),
                            ),
                        ),
                    ),
                ],
            ),
        ]
        # coalesce creates
        out += [
            *zeros(L.len_(builder.use("cg_keys")), "create_coalesced"),
            L.range_(
                L.len_(builder.use("cg_keys")),
                "cc",
                L.lset(builder.use("create_coalesced"), builder.use("cc"), L.int_(-1)),
            ),
            builder.let("w3", L.call("walker_whole", builder.use("cg_edges"))),
            walk(
                builder.use("w3"),
                [
                    L.m(builder.use("w3"), "enter", builder.use("cg_edges")),
                    builder.let("gk", builder.use("k")),
                    builder.match_of(
                        L.get(builder.use("cg_data"), builder.use("gk")),
                        "d0",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.match_of(
                                builder.use("d0"),
                                "root",
                                None,
                                ("update", builder.sequence()),
                                (
                                    "create",
                                    builder.sequence(
                                        builder.let(
                                            "ci",
                                            L.call(
                                                "walker_rooted",
                                                builder.tuple(builder.use("cg_edges"), builder.use("gk")),
                                            ),
                                        ),
                                        L.m(builder.use("ci"), "enter", builder.use("cg_edges")),
                                        _walk_named(
                                            L,
                                            builder.use("ci"),
                                            "ok",
                                            [
                                                builder.match_of(
                                                    L.get(builder.use("cg_data"), builder.use("ok")),
                                                    "od",
                                                    None,
                                                    ("none", L.m(builder.use("ci"), "enter", builder.use("cg_edges"))),
                                                    (
                                                        "some",
                                                        builder.match_of(
                                                            builder.use("od"),
                                                            "other",
                                                            None,
                                                            (
                                                                "update",
                                                                L.m(builder.use("ci"), "skip", builder.use("cg_edges")),
                                                            ),
                                                            (
                                                                "create",
                                                                builder.match_of(
                                                                    L.call(
                                                                        "node_create_coalesce",
                                                                        builder.tuple(
                                                                            builder.use("root"), builder.use("other")
                                                                        ),
                                                                    ),
                                                                    "back",
                                                                    None,
                                                                    (
                                                                        "some",
                                                                        builder.sequence(
                                                                            L.lset(
                                                                                builder.use("cg_data"),
                                                                                builder.use("ok"),
                                                                                L.some(
                                                                                    "diff",
                                                                                    L.var(
                                                                                        "diff",
                                                                                        "create",
                                                                                        builder.use("back"),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                            L.m(
                                                                                builder.use("ci"),
                                                                                "skip",
                                                                                builder.use("cg_edges"),
                                                                            ),
                                                                        ),
                                                                    ),
                                                                    (
                                                                        "none",
                                                                        builder.sequence(
                                                                            L.lset(
                                                                                builder.use("cg_data"),
                                                                                builder.use("ok"),
                                                                                L.none("diff"),
                                                                            ),
                                                                            L.lset(
                                                                                builder.use("create_coalesced"),
                                                                                builder.use("ok"),
                                                                                builder.use("gk"),
                                                                            ),
                                                                            L.m(
                                                                                builder.use("ci"),
                                                                                "enter",
                                                                                builder.use("cg_edges"),
                                                                            ),
                                                                        ),
                                                                    ),
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                )
                                            ],
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ],
            ),
        ]
        # the ops: deletes in reverse dependency order, then creates and updates in dependency order
        out += [
            builder.let("op_old", L.new_list("int")),
            builder.let("op_new", L.new_list("int")),
            *zeros(L.len_(builder.use("dg_data")), "old_op"),
            L.range_(
                L.len_(builder.use("dg_data")), "oo", L.lset(builder.use("old_op"), builder.use("oo"), L.int_(-1))
            ),
            *zeros(L.len_(builder.use("cg_keys")), "new_op"),
            L.range_(
                L.len_(builder.use("cg_keys")), "no", L.lset(builder.use("new_op"), builder.use("no"), L.int_(-1))
            ),
            builder.let("dw_edges", L.new_list(("list", "int"))),
            L.range_(L.len_(builder.use("dg_data")), "dwi", L.push(builder.use("dw_edges"), L.new_list("int"))),
            L.each(
                builder.use("prev_nodes"),
                "ent",
                builder.let("gk", ilookup(builder.use("dg_lookup"), builder.field(builder.use("ent"), "key"))),
                L.each(
                    builder.field(builder.use("ent"), "deps"),
                    "dep",
                    L.push(
                        L.get(builder.use("dw_edges"), builder.use("gk")),
                        ilookup(builder.use("dg_lookup"), builder.use("dep")),
                    ),
                ),
            ),
            builder.let("w4", L.call("walker_whole", builder.use("dw_edges"))),
            walk(
                builder.use("w4"),
                [
                    L.m(builder.use("w4"), "enter", builder.use("dw_edges")),
                    L.if_(
                        L.is_some(L.get(builder.use("dg_data"), builder.use("k"))),
                        L.lset(builder.use("old_op"), builder.use("k"), L.len_(builder.use("op_old"))),
                        L.push(builder.use("op_old"), builder.use("k")),
                        L.push(builder.use("op_new"), L.int_(-1)),
                    ),
                ],
            ),
            builder.let("w5", L.call("walker_whole", builder.use("cg_edges"))),
            walk(
                builder.use("w5"),
                [
                    L.m(builder.use("w5"), "enter", builder.use("cg_edges")),
                    builder.match_of(
                        L.get(builder.use("cg_data"), builder.use("k")),
                        "dd",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.match_of(
                                builder.use("dd"),
                                "_",
                                None,
                                (
                                    "create",
                                    builder.sequence(
                                        L.lset(builder.use("new_op"), builder.use("k"), L.len_(builder.use("op_old"))),
                                        L.push(builder.use("op_old"), L.int_(-1)),
                                        L.push(builder.use("op_new"), builder.use("k")),
                                    ),
                                ),
                                (
                                    "update",
                                    builder.sequence(
                                        builder.let("ogk", L.get(builder.use("updated_old"), builder.use("k"))),
                                        L.lset(
                                            builder.use("old_op"), builder.use("ogk"), L.len_(builder.use("op_old"))
                                        ),
                                        L.lset(builder.use("new_op"), builder.use("k"), L.len_(builder.use("op_old"))),
                                        L.push(builder.use("op_old"), builder.use("ogk")),
                                        L.push(builder.use("op_new"), builder.use("k")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ],
            ),
            # absorbed nodes act through their roots' ops (BTreeMap order of the absorbed key)
            L.range_(
                L.len_(builder.use("dg_data")),
                "ab",
                L.if_(
                    L.not_(L.eq(L.get(builder.use("delete_coalesced"), builder.use("ab")), L.int_(-1))),
                    L.lset(
                        builder.use("old_op"),
                        builder.use("ab"),
                        L.get(builder.use("old_op"), L.get(builder.use("delete_coalesced"), builder.use("ab"))),
                    ),
                ),
            ),
            L.range_(
                L.len_(builder.use("cg_keys")),
                "ab2",
                L.if_(
                    L.not_(L.eq(L.get(builder.use("create_coalesced"), builder.use("ab2")), L.int_(-1))),
                    L.lset(
                        builder.use("new_op"),
                        builder.use("ab2"),
                        L.get(builder.use("new_op"), L.get(builder.use("create_coalesced"), builder.use("ab2"))),
                    ),
                ),
            ),
            builder.let("ops", L.new_list("op")),
            L.range_(
                L.len_(builder.use("op_old")),
                "oi",
                builder.let("o_old", L.get(builder.use("op_old"), builder.use("oi"))),
                builder.let("o_new", L.get(builder.use("op_new"), builder.use("oi"))),
                L.ifel(
                    L.eq(builder.use("o_new"), L.int_(-1)),
                    [
                        L.push(
                            builder.use("ops"),
                            L.var(
                                "op",
                                "delete",
                                L.unwrap(L.get(builder.use("dg_data"), builder.use("o_old")), "deleted node consumed"),
                            ),
                        )
                    ],
                    [
                        builder.match_of(
                            L.unwrap(L.get(builder.use("cg_data"), builder.use("o_new")), "op node consumed"),
                            "dv",
                            None,
                            ("create", L.push(builder.use("ops"), L.var("op", "create", builder.use("dv")))),
                            (
                                "update",
                                L.push(
                                    builder.use("ops"),
                                    L.var(
                                        "op",
                                        "update",
                                        L.mk(
                                            "op_update",
                                            entry("new", builder.field(builder.use("dv"), "new")),
                                            entry("old", builder.field(builder.use("dv"), "old")),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ],
                ),
            ),
            builder.let("nops", L.len_(builder.use("ops"))),
        ]
        # ordering edges between ops
        out += [
            builder.let("ea", L.new_list("int")),
            builder.let("eb", L.new_list("int")),
            L.range_(
                L.len_(builder.use("prev_nodes")),
                "gk2",
                builder.let("op2", L.get(builder.use("old_op"), builder.use("gk2"))),
                L.if_(
                    L.and_(
                        L.not_(L.eq(builder.use("op2"), L.int_(-1))),
                        L.eq(
                            L.get(
                                builder.use("op_new"),
                                L.cond(L.eq(builder.use("op2"), L.int_(-1)), L.int_(0), builder.use("op2")),
                            ),
                            L.int_(-1),
                        ),
                    ),
                    L.each(
                        builder.field(L.get(builder.use("prev_nodes"), builder.use("gk2")), "deps"),
                        "dep",
                        builder.let(
                            "dep_op",
                            L.get(builder.use("old_op"), ilookup(builder.use("dg_lookup"), builder.use("dep"))),
                        ),
                        L.if_(
                            L.not_(L.eq(builder.use("dep_op"), L.int_(-1))),
                            L.push(builder.use("ea"), builder.use("op2")),
                            L.push(builder.use("eb"), builder.use("dep_op")),
                        ),
                    ),
                ),
            ),
            L.each(
                version,
                "ent",
                builder.let("gk3", ilookup(builder.use("cg_lookup"), builder.field(builder.use("ent"), "key"))),
                builder.let("op3", L.get(builder.use("new_op"), builder.use("gk3"))),
                L.if_(
                    L.not_(L.eq(builder.use("op3"), L.int_(-1))),
                    L.each(
                        builder.field(builder.use("ent"), "deps"),
                        "dep",
                        builder.let(
                            "dep_op",
                            L.get(builder.use("new_op"), ilookup(builder.use("cg_lookup"), builder.use("dep"))),
                        ),
                        L.if_(
                            L.not_(L.eq(builder.use("dep_op"), L.int_(-1))),
                            L.push(builder.use("ea"), builder.use("dep_op")),
                            L.push(builder.use("eb"), builder.use("op3")),
                        ),
                    ),
                ),
            ),
            L.range_(
                L.len_(builder.use("recreated_old")),
                "ri",
                L.push(
                    builder.use("ea"),
                    L.get(builder.use("old_op"), L.get(builder.use("recreated_old"), builder.use("ri"))),
                ),
                L.push(
                    builder.use("eb"),
                    L.get(builder.use("new_op"), L.get(builder.use("recreated_new"), builder.use("ri"))),
                ),
            ),
        ]
        # names released by one op and acquired by another: release first
        out += [
            builder.let("rel_names", L.new_list("str")),
            builder.let("released", L.new_map("str", ("list", "int"))),
            builder.let("acquired", L.new_map("str", ("list", "int"))),
        ]

        def note(map_, name_list, name, op):
            return builder.sequence(
                L.if_(
                    L.not_(builder.call_method(map_, "has", name)),
                    builder.call_method(map_, "put", builder.tuple(name, L.new_list("int"))),
                    *([L.push(name_list, name)] if name_list is not None else []),
                ),
                L.push(lookup(map_, name), op),
            )

        def names_of(list_, idx, old):
            return builder.match_of(
                L.cond(
                    L.eq(idx, L.int_(-1)),
                    L.none("gentry"),
                    L.some("gentry", L.get(list_, L.cond(L.eq(idx, L.int_(-1)), L.int_(0), idx))),
                ),
                "nn",
                None,
                (
                    "some",
                    L.call(
                        "node_names",
                        builder.tuple(builder.field(builder.use("nn"), "body"), L.true() if old else L.false()),
                    ),
                ),
                ("none", L.new_list("str")),
            )

        def has_name(list_, name):
            return _contains_str(L, list_, name)

        out += [
            L.range_(
                L.len_(builder.use("op_old")),
                "on",
                builder.let(
                    "old_names",
                    names_of(builder.use("prev_nodes"), L.get(builder.use("op_old"), builder.use("on")), True),
                ),
                builder.let("new_names", names_of(version, L.get(builder.use("op_new"), builder.use("on")), False)),
                L.each(
                    builder.use("old_names"),
                    "nm",
                    L.if_(
                        L.not_(has_name(builder.use("new_names"), builder.use("nm"))),
                        note(builder.use("released"), builder.use("rel_names"), builder.use("nm"), builder.use("on")),
                    ),
                ),
                L.each(
                    builder.use("new_names"),
                    "nm",
                    L.if_(
                        L.not_(has_name(builder.use("old_names"), builder.use("nm"))),
                        note(builder.use("acquired"), None, builder.use("nm"), builder.use("on")),
                    ),
                ),
            ),
            L.range_(
                L.len_(builder.use("dg_data")),
                "dci",
                builder.let("root", L.get(builder.use("delete_coalesced"), builder.use("dci"))),
                L.if_(
                    L.not_(L.eq(builder.use("root"), L.int_(-1))),
                    builder.let("rop", L.get(builder.use("old_op"), builder.use("root"))),
                    L.each(
                        L.call(
                            "node_names",
                            builder.tuple(
                                builder.field(L.get(builder.use("prev_nodes"), builder.use("dci")), "body"), L.true()
                            ),
                        ),
                        "nm",
                        note(builder.use("released"), builder.use("rel_names"), builder.use("nm"), builder.use("rop")),
                    ),
                ),
            ),
            L.range_(
                L.len_(builder.use("cg_keys")),
                "cci",
                builder.let("root", L.get(builder.use("create_coalesced"), builder.use("cci"))),
                L.if_(
                    L.not_(L.eq(builder.use("root"), L.int_(-1))),
                    builder.let("rop", L.get(builder.use("new_op"), builder.use("root"))),
                    L.each(
                        L.call(
                            "node_names",
                            builder.tuple(builder.field(L.get(version, builder.use("cci")), "body"), L.false()),
                        ),
                        "nm",
                        note(builder.use("acquired"), None, builder.use("nm"), builder.use("rop")),
                    ),
                ),
            ),
            L.each(
                builder.use("rel_names"),
                "nm",
                L.if_(
                    builder.call_method(builder.use("acquired"), "has", builder.use("nm")),
                    L.each(
                        lookup(builder.use("acquired"), builder.use("nm")),
                        "aop",
                        L.each(
                            lookup(builder.use("released"), builder.use("nm")),
                            "rop",
                            L.push(builder.use("ea"), builder.use("rop")),
                            L.push(builder.use("eb"), builder.use("aop")),
                        ),
                    ),
                ),
            ),
        ]
        if ordering:
            out += [
                builder.let("new_for_ordering", L.new_list(("tup", "node", "int"))),
                L.each(
                    version,
                    "ent",
                    builder.let("gk4", ilookup(builder.use("cg_lookup"), builder.field(builder.use("ent"), "key"))),
                    L.push(
                        builder.use("new_for_ordering"),
                        builder.tuple(
                            builder.field(builder.use("ent"), "body"), L.get(builder.use("new_op"), builder.use("gk4"))
                        ),
                    ),
                ),
                L.each(
                    L.call("node_ordering", builder.tuple(builder.use("new_for_ordering"), builder.use("ops"))),
                    "oe",
                    L.push(builder.use("ea"), L.at(builder.use("oe"), 0)),
                    L.push(builder.use("eb"), L.at(builder.use("oe"), 1)),
                ),
            ]
        # strongly connected groups of ops, applied in dependency order (lowest first op first)
        out += [
            builder.let("adj", L.new_list(("list", "int"))),
            L.range_(builder.use("nops"), "ai", L.push(builder.use("adj"), L.new_list("int"))),
            L.range_(
                L.len_(builder.use("ea")),
                "ei",
                L.if_(
                    L.not_(
                        L.eq(L.get(builder.use("ea"), builder.use("ei")), L.get(builder.use("eb"), builder.use("ei")))
                    ),
                    L.push(
                        L.get(builder.use("adj"), L.get(builder.use("ea"), builder.use("ei"))),
                        L.get(builder.use("eb"), builder.use("ei")),
                    ),
                ),
            ),
            builder.let("reach", L.new_list(("list", "bool"))),
            L.range_(
                builder.use("nops"),
                "start",
                builder.let("seen", L.new_list("bool")),
                L.range_(builder.use("nops"), "si", L.push(builder.use("seen"), L.false())),
                builder.let("st", L.call("istack_new")),
                L.m(builder.use("st"), "push", builder.use("start")),
                builder.module_builder.labeled(
                    "rl",
                    builder.module_builder.loop(
                        builder.sequence(
                            L.if_(
                                L.eq(L.g(builder.use("st"), "len"), L.int_(0)),
                                builder.module_builder.return_label("rl"),
                            ),
                            builder.let("op4", L.m(builder.use("st"), "pop")),
                            L.each(
                                L.get(builder.use("adj"), builder.use("op4")),
                                "nx",
                                L.if_(
                                    L.not_(L.get(builder.use("seen"), builder.use("nx"))),
                                    L.lset(builder.use("seen"), builder.use("nx"), L.true()),
                                    L.m(builder.use("st"), "push", builder.use("nx")),
                                ),
                            ),
                        )
                    ),
                ),
                L.push(builder.use("reach"), builder.use("seen")),
            ),
            *zeros(builder.use("nops"), "group_of"),
            L.range_(builder.use("nops"), "gi", L.lset(builder.use("group_of"), builder.use("gi"), L.int_(-1))),
            builder.let("groups", L.new_list(("list", "int"))),
            L.range_(
                builder.use("nops"),
                "op5",
                L.if_(
                    L.eq(L.get(builder.use("group_of"), builder.use("op5")), L.int_(-1)),
                    builder.let("members", L.new_list("int")),
                    L.range_(
                        builder.use("nops"),
                        "other",
                        L.if_(
                            L.and_(
                                L.not_(L.lt(builder.use("other"), builder.use("op5"))),
                                L.or_(
                                    L.eq(builder.use("other"), builder.use("op5")),
                                    L.and_(
                                        L.get(L.get(builder.use("reach"), builder.use("op5")), builder.use("other")),
                                        L.get(L.get(builder.use("reach"), builder.use("other")), builder.use("op5")),
                                    ),
                                ),
                            ),
                            L.push(builder.use("members"), builder.use("other")),
                        ),
                    ),
                    L.each(
                        builder.use("members"),
                        "mem",
                        L.lset(builder.use("group_of"), builder.use("mem"), L.len_(builder.use("groups"))),
                    ),
                    L.push(builder.use("groups"), builder.use("members")),
                ),
            ),
            builder.let("ngroups", L.len_(builder.use("groups"))),
            builder.let("group_edges", L.new_list(("list", "int"))),
            L.range_(builder.use("ngroups"), "ge", L.push(builder.use("group_edges"), L.new_list("int"))),
            *zeros(builder.use("ngroups"), "group_deps"),
            L.range_(
                L.len_(builder.use("ea")),
                "ei2",
                builder.let("ga", L.get(builder.use("group_of"), L.get(builder.use("ea"), builder.use("ei2")))),
                builder.let("gb", L.get(builder.use("group_of"), L.get(builder.use("eb"), builder.use("ei2")))),
                L.if_(
                    L.and_(
                        L.not_(
                            L.eq(
                                L.get(builder.use("ea"), builder.use("ei2")),
                                L.get(builder.use("eb"), builder.use("ei2")),
                            )
                        ),
                        L.not_(L.eq(builder.use("ga"), builder.use("gb"))),
                        L.not_(
                            _contains_str(L, L.get(builder.use("group_edges"), builder.use("ga")), builder.use("gb"))
                        ),
                    ),
                    L.push(L.get(builder.use("group_edges"), builder.use("ga")), builder.use("gb")),
                    L.lset(
                        builder.use("group_deps"),
                        builder.use("gb"),
                        L.add(L.get(builder.use("group_deps"), builder.use("gb")), L.int_(1)),
                    ),
                ),
            ),
            builder.let("ready", L.new_list("bool")),
            L.range_(
                builder.use("ngroups"),
                "rg",
                L.push(builder.use("ready"), L.eq(L.get(builder.use("group_deps"), builder.use("rg")), L.int_(0))),
            ),
            builder.module_builder.labeled(
                "apply",
                builder.module_builder.loop(
                    builder.sequence(
                        L.cell("best", L.int_(-1)),
                        L.range_(
                            builder.use("ngroups"),
                            "cand",
                            L.if_(
                                L.and_(
                                    L.get(builder.use("ready"), builder.use("cand")),
                                    L.or_(
                                        L.eq(L.cv("best"), L.int_(-1)),
                                        L.lt(
                                            L.get(L.get(builder.use("groups"), builder.use("cand")), L.int_(0)),
                                            L.get(
                                                L.get(
                                                    builder.use("groups"),
                                                    L.cond(L.eq(L.cv("best"), L.int_(-1)), L.int_(0), L.cv("best")),
                                                ),
                                                L.int_(0),
                                            ),
                                        ),
                                    ),
                                ),
                                L.cset("best", builder.use("cand")),
                            ),
                        ),
                        L.if_(L.eq(L.cv("best"), L.int_(-1)), builder.module_builder.return_label("apply")),
                        builder.let("grp", L.cv("best")),
                        L.lset(builder.use("ready"), builder.use("grp"), L.false()),
                        builder.let("group_ops", L.new_list("op")),
                        L.each(
                            L.get(builder.use("groups"), builder.use("grp")),
                            "gop",
                            L.push(builder.use("group_ops"), L.get(builder.use("ops"), builder.use("gop"))),
                        ),
                        L.call("node_apply", builder.tuple(L.a(0), builder.use("group_ops"))),
                        L.each(
                            L.get(builder.use("group_edges"), builder.use("grp")),
                            "nxg",
                            builder.let("cnt", L.sub(L.get(builder.use("group_deps"), builder.use("nxg")), L.int_(1))),
                            L.lset(builder.use("group_deps"), builder.use("nxg"), builder.use("cnt")),
                            L.if_(
                                L.eq(builder.use("cnt"), L.int_(0)),
                                L.lset(builder.use("ready"), builder.use("nxg"), L.true()),
                            ),
                        ),
                    )
                ),
            ),
        ]
        return out

    L.func("migrate_graph", ("tup", "migrate_ctx", ("opt", ("list", "gentry")), ("list", "gentry")), None, body)


def _walk_named(L, w, name, body_stmts):
    builder = L.builder
    lbl = L.label("walk")
    return builder.module_builder.labeled(
        lbl,
        builder.module_builder.loop(
            builder.sequence(
                L.if_(L.not_(L.m(w, "has")), builder.module_builder.return_label(lbl)),
                builder.let(name, L.m(w, "get")),
                *body_stmts,
            )
        ),
    )


def _contains_str(L, list_, value):
    return contains(L, list_, lambda x: x, value)
