"""The crate's `graphmigrate`: a schema version is a graph of nodes (tables, fields, indices, constraints, ...) keyed
by graph ids, each depending on others; migrating from the previous version to the next diffs the two graphs and
orders the creates, deletes and updates so every node exists while something depends on it. Emitted into each dialect
module (`migrate_graph`), like the crate's generic function is instantiated per dialect.

A version's graph is a list of `graph_entry` records `{key, deps, body}` in key order (the crate's `BTreeMap<GraphId,
Node>`): `key` the graph id's sortable text, `deps` the keys depended on, `body` the dialect's `node`. The dialect
supplies the node operations as functions of its set:
- `node_clone(node)`: a copy whose mutable parts are its own;
- `node_compare((new, old, created))` -> `comparison` (`created`: a `map(str, bool)` of the keys created so far);
- `node_create_coalesce((root, other))`, `node_delete_coalesce((root, other))` -> option(node): none when `root`
  absorbed `other`, else `other` back;
- `node_names((node, old))` -> list(str): the SQL names the node holds (old: in the previous version's naming);
- `node_renamed_from(node)` -> option(str): the key of the node this one was in the previous version;
- `node_apply((ctx, ops))`: emits the statements of a group of ops (several when they can't be ordered);
- `node_ordering((new, ops))` -> list(tup(int, int)): extra op ordering edges, when `ordering` is set.
"""

from ..eco_mb import entry
from .common import contains


