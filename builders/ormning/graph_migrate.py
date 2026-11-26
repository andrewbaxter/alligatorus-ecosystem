"""The crate's `graph_migrate`: a schema version is a graph of nodes (tables, fields, indices, constraints, ...) keyed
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
- `node_apply((context, operations))`: emits the statements of a group of ops (several when they can't be ordered);
- `node_ordering((new, operations))` -> list(tup(int, int)): extra op ordering edges, when `ordering` is set.
"""

from ..source_builder import entry
from .common import contains


def declare(library, ordering=False):
    """Records, unions and objects of the algorithm, then the `migrate_graph((context, previous, version))` function."""
    builder = library.builder
    library.record("graph_entry", [("key", "str"), ("deps", ("list", "str")), ("body", "node")])
    library.enum("comparison", ["do_nothing", "recreate", "update"])
    library.record("op_update", [("new", "node"), ("old", "node")])
    library.union("op", [("create", "node"), ("delete", "node"), ("update", "op_update")])
    library.record("diff_update", [("old", "node"), ("new", "node")])
    library.union("diff", [("create", "node"), ("update", "diff_update")])
    # an int stack: `items` holds `len` live elements
    library.object("int_stack", [("items", ("list", "int")), ("len", "int")], getters=["len"])
    library.method(
        "int_stack",
        "push",
        "int",
        None,
        lambda: [
            library.if_else(
                library.less(library.inner("len"), library.length(library.inner("items"))),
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
            library.return_value(library.get(library.inner("items"), library.inner("len"))),
        ],
    )
    library.method(
        "int_stack",
        "top",
        "()",
        "int",
        lambda: [
            library.return_value(
                library.get(library.inner("items"), library.sub(library.inner("len"), library.int_(1)))
            )
        ],
    )
    library.function(
        "int_stack_new",
        "()",
        "int_stack",
        lambda: [
            library.return_value(
                library.new("int_stack", entry("items", library.new_list("int")), entry("len", library.int_(0)))
            )
        ],
    )

    # The crate's TopoWalker: visits each node once every node pointing to it has been visited.
    library.object("walker", [("dep_counts", ("list", "int")), ("stack", "int_stack")], getters=False)
    library.method(
        "walker",
        "has",
        "()",
        "bool",
        lambda: [library.return_value(library.less(library.int_(0), library.accessor(library.inner("stack"), "len")))],
    )
    library.method(
        "walker", "get", "()", "int", lambda: [library.return_value(library.call_method(library.inner("stack"), "top"))]
    )
    library.method(
        "walker",
        "enter",
        ("list", ("list", "int")),
        None,
        lambda: [
            builder.let("source", library.call_method(library.inner("stack"), "pop")),
            library.each(
                library.get(builder.use("arg"), builder.use("source")),
                "destination",
                builder.let(
                    "count",
                    library.sub(library.get(library.inner("dep_counts"), builder.use("destination")), library.int_(1)),
                ),
                library.list_set(library.inner("dep_counts"), builder.use("destination"), builder.use("count")),
                library.if_(
                    library.equal(builder.use("count"), library.int_(0)),
                    library.call_method(library.inner("stack"), "push", builder.use("destination")),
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
            builder.let("source", library.call_method(library.inner("stack"), "pop")),
            library.each(
                library.get(builder.use("arg"), builder.use("source")),
                "destination",
                library.list_set(
                    library.inner("dep_counts"),
                    builder.use("destination"),
                    library.sub(library.get(library.inner("dep_counts"), builder.use("destination")), library.int_(1)),
                ),
            ),
        ],
    )

    def zeros(count, name):
        return [
            builder.let(name, library.new_list("int")),
            library.range_(count, name + "_index", library.push(builder.use(name), library.int_(0))),
        ]

    library.function(
        "walker_whole",
        ("list", ("list", "int")),
        "walker",
        lambda: [
            *zeros(library.length(builder.use("arg")), "counts"),
            library.each(
                builder.use("arg"),
                "destinations",
                library.each(
                    builder.use("destinations"),
                    "destination",
                    library.list_set(
                        builder.use("counts"),
                        builder.use("destination"),
                        library.add(library.get(builder.use("counts"), builder.use("destination")), library.int_(1)),
                    ),
                ),
            ),
            builder.let("stack", library.call("int_stack_new")),
            library.range_(
                library.length(builder.use("arg")),
                "node_index",
                library.if_(
                    library.equal(library.get(builder.use("counts"), builder.use("node_index")), library.int_(0)),
                    library.call_method(builder.use("stack"), "push", builder.use("node_index")),
                ),
            ),
            library.return_value(
                library.new("walker", entry("dep_counts", builder.use("counts")), entry("stack", builder.use("stack")))
            ),
        ],
    )
    library.function(
        "walker_rooted",
        ("tup", ("list", ("list", "int")), "int"),
        "walker",
        lambda: [
            builder.let("edges", library.argument_element(0)),
            *zeros(library.length(builder.use("edges")), "counts"),
            *zeros(library.length(builder.use("edges")), "seen"),
            builder.let("depth_first_stack", library.call("int_stack_new")),
            library.call_method(builder.use("depth_first_stack"), "push", library.argument_element(1)),
            builder.module_builder.labeled(
                "depth_first_search",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.equal(library.accessor(builder.use("depth_first_stack"), "len"), library.int_(0)),
                            builder.module_builder.return_label("depth_first_search"),
                        ),
                        builder.let("source", library.call_method(builder.use("depth_first_stack"), "pop")),
                        library.if_(
                            library.equal(library.get(builder.use("seen"), builder.use("source")), library.int_(0)),
                            library.list_set(builder.use("seen"), builder.use("source"), library.int_(1)),
                            library.each(
                                library.get(builder.use("edges"), builder.use("source")),
                                "destination",
                                library.call_method(
                                    builder.use("depth_first_stack"), "push", builder.use("destination")
                                ),
                                library.list_set(
                                    builder.use("counts"),
                                    builder.use("destination"),
                                    library.add(
                                        library.get(builder.use("counts"), builder.use("destination")), library.int_(1)
                                    ),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.let("stack", library.call("int_stack_new")),
            library.call_method(builder.use("stack"), "push", library.argument_element(1)),
            library.return_value(
                library.new("walker", entry("dep_counts", builder.use("counts")), entry("stack", builder.use("stack")))
            ),
        ],
    )

    def walk(walker, body_statements):
        """`while let Some(current) = walker.get()` with `current` bound to the walker's current node."""
        return _walk_named(library, walker, "current", body_statements)

    def option_node():
        return ("opt", "node")

    def option_diff():
        return ("opt", "diff")

    def lookup(map_, key):
        return builder.call_method(map_, "get", key)

    def lookup_int(map_, key):
        return builder.module_builder.as_(builder.call_method(map_, "get", key), builder.module_builder.types_int())

    def body():
        previous = library.argument_element(1)
        version = library.argument_element(2)
        out = []
        # delete graph from the previous version
        out += [
            builder.let("delete_graph_data", library.new_list(option_node())),
            builder.let("delete_graph_edges", library.new_list(("list", "int"))),
            builder.let("delete_graph_lookup", library.new_map("str", "int_box")),
            builder.let("previous_nodes", library.new_list("graph_entry")),
            builder.match_of(
                previous,
                "previous_entries",
                None,
                (
                    "some",
                    builder.sequence(
                        library.each(
                            builder.use("previous_entries"),
                            "entry",
                            library.push(builder.use("previous_nodes"), builder.use("entry")),
                            builder.call_method(
                                builder.use("delete_graph_lookup"),
                                "put",
                                builder.tuple(
                                    builder.field(builder.use("entry"), "key"),
                                    builder.module_builder.as_(
                                        library.length(builder.use("delete_graph_data")),
                                        library.type_lowered("int_box"),
                                    ),
                                ),
                            ),
                            library.push(
                                builder.use("delete_graph_data"),
                                library.some(
                                    "node", library.call("node_clone", builder.field(builder.use("entry"), "body"))
                                ),
                            ),
                            library.push(builder.use("delete_graph_edges"), library.new_list("int")),
                        ),
                    ),
                ),
                ("none", builder.sequence()),
            ),
            library.each(
                builder.use("previous_nodes"),
                "entry",
                builder.let(
                    "entry_index",
                    lookup_int(builder.use("delete_graph_lookup"), builder.field(builder.use("entry"), "key")),
                ),
                library.each(
                    builder.field(builder.use("entry"), "deps"),
                    "dependency",
                    library.push(
                        library.get(
                            builder.use("delete_graph_edges"),
                            lookup_int(builder.use("delete_graph_lookup"), builder.use("dependency")),
                        ),
                        builder.use("entry_index"),
                    ),
                ),
            ),
            builder.let("has_previous", library.less(library.int_(0), library.length(builder.use("previous_nodes")))),
        ]
        # create/update graph of the new version
        out += [
            builder.let("create_graph_keys", library.new_list("str")),
            builder.let("create_graph_data", library.new_list(option_diff())),
            builder.let("create_graph_edges", library.new_list(("list", "int"))),
            builder.let("create_graph_lookup", library.new_map("str", "int_box")),
            library.each(
                version,
                "entry",
                builder.call_method(
                    builder.use("create_graph_lookup"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("entry"), "key"),
                        builder.module_builder.as_(
                            library.length(builder.use("create_graph_keys")), library.type_lowered("int_box")
                        ),
                    ),
                ),
                library.push(builder.use("create_graph_keys"), builder.field(builder.use("entry"), "key")),
                library.push(builder.use("create_graph_data"), library.none("diff")),
                library.push(builder.use("create_graph_edges"), library.new_list("int")),
            ),
            library.each(
                version,
                "entry",
                builder.let(
                    "entry_index",
                    lookup_int(builder.use("create_graph_lookup"), builder.field(builder.use("entry"), "key")),
                ),
                library.each(
                    builder.field(builder.use("entry"), "deps"),
                    "dependency",
                    library.push(
                        library.get(
                            builder.use("create_graph_edges"),
                            lookup_int(builder.use("create_graph_lookup"), builder.use("dependency")),
                        ),
                        builder.use("entry_index"),
                    ),
                ),
            ),
            builder.let("version_by_key", library.new_map("str", "graph_entry")),
            library.each(
                version,
                "entry",
                builder.call_method(
                    builder.use("version_by_key"),
                    "put",
                    builder.tuple(builder.field(builder.use("entry"), "key"), builder.use("entry")),
                ),
            ),
            builder.let("previous_by_key", library.new_map("str", "graph_entry")),
            library.each(
                builder.use("previous_nodes"),
                "entry",
                builder.call_method(
                    builder.use("previous_by_key"),
                    "put",
                    builder.tuple(builder.field(builder.use("entry"), "key"), builder.use("entry")),
                ),
            ),
        ]
        # compare: what each new node is
        out += [
            builder.let("recreated_old", library.new_list("int")),
            builder.let("recreated_new", library.new_list("int")),
            *zeros(library.length(builder.use("create_graph_keys")), "updated_old"),
            library.range_(
                library.length(builder.use("create_graph_keys")),
                "updated_index",
                library.list_set(builder.use("updated_old"), builder.use("updated_index"), library.int_(-1)),
            ),
            builder.let("created", library.new_map("str", "int_box")),
            builder.let("compare_walker", library.call("walker_whole", builder.use("create_graph_edges"))),
            walk(
                builder.use("compare_walker"),
                [
                    library.call_method(builder.use("compare_walker"), "enter", builder.use("create_graph_edges")),
                    builder.let("key", library.get(builder.use("create_graph_keys"), builder.use("current"))),
                    builder.let(
                        "node", builder.field(lookup(builder.use("version_by_key"), builder.use("key")), "body")
                    ),
                    builder.let(
                        "old_key",
                        builder.match_of(
                            library.call("node_renamed_from", builder.use("node")),
                            "renamed_from",
                            None,
                            ("some", builder.use("renamed_from")),
                            ("none", builder.use("key")),
                        ),
                    ),
                    library.cell("create_it", library.false()),
                    library.if_else(
                        builder.call_method(builder.use("previous_by_key"), "has", builder.use("old_key")),
                        [
                            builder.let(
                                "old_node",
                                builder.field(lookup(builder.use("previous_by_key"), builder.use("old_key")), "body"),
                            ),
                            builder.let(
                                "old_index", lookup_int(builder.use("delete_graph_lookup"), builder.use("old_key"))
                            ),
                            builder.match_of(
                                library.call(
                                    "node_compare",
                                    builder.tuple(builder.use("node"), builder.use("old_node"), builder.use("created")),
                                ),
                                "_",
                                None,
                                (
                                    "do_nothing",
                                    library.list_set(
                                        builder.use("delete_graph_data"), builder.use("old_index"), library.none("node")
                                    ),
                                ),
                                (
                                    "update",
                                    builder.sequence(
                                        builder.let(
                                            "old_data",
                                            library.unwrap(
                                                library.get(builder.use("delete_graph_data"), builder.use("old_index")),
                                                "update of a consumed node",
                                            ),
                                        ),
                                        library.list_set(
                                            builder.use("delete_graph_data"),
                                            builder.use("old_index"),
                                            library.none("node"),
                                        ),
                                        library.list_set(
                                            builder.use("create_graph_data"),
                                            builder.use("current"),
                                            library.some(
                                                "diff",
                                                library.variant(
                                                    "diff",
                                                    "update",
                                                    library.make_record(
                                                        "diff_update",
                                                        entry("old", builder.use("old_data")),
                                                        entry("new", library.call("node_clone", builder.use("node"))),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        library.list_set(
                                            builder.use("updated_old"), builder.use("current"), builder.use("old_index")
                                        ),
                                    ),
                                ),
                                (
                                    "recreate",
                                    builder.sequence(
                                        builder.module_builder.set(
                                            builder.field(builder.use("create_it"), "value"), library.true()
                                        ),
                                        library.push(builder.use("recreated_old"), builder.use("old_index")),
                                        library.push(builder.use("recreated_new"), builder.use("current")),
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
                            builder.use("create_graph_data"),
                            builder.use("current"),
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
            *zeros(library.length(builder.use("delete_graph_data")), "delete_coalesced"),
            library.range_(
                library.length(builder.use("delete_graph_data")),
                "delete_index",
                library.list_set(builder.use("delete_coalesced"), builder.use("delete_index"), library.int_(-1)),
            ),
            builder.let("delete_walker", library.call("walker_whole", builder.use("delete_graph_edges"))),
            walk(
                builder.use("delete_walker"),
                [
                    library.call_method(builder.use("delete_walker"), "enter", builder.use("delete_graph_edges")),
                    builder.let("root_index", builder.use("current")),
                    builder.match_of(
                        library.get(builder.use("delete_graph_data"), builder.use("root_index")),
                        "root_node",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                library.list_set(
                                    builder.use("delete_graph_data"), builder.use("root_index"), library.none("node")
                                ),
                                builder.let("root", builder.use("root_node")),
                                builder.let(
                                    "rooted_walker",
                                    library.call(
                                        "walker_rooted",
                                        builder.tuple(builder.use("delete_graph_edges"), builder.use("root_index")),
                                    ),
                                ),
                                library.call_method(
                                    builder.use("rooted_walker"), "enter", builder.use("delete_graph_edges")
                                ),
                                _walk_named(
                                    library,
                                    builder.use("rooted_walker"),
                                    "other_index",
                                    [
                                        builder.match_of(
                                            library.get(builder.use("delete_graph_data"), builder.use("other_index")),
                                            "other",
                                            None,
                                            (
                                                "none",
                                                library.call_method(
                                                    builder.use("rooted_walker"),
                                                    "enter",
                                                    builder.use("delete_graph_edges"),
                                                ),
                                            ),
                                            (
                                                "some",
                                                builder.sequence(
                                                    library.list_set(
                                                        builder.use("delete_graph_data"),
                                                        builder.use("other_index"),
                                                        library.none("node"),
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
                                                                    builder.use("delete_graph_data"),
                                                                    builder.use("other_index"),
                                                                    library.some("node", builder.use("back")),
                                                                ),
                                                                library.call_method(
                                                                    builder.use("rooted_walker"),
                                                                    "skip",
                                                                    builder.use("delete_graph_edges"),
                                                                ),
                                                            ),
                                                        ),
                                                        (
                                                            "none",
                                                            builder.sequence(
                                                                library.list_set(
                                                                    builder.use("delete_coalesced"),
                                                                    builder.use("other_index"),
                                                                    builder.use("root_index"),
                                                                ),
                                                                library.call_method(
                                                                    builder.use("rooted_walker"),
                                                                    "enter",
                                                                    builder.use("delete_graph_edges"),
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
                                    builder.use("delete_graph_data"),
                                    builder.use("root_index"),
                                    library.some("node", builder.use("root")),
                                ),
                            ),
                        ),
                    ),
                ],
            ),
        ]
        # coalesce creates
        out += [
            *zeros(library.length(builder.use("create_graph_keys")), "create_coalesced"),
            library.range_(
                library.length(builder.use("create_graph_keys")),
                "create_index",
                library.list_set(builder.use("create_coalesced"), builder.use("create_index"), library.int_(-1)),
            ),
            builder.let("create_walker", library.call("walker_whole", builder.use("create_graph_edges"))),
            walk(
                builder.use("create_walker"),
                [
                    library.call_method(builder.use("create_walker"), "enter", builder.use("create_graph_edges")),
                    builder.let("root_index", builder.use("current")),
                    builder.match_of(
                        library.get(builder.use("create_graph_data"), builder.use("root_index")),
                        "root_diff",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.match_of(
                                builder.use("root_diff"),
                                "root",
                                None,
                                ("update", builder.sequence()),
                                (
                                    "create",
                                    builder.sequence(
                                        builder.let(
                                            "rooted_walker",
                                            library.call(
                                                "walker_rooted",
                                                builder.tuple(
                                                    builder.use("create_graph_edges"), builder.use("root_index")
                                                ),
                                            ),
                                        ),
                                        library.call_method(
                                            builder.use("rooted_walker"), "enter", builder.use("create_graph_edges")
                                        ),
                                        _walk_named(
                                            library,
                                            builder.use("rooted_walker"),
                                            "other_index",
                                            [
                                                builder.match_of(
                                                    library.get(
                                                        builder.use("create_graph_data"), builder.use("other_index")
                                                    ),
                                                    "other_diff",
                                                    None,
                                                    (
                                                        "none",
                                                        library.call_method(
                                                            builder.use("rooted_walker"),
                                                            "enter",
                                                            builder.use("create_graph_edges"),
                                                        ),
                                                    ),
                                                    (
                                                        "some",
                                                        builder.match_of(
                                                            builder.use("other_diff"),
                                                            "other",
                                                            None,
                                                            (
                                                                "update",
                                                                library.call_method(
                                                                    builder.use("rooted_walker"),
                                                                    "skip",
                                                                    builder.use("create_graph_edges"),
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
                                                                                builder.use("create_graph_data"),
                                                                                builder.use("other_index"),
                                                                                library.some(
                                                                                    "diff",
                                                                                    library.variant(
                                                                                        "diff",
                                                                                        "create",
                                                                                        builder.use("back"),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                            library.call_method(
                                                                                builder.use("rooted_walker"),
                                                                                "skip",
                                                                                builder.use("create_graph_edges"),
                                                                            ),
                                                                        ),
                                                                    ),
                                                                    (
                                                                        "none",
                                                                        builder.sequence(
                                                                            library.list_set(
                                                                                builder.use("create_graph_data"),
                                                                                builder.use("other_index"),
                                                                                library.none("diff"),
                                                                            ),
                                                                            library.list_set(
                                                                                builder.use("create_coalesced"),
                                                                                builder.use("other_index"),
                                                                                builder.use("root_index"),
                                                                            ),
                                                                            library.call_method(
                                                                                builder.use("rooted_walker"),
                                                                                "enter",
                                                                                builder.use("create_graph_edges"),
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
            builder.let("operation_old", library.new_list("int")),
            builder.let("operation_new", library.new_list("int")),
            *zeros(library.length(builder.use("delete_graph_data")), "old_operation"),
            library.range_(
                library.length(builder.use("delete_graph_data")),
                "old_index",
                library.list_set(builder.use("old_operation"), builder.use("old_index"), library.int_(-1)),
            ),
            *zeros(library.length(builder.use("create_graph_keys")), "new_operation"),
            library.range_(
                library.length(builder.use("create_graph_keys")),
                "new_index",
                library.list_set(builder.use("new_operation"), builder.use("new_index"), library.int_(-1)),
            ),
            builder.let("delete_walk_edges", library.new_list(("list", "int"))),
            library.range_(
                library.length(builder.use("delete_graph_data")),
                "delete_index",
                library.push(builder.use("delete_walk_edges"), library.new_list("int")),
            ),
            library.each(
                builder.use("previous_nodes"),
                "entry",
                builder.let(
                    "entry_index",
                    lookup_int(builder.use("delete_graph_lookup"), builder.field(builder.use("entry"), "key")),
                ),
                library.each(
                    builder.field(builder.use("entry"), "deps"),
                    "dependency",
                    library.push(
                        library.get(builder.use("delete_walk_edges"), builder.use("entry_index")),
                        lookup_int(builder.use("delete_graph_lookup"), builder.use("dependency")),
                    ),
                ),
            ),
            builder.let("delete_order_walker", library.call("walker_whole", builder.use("delete_walk_edges"))),
            walk(
                builder.use("delete_order_walker"),
                [
                    library.call_method(builder.use("delete_order_walker"), "enter", builder.use("delete_walk_edges")),
                    library.if_(
                        library.is_some(library.get(builder.use("delete_graph_data"), builder.use("current"))),
                        library.list_set(
                            builder.use("old_operation"),
                            builder.use("current"),
                            library.length(builder.use("operation_old")),
                        ),
                        library.push(builder.use("operation_old"), builder.use("current")),
                        library.push(builder.use("operation_new"), library.int_(-1)),
                    ),
                ],
            ),
            builder.let("create_order_walker", library.call("walker_whole", builder.use("create_graph_edges"))),
            walk(
                builder.use("create_order_walker"),
                [
                    library.call_method(builder.use("create_order_walker"), "enter", builder.use("create_graph_edges")),
                    builder.match_of(
                        library.get(builder.use("create_graph_data"), builder.use("current")),
                        "diff",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.match_of(
                                builder.use("diff"),
                                "_",
                                None,
                                (
                                    "create",
                                    builder.sequence(
                                        library.list_set(
                                            builder.use("new_operation"),
                                            builder.use("current"),
                                            library.length(builder.use("operation_old")),
                                        ),
                                        library.push(builder.use("operation_old"), library.int_(-1)),
                                        library.push(builder.use("operation_new"), builder.use("current")),
                                    ),
                                ),
                                (
                                    "update",
                                    builder.sequence(
                                        builder.let(
                                            "old_index", library.get(builder.use("updated_old"), builder.use("current"))
                                        ),
                                        library.list_set(
                                            builder.use("old_operation"),
                                            builder.use("old_index"),
                                            library.length(builder.use("operation_old")),
                                        ),
                                        library.list_set(
                                            builder.use("new_operation"),
                                            builder.use("current"),
                                            library.length(builder.use("operation_old")),
                                        ),
                                        library.push(builder.use("operation_old"), builder.use("old_index")),
                                        library.push(builder.use("operation_new"), builder.use("current")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ],
            ),
            # absorbed nodes act through their roots' ops (BTreeMap order of the absorbed key)
            library.range_(
                library.length(builder.use("delete_graph_data")),
                "delete_index",
                library.if_(
                    library.not_(
                        library.equal(
                            library.get(builder.use("delete_coalesced"), builder.use("delete_index")), library.int_(-1)
                        )
                    ),
                    library.list_set(
                        builder.use("old_operation"),
                        builder.use("delete_index"),
                        library.get(
                            builder.use("old_operation"),
                            library.get(builder.use("delete_coalesced"), builder.use("delete_index")),
                        ),
                    ),
                ),
            ),
            library.range_(
                library.length(builder.use("create_graph_keys")),
                "create_index",
                library.if_(
                    library.not_(
                        library.equal(
                            library.get(builder.use("create_coalesced"), builder.use("create_index")), library.int_(-1)
                        )
                    ),
                    library.list_set(
                        builder.use("new_operation"),
                        builder.use("create_index"),
                        library.get(
                            builder.use("new_operation"),
                            library.get(builder.use("create_coalesced"), builder.use("create_index")),
                        ),
                    ),
                ),
            ),
            builder.let("operations", library.new_list("op")),
            library.range_(
                library.length(builder.use("operation_old")),
                "operation_index",
                builder.let("old_index", library.get(builder.use("operation_old"), builder.use("operation_index"))),
                builder.let("new_index", library.get(builder.use("operation_new"), builder.use("operation_index"))),
                library.if_else(
                    library.equal(builder.use("new_index"), library.int_(-1)),
                    [
                        library.push(
                            builder.use("operations"),
                            library.variant(
                                "op",
                                "delete",
                                library.unwrap(
                                    library.get(builder.use("delete_graph_data"), builder.use("old_index")),
                                    "deleted node consumed",
                                ),
                            ),
                        )
                    ],
                    [
                        builder.match_of(
                            library.unwrap(
                                library.get(builder.use("create_graph_data"), builder.use("new_index")),
                                "op node consumed",
                            ),
                            "diff",
                            None,
                            (
                                "create",
                                library.push(
                                    builder.use("operations"), library.variant("op", "create", builder.use("diff"))
                                ),
                            ),
                            (
                                "update",
                                library.push(
                                    builder.use("operations"),
                                    library.variant(
                                        "op",
                                        "update",
                                        library.make_record(
                                            "op_update",
                                            entry("new", builder.field(builder.use("diff"), "new")),
                                            entry("old", builder.field(builder.use("diff"), "old")),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ],
                ),
            ),
            builder.let("operation_count", library.length(builder.use("operations"))),
        ]
        # ordering edges between ops
        out += [
            builder.let("edges_from", library.new_list("int")),
            builder.let("edges_to", library.new_list("int")),
            library.range_(
                library.length(builder.use("previous_nodes")),
                "previous_index",
                builder.let(
                    "old_node_operation", library.get(builder.use("old_operation"), builder.use("previous_index"))
                ),
                library.if_(
                    library.and_(
                        library.not_(library.equal(builder.use("old_node_operation"), library.int_(-1))),
                        library.equal(
                            library.get(
                                builder.use("operation_new"),
                                library.if_value(
                                    library.equal(builder.use("old_node_operation"), library.int_(-1)),
                                    library.int_(0),
                                    builder.use("old_node_operation"),
                                ),
                            ),
                            library.int_(-1),
                        ),
                    ),
                    library.each(
                        builder.field(
                            library.get(builder.use("previous_nodes"), builder.use("previous_index")), "deps"
                        ),
                        "dependency",
                        builder.let(
                            "dependency_operation",
                            library.get(
                                builder.use("old_operation"),
                                lookup_int(builder.use("delete_graph_lookup"), builder.use("dependency")),
                            ),
                        ),
                        library.if_(
                            library.not_(library.equal(builder.use("dependency_operation"), library.int_(-1))),
                            library.push(builder.use("edges_from"), builder.use("old_node_operation")),
                            library.push(builder.use("edges_to"), builder.use("dependency_operation")),
                        ),
                    ),
                ),
            ),
            library.each(
                version,
                "entry",
                builder.let(
                    "entry_index",
                    lookup_int(builder.use("create_graph_lookup"), builder.field(builder.use("entry"), "key")),
                ),
                builder.let(
                    "new_node_operation", library.get(builder.use("new_operation"), builder.use("entry_index"))
                ),
                library.if_(
                    library.not_(library.equal(builder.use("new_node_operation"), library.int_(-1))),
                    library.each(
                        builder.field(builder.use("entry"), "deps"),
                        "dependency",
                        builder.let(
                            "dependency_operation",
                            library.get(
                                builder.use("new_operation"),
                                lookup_int(builder.use("create_graph_lookup"), builder.use("dependency")),
                            ),
                        ),
                        library.if_(
                            library.not_(library.equal(builder.use("dependency_operation"), library.int_(-1))),
                            library.push(builder.use("edges_from"), builder.use("dependency_operation")),
                            library.push(builder.use("edges_to"), builder.use("new_node_operation")),
                        ),
                    ),
                ),
            ),
            library.range_(
                library.length(builder.use("recreated_old")),
                "recreated_index",
                library.push(
                    builder.use("edges_from"),
                    library.get(
                        builder.use("old_operation"),
                        library.get(builder.use("recreated_old"), builder.use("recreated_index")),
                    ),
                ),
                library.push(
                    builder.use("edges_to"),
                    library.get(
                        builder.use("new_operation"),
                        library.get(builder.use("recreated_new"), builder.use("recreated_index")),
                    ),
                ),
            ),
        ]
        # names released by one op and acquired by another: release first
        out += [
            builder.let("released_names", library.new_list("str")),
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
                library.if_value(
                    library.equal(index, library.int_(-1)),
                    library.none("graph_entry"),
                    library.some(
                        "graph_entry",
                        library.get(
                            list_, library.if_value(library.equal(index, library.int_(-1)), library.int_(0), index)
                        ),
                    ),
                ),
                "named_entry",
                None,
                (
                    "some",
                    library.call(
                        "node_names",
                        builder.tuple(
                            builder.field(builder.use("named_entry"), "body"),
                            library.true() if old else library.false(),
                        ),
                    ),
                ),
                ("none", library.new_list("str")),
            )

        def has_name(list_, name):
            return _contains_string(library, list_, name)

        out += [
            library.range_(
                library.length(builder.use("operation_old")),
                "operation_index",
                builder.let(
                    "old_names",
                    names_of(
                        builder.use("previous_nodes"),
                        library.get(builder.use("operation_old"), builder.use("operation_index")),
                        True,
                    ),
                ),
                builder.let(
                    "new_names",
                    names_of(version, library.get(builder.use("operation_new"), builder.use("operation_index")), False),
                ),
                library.each(
                    builder.use("old_names"),
                    "name",
                    library.if_(
                        library.not_(has_name(builder.use("new_names"), builder.use("name"))),
                        note(
                            builder.use("released"),
                            builder.use("released_names"),
                            builder.use("name"),
                            builder.use("operation_index"),
                        ),
                    ),
                ),
                library.each(
                    builder.use("new_names"),
                    "name",
                    library.if_(
                        library.not_(has_name(builder.use("old_names"), builder.use("name"))),
                        note(builder.use("acquired"), None, builder.use("name"), builder.use("operation_index")),
                    ),
                ),
            ),
            library.range_(
                library.length(builder.use("delete_graph_data")),
                "delete_index",
                builder.let("root", library.get(builder.use("delete_coalesced"), builder.use("delete_index"))),
                library.if_(
                    library.not_(library.equal(builder.use("root"), library.int_(-1))),
                    builder.let("root_operation", library.get(builder.use("old_operation"), builder.use("root"))),
                    library.each(
                        library.call(
                            "node_names",
                            builder.tuple(
                                builder.field(
                                    library.get(builder.use("previous_nodes"), builder.use("delete_index")), "body"
                                ),
                                library.true(),
                            ),
                        ),
                        "name",
                        note(
                            builder.use("released"),
                            builder.use("released_names"),
                            builder.use("name"),
                            builder.use("root_operation"),
                        ),
                    ),
                ),
            ),
            library.range_(
                library.length(builder.use("create_graph_keys")),
                "create_index",
                builder.let("root", library.get(builder.use("create_coalesced"), builder.use("create_index"))),
                library.if_(
                    library.not_(library.equal(builder.use("root"), library.int_(-1))),
                    builder.let("root_operation", library.get(builder.use("new_operation"), builder.use("root"))),
                    library.each(
                        library.call(
                            "node_names",
                            builder.tuple(
                                builder.field(library.get(version, builder.use("create_index")), "body"),
                                library.false(),
                            ),
                        ),
                        "name",
                        note(builder.use("acquired"), None, builder.use("name"), builder.use("root_operation")),
                    ),
                ),
            ),
            library.each(
                builder.use("released_names"),
                "name",
                library.if_(
                    builder.call_method(builder.use("acquired"), "has", builder.use("name")),
                    library.each(
                        lookup(builder.use("acquired"), builder.use("name")),
                        "acquire_operation",
                        library.each(
                            lookup(builder.use("released"), builder.use("name")),
                            "release_operation",
                            library.push(builder.use("edges_from"), builder.use("release_operation")),
                            library.push(builder.use("edges_to"), builder.use("acquire_operation")),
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
                    "entry",
                    builder.let(
                        "entry_index",
                        lookup_int(builder.use("create_graph_lookup"), builder.field(builder.use("entry"), "key")),
                    ),
                    library.push(
                        builder.use("new_for_ordering"),
                        builder.tuple(
                            builder.field(builder.use("entry"), "body"),
                            library.get(builder.use("new_operation"), builder.use("entry_index")),
                        ),
                    ),
                ),
                library.each(
                    library.call(
                        "node_ordering", builder.tuple(builder.use("new_for_ordering"), builder.use("operations"))
                    ),
                    "ordering_edge",
                    library.push(builder.use("edges_from"), library.tuple_element(builder.use("ordering_edge"), 0)),
                    library.push(builder.use("edges_to"), library.tuple_element(builder.use("ordering_edge"), 1)),
                ),
            ]
        # strongly connected groups of ops, applied in dependency order (lowest first op first)
        out += [
            builder.let("adjacency", library.new_list(("list", "int"))),
            library.range_(
                builder.use("operation_count"),
                "operation_index",
                library.push(builder.use("adjacency"), library.new_list("int")),
            ),
            library.range_(
                library.length(builder.use("edges_from")),
                "edge_index",
                library.if_(
                    library.not_(
                        library.equal(
                            library.get(builder.use("edges_from"), builder.use("edge_index")),
                            library.get(builder.use("edges_to"), builder.use("edge_index")),
                        )
                    ),
                    library.push(
                        library.get(
                            builder.use("adjacency"), library.get(builder.use("edges_from"), builder.use("edge_index"))
                        ),
                        library.get(builder.use("edges_to"), builder.use("edge_index")),
                    ),
                ),
            ),
            builder.let("reach", library.new_list(("list", "bool"))),
            library.range_(
                builder.use("operation_count"),
                "start",
                builder.let("seen", library.new_list("bool")),
                library.range_(
                    builder.use("operation_count"), "seen_index", library.push(builder.use("seen"), library.false())
                ),
                builder.let("stack", library.call("int_stack_new")),
                library.call_method(builder.use("stack"), "push", builder.use("start")),
                builder.module_builder.labeled(
                    "reach_search",
                    builder.module_builder.loop(
                        builder.sequence(
                            library.if_(
                                library.equal(library.accessor(builder.use("stack"), "len"), library.int_(0)),
                                builder.module_builder.return_label("reach_search"),
                            ),
                            builder.let("operation", library.call_method(builder.use("stack"), "pop")),
                            library.each(
                                library.get(builder.use("adjacency"), builder.use("operation")),
                                "next_operation",
                                library.if_(
                                    library.not_(library.get(builder.use("seen"), builder.use("next_operation"))),
                                    library.list_set(
                                        builder.use("seen"), builder.use("next_operation"), library.true()
                                    ),
                                    library.call_method(builder.use("stack"), "push", builder.use("next_operation")),
                                ),
                            ),
                        )
                    ),
                ),
                library.push(builder.use("reach"), builder.use("seen")),
            ),
            *zeros(builder.use("operation_count"), "group_of"),
            library.range_(
                builder.use("operation_count"),
                "operation_index",
                library.list_set(builder.use("group_of"), builder.use("operation_index"), library.int_(-1)),
            ),
            builder.let("groups", library.new_list(("list", "int"))),
            library.range_(
                builder.use("operation_count"),
                "operation",
                library.if_(
                    library.equal(library.get(builder.use("group_of"), builder.use("operation")), library.int_(-1)),
                    builder.let("members", library.new_list("int")),
                    library.range_(
                        builder.use("operation_count"),
                        "other",
                        library.if_(
                            library.and_(
                                library.not_(library.less(builder.use("other"), builder.use("operation"))),
                                library.or_(
                                    library.equal(builder.use("other"), builder.use("operation")),
                                    library.and_(
                                        library.get(
                                            library.get(builder.use("reach"), builder.use("operation")),
                                            builder.use("other"),
                                        ),
                                        library.get(
                                            library.get(builder.use("reach"), builder.use("other")),
                                            builder.use("operation"),
                                        ),
                                    ),
                                ),
                            ),
                            library.push(builder.use("members"), builder.use("other")),
                        ),
                    ),
                    library.each(
                        builder.use("members"),
                        "member",
                        library.list_set(
                            builder.use("group_of"), builder.use("member"), library.length(builder.use("groups"))
                        ),
                    ),
                    library.push(builder.use("groups"), builder.use("members")),
                ),
            ),
            builder.let("group_count", library.length(builder.use("groups"))),
            builder.let("group_edges", library.new_list(("list", "int"))),
            library.range_(
                builder.use("group_count"),
                "group_index",
                library.push(builder.use("group_edges"), library.new_list("int")),
            ),
            *zeros(builder.use("group_count"), "group_dependencies"),
            library.range_(
                library.length(builder.use("edges_from")),
                "edge_index",
                builder.let(
                    "group_from",
                    library.get(
                        builder.use("group_of"), library.get(builder.use("edges_from"), builder.use("edge_index"))
                    ),
                ),
                builder.let(
                    "group_to",
                    library.get(
                        builder.use("group_of"), library.get(builder.use("edges_to"), builder.use("edge_index"))
                    ),
                ),
                library.if_(
                    library.and_(
                        library.not_(
                            library.equal(
                                library.get(builder.use("edges_from"), builder.use("edge_index")),
                                library.get(builder.use("edges_to"), builder.use("edge_index")),
                            )
                        ),
                        library.not_(library.equal(builder.use("group_from"), builder.use("group_to"))),
                        library.not_(
                            _contains_string(
                                library,
                                library.get(builder.use("group_edges"), builder.use("group_from")),
                                builder.use("group_to"),
                            )
                        ),
                    ),
                    library.push(
                        library.get(builder.use("group_edges"), builder.use("group_from")), builder.use("group_to")
                    ),
                    library.list_set(
                        builder.use("group_dependencies"),
                        builder.use("group_to"),
                        library.add(
                            library.get(builder.use("group_dependencies"), builder.use("group_to")), library.int_(1)
                        ),
                    ),
                ),
            ),
            builder.let("ready", library.new_list("bool")),
            library.range_(
                builder.use("group_count"),
                "group_index",
                library.push(
                    builder.use("ready"),
                    library.equal(
                        library.get(builder.use("group_dependencies"), builder.use("group_index")), library.int_(0)
                    ),
                ),
            ),
            builder.module_builder.labeled(
                "apply",
                builder.module_builder.loop(
                    builder.sequence(
                        library.cell("best", library.int_(-1)),
                        library.range_(
                            builder.use("group_count"),
                            "candidate",
                            library.if_(
                                library.and_(
                                    library.get(builder.use("ready"), builder.use("candidate")),
                                    library.or_(
                                        library.equal(library.cell_value("best"), library.int_(-1)),
                                        library.less(
                                            library.get(
                                                library.get(builder.use("groups"), builder.use("candidate")),
                                                library.int_(0),
                                            ),
                                            library.get(
                                                library.get(
                                                    builder.use("groups"),
                                                    library.if_value(
                                                        library.equal(library.cell_value("best"), library.int_(-1)),
                                                        library.int_(0),
                                                        library.cell_value("best"),
                                                    ),
                                                ),
                                                library.int_(0),
                                            ),
                                        ),
                                    ),
                                ),
                                library.cell_set("best", builder.use("candidate")),
                            ),
                        ),
                        library.if_(
                            library.equal(library.cell_value("best"), library.int_(-1)),
                            builder.module_builder.return_label("apply"),
                        ),
                        builder.let("group", library.cell_value("best")),
                        library.list_set(builder.use("ready"), builder.use("group"), library.false()),
                        builder.let("group_operations", library.new_list("op")),
                        library.each(
                            library.get(builder.use("groups"), builder.use("group")),
                            "group_operation",
                            library.push(
                                builder.use("group_operations"),
                                library.get(builder.use("operations"), builder.use("group_operation")),
                            ),
                        ),
                        library.call(
                            "node_apply", builder.tuple(library.argument_element(0), builder.use("group_operations"))
                        ),
                        library.each(
                            library.get(builder.use("group_edges"), builder.use("group")),
                            "next_group",
                            builder.let(
                                "count",
                                library.sub(
                                    library.get(builder.use("group_dependencies"), builder.use("next_group")),
                                    library.int_(1),
                                ),
                            ),
                            library.list_set(
                                builder.use("group_dependencies"), builder.use("next_group"), builder.use("count")
                            ),
                            library.if_(
                                library.equal(builder.use("count"), library.int_(0)),
                                library.list_set(builder.use("ready"), builder.use("next_group"), library.true()),
                            ),
                        ),
                    )
                ),
            ),
        ]
        return out

    library.function(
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
                library.if_(
                    library.not_(library.call_method(walker, "has")), builder.module_builder.return_label(label)
                ),
                builder.let(name, library.call_method(walker, "get")),
                *body_statements,
            )
        ),
    )


def _contains_string(library, list_, value):
    return contains(library, list_, lambda element: element, value)