def declare(library, ordering=False):
    """Records, unions and objects of the algorithm, then the `migrate_graph((ctx, prev, version))` function."""
    builder = library.builder
    library.record("graph_entry", [("key", "str"), ("deps", ("list", "str")), ("body", "node")])
    library.enum("comparison", ["do_nothing", "recreate", "update"])
    library.record("op_update", [("new", "node"), ("old", "node")])
    library.union("op", [("create", "node"), ("delete", "node"), ("update", "op_update")])
    library.record("diff_update", [("old", "node"), ("new", "node")])
    library.union("diff", [("create", "node"), ("update", "diff_update")])
    # an int stack: `items` holds `len` live elements
    library.obj("int_stack", [("items", ("list", "int")), ("len", "int")], getters=["len"])
    library.method(
        "int_stack",
        "push",
        "int",
        None,
        lambda: [
            library.ifel(
                library.lt(library.inner("len"), library.len_(library.inner("items"))),
                [library.list_set(library.inner("items"), library.inner("len"), builder.use("arg"))],
                [library.push(library.inner("items"), builder.use("arg"))],
            ),
            builder.module_builder.set(library.inner("len"), library.add(library.inner("len"), library.int_(1))),
        ],
    )
    library.method(
        "int_stack",
        "pop",
        "()",
        "int",
        lambda: [
            builder.module_builder.set(library.inner("len"), library.sub(library.inner("len"), library.int_(1))),
            library.ret(library.get(library.inner("items"), library.inner("len"))),
        ],
    )
    library.method(
        "int_stack",
        "top",
        "()",
        "int",
        lambda: [library.ret(library.get(library.inner("items"), library.sub(library.inner("len"), library.int_(1))))],
    )
    library.func(
        "int_stack_new",
        "()",
        "int_stack",
        lambda: [
            library.ret(
                library.new("int_stack", entry("items", library.new_list("int")), entry("len", library.int_(0)))
            )
        ],
    )

    # The crate's TopoWalker: visits each node once every node pointing to it has been visited.
    library.obj("walker", [("dep_counts", ("list", "int")), ("stack", "int_stack")], getters=False)
    library.method(
        "walker",
        "has",
        "()",
        "bool",
        lambda: [library.ret(library.lt(library.int_(0), library.g(library.inner("stack"), "len")))],
    )
    library.method("walker", "get", "()", "int", lambda: [library.ret(library.m(library.inner("stack"), "top"))])
    library.method(
        "walker",
        "enter",
        ("list", ("list", "int")),
        None,
        lambda: [
            builder.let("source", library.m(library.inner("stack"), "pop")),
            library.each(
                library.get(builder.use("arg"), builder.use("source")),
                "dest",
                builder.let(
                    "c", library.sub(library.get(library.inner("dep_counts"), builder.use("dest")), library.int_(1))
                ),
                library.list_set(library.inner("dep_counts"), builder.use("dest"), builder.use("c")),
                library.if_(
                    library.eq(builder.use("c"), library.int_(0)),
                    library.m(library.inner("stack"), "push", builder.use("dest")),
                ),
            ),
        ],
    )
    library.method(
        "walker",
        "skip",
        ("list", ("list", "int")),
        None,
        lambda: [
            builder.let("source", library.m(library.inner("stack"), "pop")),
            library.each(
                library.get(builder.use("arg"), builder.use("source")),
                "dest",
                library.list_set(
                    library.inner("dep_counts"),
                    builder.use("dest"),
                    library.sub(library.get(library.inner("dep_counts"), builder.use("dest")), library.int_(1)),
                ),
            ),
        ],
    )

    def zeros(count, name):
        return [
            builder.let(name, library.new_list("int")),
            library.range_(count, name + "_i", library.push(builder.use(name), library.int_(0))),
        ]

    library.func(
        "walker_whole",
        ("list", ("list", "int")),
        "walker",
        lambda: [
            *zeros(library.len_(builder.use("arg")), "counts"),
            library.each(
                builder.use("arg"),
                "dests",
                library.each(
                    builder.use("dests"),
                    "dest",
                    library.list_set(
                        builder.use("counts"),
                        builder.use("dest"),
                        library.add(library.get(builder.use("counts"), builder.use("dest")), library.int_(1)),
                    ),
                ),
            ),
            builder.let("stack", library.call("int_stack_new")),
            library.range_(
                library.len_(builder.use("arg")),
                "n",
                library.if_(
                    library.eq(library.get(builder.use("counts"), builder.use("n")), library.int_(0)),
                    library.m(builder.use("stack"), "push", builder.use("n")),
                ),
            ),
            library.ret(
                library.new("walker", entry("dep_counts", builder.use("counts")), entry("stack", builder.use("stack")))
            ),
        ],
    )
    library.func(
        "walker_rooted",
        ("tup", ("list", ("list", "int")), "int"),
        "walker",
        lambda: [
            builder.let("edges", library.a(0)),
            *zeros(library.len_(builder.use("edges")), "counts"),
            *zeros(library.len_(builder.use("edges")), "seen"),
            builder.let("dfs", library.call("int_stack_new")),
            library.m(builder.use("dfs"), "push", library.a(1)),
            builder.module_builder.labeled(
                "dfsl",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.eq(library.g(builder.use("dfs"), "len"), library.int_(0)),
                            builder.module_builder.return_label("dfsl"),
                        ),
                        builder.let("source", library.m(builder.use("dfs"), "pop")),
                        library.if_(
                            library.eq(library.get(builder.use("seen"), builder.use("source")), library.int_(0)),
                            library.list_set(builder.use("seen"), builder.use("source"), library.int_(1)),
                            library.each(
                                library.get(builder.use("edges"), builder.use("source")),
                                "dest",
                                library.m(builder.use("dfs"), "push", builder.use("dest")),
                                library.list_set(
                                    builder.use("counts"),
                                    builder.use("dest"),
                                    library.add(
                                        library.get(builder.use("counts"), builder.use("dest")), library.int_(1)
                                    ),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.let("stack", library.call("int_stack_new")),
            library.m(builder.use("stack"), "push", library.a(1)),
            library.ret(
                library.new("walker", entry("dep_counts", builder.use("counts")), entry("stack", builder.use("stack")))
            ),
        ],
    )

    def walk(walker, body_statements):
        """`while let Some(k) = walker.get()` with `k` bound to the walker's current node."""
        return _walk_named(library, walker, "k", body_statements)

    def option_node():
        return ("opt", "node")

    def option_diff():
        return ("opt", "diff")

    def lookup(map_, key):
        return builder.call_method(map_, "get", key)

    def lookup_int(map_, key):
        return builder.module_builder.as_(builder.call_method(map_, "get", key), builder.module_builder.types_int())

    def body():
        previous = library.a(1)
        version = library.a(2)
        out = []
        # delete graph from the previous version
        out += [
            builder.let("dg_data", library.new_list(option_node())),
            builder.let("dg_edges", library.new_list(("list", "int"))),
            builder.let("dg_lookup", library.new_map("str", "int_box")),
            builder.let("prev_nodes", library.new_list("graph_entry")),
            builder.match_of(
                previous,
                "pv",
                None,
                (
                    "some",
                    builder.sequence(
                        library.each(
                            builder.use("pv"),
                            "ent",
                            library.push(builder.use("prev_nodes"), builder.use("ent")),
                            builder.call_method(
                                builder.use("dg_lookup"),
                                "put",
                                builder.tuple(
                                    builder.field(builder.use("ent"), "key"),
                                    builder.module_builder.as_(
                                        library.len_(builder.use("dg_data")), library.type_lowered("int_box")
                                    ),
                                ),
                            ),
                            library.push(
                                builder.use("dg_data"),
                                library.some(
                                    "node", library.call("node_clone", builder.field(builder.use("ent"), "body"))
                                ),
                            ),
                            library.push(builder.use("dg_edges"), library.new_list("int")),
                        ),
                    ),
                ),
                ("none", builder.sequence()),
            ),
            library.each(
                builder.use("prev_nodes"),
                "ent",
                builder.let("gk", lookup_int(builder.use("dg_lookup"), builder.field(builder.use("ent"), "key"))),
                library.each(
                    builder.field(builder.use("ent"), "deps"),
                    "dep",
                    library.push(
                        library.get(builder.use("dg_edges"), lookup_int(builder.use("dg_lookup"), builder.use("dep"))),
                        builder.use("gk"),
                    ),
                ),
            ),
            builder.let("has_prev", library.lt(library.int_(0), library.len_(builder.use("prev_nodes")))),
        ]
        # create/update graph of the new version
        out += [
            builder.let("cg_keys", library.new_list("str")),
            builder.let("cg_data", library.new_list(option_diff())),
            builder.let("cg_edges", library.new_list(("list", "int"))),
            builder.let("cg_lookup", library.new_map("str", "int_box")),
            library.each(
                version,
                "ent",
                builder.call_method(
                    builder.use("cg_lookup"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("ent"), "key"),
                        builder.module_builder.as_(
                            library.len_(builder.use("cg_keys")), library.type_lowered("int_box")
                        ),
                    ),
                ),
                library.push(builder.use("cg_keys"), builder.field(builder.use("ent"), "key")),
                library.push(builder.use("cg_data"), library.none("diff")),
                library.push(builder.use("cg_edges"), library.new_list("int")),
            ),
            library.each(
                version,
                "ent",
                builder.let("gk", lookup_int(builder.use("cg_lookup"), builder.field(builder.use("ent"), "key"))),
                library.each(
                    builder.field(builder.use("ent"), "deps"),
                    "dep",
                    library.push(
                        library.get(builder.use("cg_edges"), lookup_int(builder.use("cg_lookup"), builder.use("dep"))),
                        builder.use("gk"),
                    ),
                ),
            ),
            builder.let("version_by_key", library.new_map("str", "graph_entry")),
            library.each(
                version,
                "ent",
                builder.call_method(
                    builder.use("version_by_key"),
                    "put",
                    builder.tuple(builder.field(builder.use("ent"), "key"), builder.use("ent")),
                ),
            ),
            builder.let("prev_by_key", library.new_map("str", "graph_entry")),
            library.each(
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
            builder.let("recreated_old", library.new_list("int")),
            builder.let("recreated_new", library.new_list("int")),
            *zeros(library.len_(builder.use("cg_keys")), "updated_old"),
            library.range_(
                library.len_(builder.use("cg_keys")),
                "uo",
                library.list_set(builder.use("updated_old"), builder.use("uo"), library.int_(-1)),
            ),
            builder.let("created", library.new_map("str", "int_box")),
            builder.let("w", library.call("walker_whole", builder.use("cg_edges"))),
            walk(
                builder.use("w"),
                [
                    library.m(builder.use("w"), "enter", builder.use("cg_edges")),
                    builder.let("key", library.get(builder.use("cg_keys"), builder.use("k"))),
                    builder.let(
                        "node", builder.field(lookup(builder.use("version_by_key"), builder.use("key")), "body")
                    ),
                    builder.let(
                        "old_k",
                        builder.match_of(
                            library.call("node_renamed_from", builder.use("node")),
                            "rf",
                            None,
                            ("some", builder.use("rf")),
                            ("none", builder.use("key")),
                        ),
                    ),
                    library.cell("create_it", library.false()),
                    library.ifel(
                        builder.call_method(builder.use("prev_by_key"), "has", builder.use("old_k")),
                        [
                            builder.let(
                                "old_node",
                                builder.field(lookup(builder.use("prev_by_key"), builder.use("old_k")), "body"),
                            ),
                            builder.let("dk", lookup_int(builder.use("dg_lookup"), builder.use("old_k"))),
                            builder.match_of(
                                library.call(
                                    "node_compare",
                                    builder.tuple(builder.use("node"), builder.use("old_node"), builder.use("created")),
                                ),
                                "_",
                                None,
                                (
                                    "do_nothing",
                                    library.list_set(builder.use("dg_data"), builder.use("dk"), library.none("node")),
                                ),
                                (
                                    "update",
                                    builder.sequence(
                                        builder.let(
                                            "old_data",
                                            library.unwrap(
                                                library.get(builder.use("dg_data"), builder.use("dk")),
                                                "update of a consumed node",
                                            ),
                                        ),
                                        library.list_set(
                                            builder.use("dg_data"), builder.use("dk"), library.none("node")
                                        ),
                                        library.list_set(
                                            builder.use("cg_data"),
                                            builder.use("k"),
                                            library.some(
                                                "diff",
                                                library.variant(
                                                    "diff",
                                                    "update",
                                                    library.mk(
                                                        "diff_update",
                                                        entry("old", builder.use("old_data")),
                                                        entry("new", library.call("node_clone", builder.use("node"))),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        library.list_set(
                                            builder.use("updated_old"), builder.use("k"), builder.use("dk")
                                        ),
                                    ),
                                ),
                                (
                                    "recreate",
                                    builder.sequence(
                                        builder.module_builder.set(
                                            builder.field(builder.use("create_it"), "value"), library.true()
                                        ),
                                        library.push(builder.use("recreated_old"), builder.use("dk")),
                                        library.push(builder.use("recreated_new"), builder.use("k")),
                                    ),
                                ),
                            ),
                        ],
                        [builder.module_builder.set(builder.field(builder.use("create_it"), "value"), library.true())],
                    ),
                    library.if_(
                        builder.field(builder.use("create_it"), "value"),
                        builder.call_method(
                            builder.use("created"),
                            "put",
                            builder.tuple(
                                builder.use("key"),
                                builder.module_builder.as_(library.int_(1), library.type_lowered("int_box")),
                            ),
                        ),
                        library.list_set(
                            builder.use("cg_data"),
                            builder.use("k"),
                            library.some(
                                "diff",
                                library.variant("diff", "create", library.call("node_clone", builder.use("node"))),
                            ),
                        ),
                    ),
                ],
            ),
        ]
        # coalesce deletes
        out += [
            *zeros(library.len_(builder.use("dg_data")), "delete_coalesced"),
            library.range_(
                library.len_(builder.use("dg_data")),
                "dc",
                library.list_set(builder.use("delete_coalesced"), builder.use("dc"), library.int_(-1)),
            ),
            builder.let("w2", library.call("walker_whole", builder.use("dg_edges"))),
            walk(
                builder.use("w2"),
                [
                    library.m(builder.use("w2"), "enter", builder.use("dg_edges")),
                    builder.let("gk", builder.use("k")),
                    builder.match_of(
                        library.get(builder.use("dg_data"), builder.use("gk")),
                        "root0",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                library.list_set(builder.use("dg_data"), builder.use("gk"), library.none("node")),
                                builder.let("root", builder.use("root0")),
                                builder.let(
                                    "ci",
                                    library.call(
                                        "walker_rooted", builder.tuple(builder.use("dg_edges"), builder.use("gk"))
                                    ),
                                ),
                                library.m(builder.use("ci"), "enter", builder.use("dg_edges")),
                                _walk_named(
                                    library,
                                    builder.use("ci"),
                                    "ok",
                                    [
                                        builder.match_of(
                                            library.get(builder.use("dg_data"), builder.use("ok")),
                                            "other",
                                            None,
                                            ("none", library.m(builder.use("ci"), "enter", builder.use("dg_edges"))),
                                            (
                                                "some",
                                                builder.sequence(
                                                    library.list_set(
                                                        builder.use("dg_data"), builder.use("ok"), library.none("node")
                                                    ),
                                                    builder.match_of(
                                                        library.call(
                                                            "node_delete_coalesce",
                                                            builder.tuple(builder.use("root"), builder.use("other")),
                                                        ),
                                                        "back",
                                                        None,
                                                        (
                                                            "some",
                                                            builder.sequence(
                                                                library.list_set(
                                                                    builder.use("dg_data"),
                                                                    builder.use("ok"),
                                                                    library.some("node", builder.use("back")),
                                                                ),
                                                                library.m(
                                                                    builder.use("ci"), "skip", builder.use("dg_edges")
                                                                ),
                                                            ),
                                                        ),
                                                        (
                                                            "none",
                                                            builder.sequence(
                                                                library.list_set(
                                                                    builder.use("delete_coalesced"),
                                                                    builder.use("ok"),
                                                                    builder.use("gk"),
                                                                ),
                                                                library.m(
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
                                library.list_set(
                                    builder.use("dg_data"), builder.use("gk"), library.some("node", builder.use("root"))
                                ),
                            ),
                        ),
                    ),
                ],
            ),
        ]
        # coalesce creates
        out += [
            *zeros(library.len_(builder.use("cg_keys")), "create_coalesced"),
            library.range_(
                library.len_(builder.use("cg_keys")),
                "cc",
                library.list_set(builder.use("create_coalesced"), builder.use("cc"), library.int_(-1)),
            ),
            builder.let("w3", library.call("walker_whole", builder.use("cg_edges"))),
            walk(
                builder.use("w3"),
                [
                    library.m(builder.use("w3"), "enter", builder.use("cg_edges")),
                    builder.let("gk", builder.use("k")),
                    builder.match_of(
                        library.get(builder.use("cg_data"), builder.use("gk")),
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
                                            library.call(
                                                "walker_rooted",
                                                builder.tuple(builder.use("cg_edges"), builder.use("gk")),
                                            ),
                                        ),
                                        library.m(builder.use("ci"), "enter", builder.use("cg_edges")),
                                        _walk_named(
                                            library,
                                            builder.use("ci"),
                                            "ok",
                                            [
                                                builder.match_of(
                                                    library.get(builder.use("cg_data"), builder.use("ok")),
                                                    "od",
                                                    None,
                                                    (
                                                        "none",
                                                        library.m(builder.use("ci"), "enter", builder.use("cg_edges")),
                                                    ),
                                                    (
                                                        "some",
                                                        builder.match_of(
                                                            builder.use("od"),
                                                            "other",
                                                            None,
                                                            (
                                                                "update",
                                                                library.m(
                                                                    builder.use("ci"), "skip", builder.use("cg_edges")
                                                                ),
                                                            ),
                                                            (
                                                                "create",
                                                                builder.match_of(
                                                                    library.call(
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
                                                                            library.list_set(
                                                                                builder.use("cg_data"),
                                                                                builder.use("ok"),
                                                                                library.some(
                                                                                    "diff",
                                                                                    library.variant(
                                                                                        "diff",
                                                                                        "create",
                                                                                        builder.use("back"),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                            library.m(
                                                                                builder.use("ci"),
                                                                                "skip",
                                                                                builder.use("cg_edges"),
                                                                            ),
                                                                        ),
                                                                    ),
                                                                    (
                                                                        "none",
                                                                        builder.sequence(
                                                                            library.list_set(
                                                                                builder.use("cg_data"),
                                                                                builder.use("ok"),
                                                                                library.none("diff"),
                                                                            ),
                                                                            library.list_set(
                                                                                builder.use("create_coalesced"),
                                                                                builder.use("ok"),
                                                                                builder.use("gk"),
                                                                            ),
                                                                            library.m(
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
            builder.let("op_old", library.new_list("int")),
            builder.let("op_new", library.new_list("int")),
            *zeros(library.len_(builder.use("dg_data")), "old_op"),
            library.range_(
                library.len_(builder.use("dg_data")),
                "oo",
                library.list_set(builder.use("old_op"), builder.use("oo"), library.int_(-1)),
            ),
            *zeros(library.len_(builder.use("cg_keys")), "new_op"),
            library.range_(
                library.len_(builder.use("cg_keys")),
                "no",
                library.list_set(builder.use("new_op"), builder.use("no"), library.int_(-1)),
            ),
            builder.let("dw_edges", library.new_list(("list", "int"))),
            library.range_(
                library.len_(builder.use("dg_data")),
                "dwi",
                library.push(builder.use("dw_edges"), library.new_list("int")),
            ),
            library.each(
                builder.use("prev_nodes"),
                "ent",
                builder.let("gk", lookup_int(builder.use("dg_lookup"), builder.field(builder.use("ent"), "key"))),
                library.each(
                    builder.field(builder.use("ent"), "deps"),
                    "dep",
                    library.push(
                        library.get(builder.use("dw_edges"), builder.use("gk")),
                        lookup_int(builder.use("dg_lookup"), builder.use("dep")),
                    ),
                ),
            ),
            builder.let("w4", library.call("walker_whole", builder.use("dw_edges"))),
            walk(
                builder.use("w4"),
                [
                    library.m(builder.use("w4"), "enter", builder.use("dw_edges")),
                    library.if_(
                        library.is_some(library.get(builder.use("dg_data"), builder.use("k"))),
                        library.list_set(builder.use("old_op"), builder.use("k"), library.len_(builder.use("op_old"))),
                        library.push(builder.use("op_old"), builder.use("k")),
                        library.push(builder.use("op_new"), library.int_(-1)),
                    ),
                ],
            ),
            builder.let("w5", library.call("walker_whole", builder.use("cg_edges"))),
            walk(
                builder.use("w5"),
                [
                    library.m(builder.use("w5"), "enter", builder.use("cg_edges")),
                    builder.match_of(
                        library.get(builder.use("cg_data"), builder.use("k")),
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
                                        library.list_set(
                                            builder.use("new_op"), builder.use("k"), library.len_(builder.use("op_old"))
                                        ),
                                        library.push(builder.use("op_old"), library.int_(-1)),
                                        library.push(builder.use("op_new"), builder.use("k")),
                                    ),
                                ),
                                (
                                    "update",
                                    builder.sequence(
                                        builder.let("ogk", library.get(builder.use("updated_old"), builder.use("k"))),
                                        library.list_set(
                                            builder.use("old_op"),
                                            builder.use("ogk"),
                                            library.len_(builder.use("op_old")),
                                        ),
                                        library.list_set(
                                            builder.use("new_op"), builder.use("k"), library.len_(builder.use("op_old"))
                                        ),
                                        library.push(builder.use("op_old"), builder.use("ogk")),
                                        library.push(builder.use("op_new"), builder.use("k")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ],
            ),
            # absorbed nodes act through their roots' ops (BTreeMap order of the absorbed key)
            library.range_(
                library.len_(builder.use("dg_data")),
                "ab",
                library.if_(
                    library.not_(
                        library.eq(library.get(builder.use("delete_coalesced"), builder.use("ab")), library.int_(-1))
                    ),
                    library.list_set(
                        builder.use("old_op"),
                        builder.use("ab"),
                        library.get(
                            builder.use("old_op"), library.get(builder.use("delete_coalesced"), builder.use("ab"))
                        ),
                    ),
                ),
            ),
            library.range_(
                library.len_(builder.use("cg_keys")),
                "ab2",
                library.if_(
                    library.not_(
                        library.eq(library.get(builder.use("create_coalesced"), builder.use("ab2")), library.int_(-1))
                    ),
                    library.list_set(
                        builder.use("new_op"),
                        builder.use("ab2"),
                        library.get(
                            builder.use("new_op"), library.get(builder.use("create_coalesced"), builder.use("ab2"))
                        ),
                    ),
                ),
            ),
            builder.let("ops", library.new_list("op")),
            library.range_(
                library.len_(builder.use("op_old")),
                "oi",
                builder.let("o_old", library.get(builder.use("op_old"), builder.use("oi"))),
                builder.let("o_new", library.get(builder.use("op_new"), builder.use("oi"))),
                library.ifel(
                    library.eq(builder.use("o_new"), library.int_(-1)),
                    [
                        library.push(
                            builder.use("ops"),
                            library.variant(
                                "op",
                                "delete",
                                library.unwrap(
                                    library.get(builder.use("dg_data"), builder.use("o_old")), "deleted node consumed"
                                ),
                            ),
                        )
                    ],
                    [
                        builder.match_of(
                            library.unwrap(
                                library.get(builder.use("cg_data"), builder.use("o_new")), "op node consumed"
                            ),
                            "dv",
                            None,
                            (
                                "create",
                                library.push(builder.use("ops"), library.variant("op", "create", builder.use("dv"))),
                            ),
                            (
                                "update",
                                library.push(
                                    builder.use("ops"),
                                    library.variant(
                                        "op",
                                        "update",
                                        library.mk(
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
            builder.let("nops", library.len_(builder.use("ops"))),
        ]
        # ordering edges between ops
        out += [
            builder.let("ea", library.new_list("int")),
            builder.let("eb", library.new_list("int")),
            library.range_(
                library.len_(builder.use("prev_nodes")),
                "gk2",
                builder.let("op2", library.get(builder.use("old_op"), builder.use("gk2"))),
                library.if_(
                    library.and_(
                        library.not_(library.eq(builder.use("op2"), library.int_(-1))),
                        library.eq(
                            library.get(
                                builder.use("op_new"),
                                library.cond(
                                    library.eq(builder.use("op2"), library.int_(-1)),
                                    library.int_(0),
                                    builder.use("op2"),
                                ),
                            ),
                            library.int_(-1),
                        ),
                    ),
                    library.each(
                        builder.field(library.get(builder.use("prev_nodes"), builder.use("gk2")), "deps"),
                        "dep",
                        builder.let(
                            "dep_op",
                            library.get(
                                builder.use("old_op"), lookup_int(builder.use("dg_lookup"), builder.use("dep"))
                            ),
                        ),
                        library.if_(
                            library.not_(library.eq(builder.use("dep_op"), library.int_(-1))),
                            library.push(builder.use("ea"), builder.use("op2")),
                            library.push(builder.use("eb"), builder.use("dep_op")),
                        ),
                    ),
                ),
            ),
            library.each(
                version,
                "ent",
                builder.let("gk3", lookup_int(builder.use("cg_lookup"), builder.field(builder.use("ent"), "key"))),
                builder.let("op3", library.get(builder.use("new_op"), builder.use("gk3"))),
                library.if_(
                    library.not_(library.eq(builder.use("op3"), library.int_(-1))),
                    library.each(
                        builder.field(builder.use("ent"), "deps"),
                        "dep",
                        builder.let(
                            "dep_op",
                            library.get(
                                builder.use("new_op"), lookup_int(builder.use("cg_lookup"), builder.use("dep"))
                            ),
                        ),
                        library.if_(
                            library.not_(library.eq(builder.use("dep_op"), library.int_(-1))),
                            library.push(builder.use("ea"), builder.use("dep_op")),
                            library.push(builder.use("eb"), builder.use("op3")),
                        ),
                    ),
                ),
            ),
            library.range_(
                library.len_(builder.use("recreated_old")),
                "ri",
                library.push(
                    builder.use("ea"),
                    library.get(builder.use("old_op"), library.get(builder.use("recreated_old"), builder.use("ri"))),
                ),
                library.push(
                    builder.use("eb"),
                    library.get(builder.use("new_op"), library.get(builder.use("recreated_new"), builder.use("ri"))),
                ),
            ),
        ]
        # names released by one op and acquired by another: release first
        out += [
            builder.let("rel_names", library.new_list("str")),
            builder.let("released", library.new_map("str", ("list", "int"))),
            builder.let("acquired", library.new_map("str", ("list", "int"))),
        ]

        def note(map_, name_list, name, operation):
            return builder.sequence(
                library.if_(
                    library.not_(builder.call_method(map_, "has", name)),
                    builder.call_method(map_, "put", builder.tuple(name, library.new_list("int"))),
                    *([library.push(name_list, name)] if name_list is not None else []),
                ),
                library.push(lookup(map_, name), operation),
            )

        def names_of(list_, index, old):
            return builder.match_of(
                library.cond(
                    library.eq(index, library.int_(-1)),
                    library.none("graph_entry"),
                    library.some(
                        "graph_entry",
                        library.get(list_, library.cond(library.eq(index, library.int_(-1)), library.int_(0), index)),
                    ),
                ),
                "nn",
                None,
                (
                    "some",
                    library.call(
                        "node_names",
                        builder.tuple(
                            builder.field(builder.use("nn"), "body"), library.true() if old else library.false()
                        ),
                    ),
                ),
                ("none", library.new_list("str")),
            )

        def has_name(list_, name):
            return _contains_string(library, list_, name)

        out += [
            library.range_(
                library.len_(builder.use("op_old")),
                "on",
                builder.let(
                    "old_names",
                    names_of(builder.use("prev_nodes"), library.get(builder.use("op_old"), builder.use("on")), True),
                ),
                builder.let(
                    "new_names", names_of(version, library.get(builder.use("op_new"), builder.use("on")), False)
                ),
                library.each(
                    builder.use("old_names"),
                    "nm",
                    library.if_(
                        library.not_(has_name(builder.use("new_names"), builder.use("nm"))),
                        note(builder.use("released"), builder.use("rel_names"), builder.use("nm"), builder.use("on")),
                    ),
                ),
                library.each(
                    builder.use("new_names"),
                    "nm",
                    library.if_(
                        library.not_(has_name(builder.use("old_names"), builder.use("nm"))),
                        note(builder.use("acquired"), None, builder.use("nm"), builder.use("on")),
                    ),
                ),
            ),
            library.range_(
                library.len_(builder.use("dg_data")),
                "dci",
                builder.let("root", library.get(builder.use("delete_coalesced"), builder.use("dci"))),
                library.if_(
                    library.not_(library.eq(builder.use("root"), library.int_(-1))),
                    builder.let("rop", library.get(builder.use("old_op"), builder.use("root"))),
                    library.each(
                        library.call(
                            "node_names",
                            builder.tuple(
                                builder.field(library.get(builder.use("prev_nodes"), builder.use("dci")), "body"),
                                library.true(),
                            ),
                        ),
                        "nm",
                        note(builder.use("released"), builder.use("rel_names"), builder.use("nm"), builder.use("rop")),
                    ),
                ),
            ),
            library.range_(
                library.len_(builder.use("cg_keys")),
                "cci",
                builder.let("root", library.get(builder.use("create_coalesced"), builder.use("cci"))),
                library.if_(
                    library.not_(library.eq(builder.use("root"), library.int_(-1))),
                    builder.let("rop", library.get(builder.use("new_op"), builder.use("root"))),
                    library.each(
                        library.call(
                            "node_names",
                            builder.tuple(
                                builder.field(library.get(version, builder.use("cci")), "body"), library.false()
                            ),
                        ),
                        "nm",
                        note(builder.use("acquired"), None, builder.use("nm"), builder.use("rop")),
                    ),
                ),
            ),
            library.each(
                builder.use("rel_names"),
                "nm",
                library.if_(
                    builder.call_method(builder.use("acquired"), "has", builder.use("nm")),
                    library.each(
                        lookup(builder.use("acquired"), builder.use("nm")),
                        "aop",
                        library.each(
                            lookup(builder.use("released"), builder.use("nm")),
                            "rop",
                            library.push(builder.use("ea"), builder.use("rop")),
                            library.push(builder.use("eb"), builder.use("aop")),
                        ),
                    ),
                ),
            ),
        ]
        if ordering:
            out += [
                builder.let("new_for_ordering", library.new_list(("tup", "node", "int"))),
                library.each(
                    version,
                    "ent",
                    builder.let("gk4", lookup_int(builder.use("cg_lookup"), builder.field(builder.use("ent"), "key"))),
                    library.push(
                        builder.use("new_for_ordering"),
                        builder.tuple(
                            builder.field(builder.use("ent"), "body"),
                            library.get(builder.use("new_op"), builder.use("gk4")),
                        ),
                    ),
                ),
                library.each(
                    library.call("node_ordering", builder.tuple(builder.use("new_for_ordering"), builder.use("ops"))),
                    "oe",
                    library.push(builder.use("ea"), library.tuple_element(builder.use("oe"), 0)),
                    library.push(builder.use("eb"), library.tuple_element(builder.use("oe"), 1)),
                ),
            ]
        # strongly connected groups of ops, applied in dependency order (lowest first op first)
        out += [
            builder.let("adj", library.new_list(("list", "int"))),
            library.range_(builder.use("nops"), "ai", library.push(builder.use("adj"), library.new_list("int"))),
            library.range_(
                library.len_(builder.use("ea")),
                "ei",
                library.if_(
                    library.not_(
                        library.eq(
                            library.get(builder.use("ea"), builder.use("ei")),
                            library.get(builder.use("eb"), builder.use("ei")),
                        )
                    ),
                    library.push(
                        library.get(builder.use("adj"), library.get(builder.use("ea"), builder.use("ei"))),
                        library.get(builder.use("eb"), builder.use("ei")),
                    ),
                ),
            ),
            builder.let("reach", library.new_list(("list", "bool"))),
            library.range_(
                builder.use("nops"),
                "start",
                builder.let("seen", library.new_list("bool")),
                library.range_(builder.use("nops"), "si", library.push(builder.use("seen"), library.false())),
                builder.let("st", library.call("int_stack_new")),
                library.m(builder.use("st"), "push", builder.use("start")),
                builder.module_builder.labeled(
                    "rl",
                    builder.module_builder.loop(
                        builder.sequence(
                            library.if_(
                                library.eq(library.g(builder.use("st"), "len"), library.int_(0)),
                                builder.module_builder.return_label("rl"),
                            ),
                            builder.let("op4", library.m(builder.use("st"), "pop")),
                            library.each(
                                library.get(builder.use("adj"), builder.use("op4")),
                                "nx",
                                library.if_(
                                    library.not_(library.get(builder.use("seen"), builder.use("nx"))),
                                    library.list_set(builder.use("seen"), builder.use("nx"), library.true()),
                                    library.m(builder.use("st"), "push", builder.use("nx")),
                                ),
                            ),
                        )
                    ),
                ),
                library.push(builder.use("reach"), builder.use("seen")),
            ),
            *zeros(builder.use("nops"), "group_of"),
            library.range_(
                builder.use("nops"),
                "gi",
                library.list_set(builder.use("group_of"), builder.use("gi"), library.int_(-1)),
            ),
            builder.let("groups", library.new_list(("list", "int"))),
            library.range_(
                builder.use("nops"),
                "op5",
                library.if_(
                    library.eq(library.get(builder.use("group_of"), builder.use("op5")), library.int_(-1)),
                    builder.let("members", library.new_list("int")),
                    library.range_(
                        builder.use("nops"),
                        "other",
                        library.if_(
                            library.and_(
                                library.not_(library.lt(builder.use("other"), builder.use("op5"))),
                                library.or_(
                                    library.eq(builder.use("other"), builder.use("op5")),
                                    library.and_(
                                        library.get(
                                            library.get(builder.use("reach"), builder.use("op5")), builder.use("other")
                                        ),
                                        library.get(
                                            library.get(builder.use("reach"), builder.use("other")), builder.use("op5")
                                        ),
                                    ),
                                ),
                            ),
                            library.push(builder.use("members"), builder.use("other")),
                        ),
                    ),
                    library.each(
                        builder.use("members"),
                        "mem",
                        library.list_set(
                            builder.use("group_of"), builder.use("mem"), library.len_(builder.use("groups"))
                        ),
                    ),
                    library.push(builder.use("groups"), builder.use("members")),
                ),
            ),
            builder.let("ngroups", library.len_(builder.use("groups"))),
            builder.let("group_edges", library.new_list(("list", "int"))),
            library.range_(
                builder.use("ngroups"), "ge", library.push(builder.use("group_edges"), library.new_list("int"))
            ),
            *zeros(builder.use("ngroups"), "group_deps"),
            library.range_(
                library.len_(builder.use("ea")),
                "ei2",
                builder.let(
                    "ga", library.get(builder.use("group_of"), library.get(builder.use("ea"), builder.use("ei2")))
                ),
                builder.let(
                    "gb", library.get(builder.use("group_of"), library.get(builder.use("eb"), builder.use("ei2")))
                ),
                library.if_(
                    library.and_(
                        library.not_(
                            library.eq(
                                library.get(builder.use("ea"), builder.use("ei2")),
                                library.get(builder.use("eb"), builder.use("ei2")),
                            )
                        ),
                        library.not_(library.eq(builder.use("ga"), builder.use("gb"))),
                        library.not_(
                            _contains_string(
                                library, library.get(builder.use("group_edges"), builder.use("ga")), builder.use("gb")
                            )
                        ),
                    ),
                    library.push(library.get(builder.use("group_edges"), builder.use("ga")), builder.use("gb")),
                    library.list_set(
                        builder.use("group_deps"),
                        builder.use("gb"),
                        library.add(library.get(builder.use("group_deps"), builder.use("gb")), library.int_(1)),
                    ),
                ),
            ),
            builder.let("ready", library.new_list("bool")),
            library.range_(
                builder.use("ngroups"),
                "rg",
                library.push(
                    builder.use("ready"),
                    library.eq(library.get(builder.use("group_deps"), builder.use("rg")), library.int_(0)),
                ),
            ),
            builder.module_builder.labeled(
                "apply",
                builder.module_builder.loop(
                    builder.sequence(
                        library.cell("best", library.int_(-1)),
                        library.range_(
                            builder.use("ngroups"),
                            "cand",
                            library.if_(
                                library.and_(
                                    library.get(builder.use("ready"), builder.use("cand")),
                                    library.or_(
                                        library.eq(library.cv("best"), library.int_(-1)),
                                        library.lt(
                                            library.get(
                                                library.get(builder.use("groups"), builder.use("cand")), library.int_(0)
                                            ),
                                            library.get(
                                                library.get(
                                                    builder.use("groups"),
                                                    library.cond(
                                                        library.eq(library.cv("best"), library.int_(-1)),
                                                        library.int_(0),
                                                        library.cv("best"),
                                                    ),
                                                ),
                                                library.int_(0),
                                            ),
                                        ),
                                    ),
                                ),
                                library.cset("best", builder.use("cand")),
                            ),
                        ),
                        library.if_(
                            library.eq(library.cv("best"), library.int_(-1)),
                            builder.module_builder.return_label("apply"),
                        ),
                        builder.let("grp", library.cv("best")),
                        library.list_set(builder.use("ready"), builder.use("grp"), library.false()),
                        builder.let("group_ops", library.new_list("op")),
                        library.each(
                            library.get(builder.use("groups"), builder.use("grp")),
                            "gop",
                            library.push(builder.use("group_ops"), library.get(builder.use("ops"), builder.use("gop"))),
                        ),
                        library.call("node_apply", builder.tuple(library.a(0), builder.use("group_ops"))),
                        library.each(
                            library.get(builder.use("group_edges"), builder.use("grp")),
                            "nxg",
                            builder.let(
                                "cnt",
                                library.sub(
                                    library.get(builder.use("group_deps"), builder.use("nxg")), library.int_(1)
                                ),
                            ),
                            library.list_set(builder.use("group_deps"), builder.use("nxg"), builder.use("cnt")),
                            library.if_(
                                library.eq(builder.use("cnt"), library.int_(0)),
                                library.list_set(builder.use("ready"), builder.use("nxg"), library.true()),
                            ),
                        ),
                    )
                ),
            ),
        ]
        return out

    library.func(
        "migrate_graph",
        ("tup", "migrate_context", ("opt", ("list", "graph_entry")), ("list", "graph_entry")),
        None,
        body,
    )


def _walk_named(library, walker, name, body_statements):
    builder = library.builder
    label = library.label("walk")
    return builder.module_builder.labeled(
        label,
        builder.module_builder.loop(
            builder.sequence(
                library.if_(library.not_(library.m(walker, "has")), builder.module_builder.return_label(label)),
                builder.let(name, library.m(walker, "get")),
                *body_statements,
            )
        ),
    )


def _contains_string(library, list_, value):
    return contains(library, list_, lambda element: element, value)
