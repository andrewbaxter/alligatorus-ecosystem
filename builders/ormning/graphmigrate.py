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

from ..eco_mb import p
from .common import contains


def declare(L, ordering=False):
    """Records, unions and objects of the algorithm, then the `migrate_graph((ctx, prev, version))` function."""
    e = L.e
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
                [L.lset(L.inner("items"), L.inner("len"), e.v("arg"))],
                [L.push(L.inner("items"), e.v("arg"))],
            ),
            e.mb.set(L.inner("len"), L.add(L.inner("len"), L.int_(1))),
        ],
    )
    L.method(
        "istack",
        "pop",
        "()",
        "int",
        lambda: [
            e.mb.set(L.inner("len"), L.sub(L.inner("len"), L.int_(1))),
            L.ret(L.get(L.inner("items"), L.inner("len"))),
        ],
    )
    L.method("istack", "top", "()", "int", lambda: [L.ret(L.get(L.inner("items"), L.sub(L.inner("len"), L.int_(1))))])
    L.func(
        "istack_new",
        "()",
        "istack",
        lambda: [L.ret(L.new("istack", p("items", L.new_list("int")), p("len", L.int_(0))))],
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
            e.let("source", L.m(L.inner("stack"), "pop")),
            L.each(
                L.get(e.v("arg"), e.v("source")),
                "dest",
                e.let("c", L.sub(L.get(L.inner("dep_counts"), e.v("dest")), L.int_(1))),
                L.lset(L.inner("dep_counts"), e.v("dest"), e.v("c")),
                L.if_(L.eq(e.v("c"), L.int_(0)), L.m(L.inner("stack"), "push", e.v("dest"))),
            ),
        ],
    )
    L.method(
        "walker",
        "skip",
        ("list", ("list", "int")),
        None,
        lambda: [
            e.let("source", L.m(L.inner("stack"), "pop")),
            L.each(
                L.get(e.v("arg"), e.v("source")),
                "dest",
                L.lset(L.inner("dep_counts"), e.v("dest"), L.sub(L.get(L.inner("dep_counts"), e.v("dest")), L.int_(1))),
            ),
        ],
    )

    def zeros(n_expr, name):
        return [e.let(name, L.new_list("int")), L.range_(n_expr, name + "_i", L.push(e.v(name), L.int_(0)))]

    L.func(
        "walker_whole",
        ("list", ("list", "int")),
        "walker",
        lambda: [
            *zeros(L.len_(e.v("arg")), "counts"),
            L.each(
                e.v("arg"),
                "dests",
                L.each(
                    e.v("dests"),
                    "dest",
                    L.lset(e.v("counts"), e.v("dest"), L.add(L.get(e.v("counts"), e.v("dest")), L.int_(1))),
                ),
            ),
            e.let("stack", L.call("istack_new")),
            L.range_(
                L.len_(e.v("arg")),
                "n",
                L.if_(L.eq(L.get(e.v("counts"), e.v("n")), L.int_(0)), L.m(e.v("stack"), "push", e.v("n"))),
            ),
            L.ret(L.new("walker", p("dep_counts", e.v("counts")), p("stack", e.v("stack")))),
        ],
    )
    L.func(
        "walker_rooted",
        ("tup", ("list", ("list", "int")), "int"),
        "walker",
        lambda: [
            e.let("edges", L.a(0)),
            *zeros(L.len_(e.v("edges")), "counts"),
            *zeros(L.len_(e.v("edges")), "seen"),
            e.let("dfs", L.call("istack_new")),
            L.m(e.v("dfs"), "push", L.a(1)),
            e.mb.labeled(
                "dfsl",
                e.mb.loop(
                    e.seq(
                        L.if_(L.eq(L.g(e.v("dfs"), "len"), L.int_(0)), e.mb.return_label("dfsl")),
                        e.let("source", L.m(e.v("dfs"), "pop")),
                        L.if_(
                            L.eq(L.get(e.v("seen"), e.v("source")), L.int_(0)),
                            L.lset(e.v("seen"), e.v("source"), L.int_(1)),
                            L.each(
                                L.get(e.v("edges"), e.v("source")),
                                "dest",
                                L.m(e.v("dfs"), "push", e.v("dest")),
                                L.lset(e.v("counts"), e.v("dest"), L.add(L.get(e.v("counts"), e.v("dest")), L.int_(1))),
                            ),
                        ),
                    )
                ),
            ),
            e.let("stack", L.call("istack_new")),
            L.m(e.v("stack"), "push", L.a(1)),
            L.ret(L.new("walker", p("dep_counts", e.v("counts")), p("stack", e.v("stack")))),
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
        return e.call_m(map_, "get", key)

    def ilookup(map_, key):
        return e.mb.as_(e.call_m(map_, "get", key), e.mb.types_int())

    def body():
        prev = L.a(1)
        version = L.a(2)
        out = []
        # delete graph from the previous version
        out += [
            e.let("dg_data", L.new_list(opt_node())),
            e.let("dg_edges", L.new_list(("list", "int"))),
            e.let("dg_lookup", L.new_map("str", "int_box")),
            e.let("prev_nodes", L.new_list("gentry")),
            e.match_of(
                prev,
                "pv",
                None,
                (
                    "some",
                    e.seq(
                        L.each(
                            e.v("pv"),
                            "ent",
                            L.push(e.v("prev_nodes"), e.v("ent")),
                            e.call_m(
                                e.v("dg_lookup"),
                                "put",
                                e.tup(e.fld(e.v("ent"), "key"), e.mb.as_(L.len_(e.v("dg_data")), L.TL("int_box"))),
                            ),
                            L.push(e.v("dg_data"), L.some("node", L.call("node_clone", e.fld(e.v("ent"), "body")))),
                            L.push(e.v("dg_edges"), L.new_list("int")),
                        ),
                    ),
                ),
                ("none", e.seq()),
            ),
            L.each(
                e.v("prev_nodes"),
                "ent",
                e.let("gk", ilookup(e.v("dg_lookup"), e.fld(e.v("ent"), "key"))),
                L.each(
                    e.fld(e.v("ent"), "deps"),
                    "dep",
                    L.push(L.get(e.v("dg_edges"), ilookup(e.v("dg_lookup"), e.v("dep"))), e.v("gk")),
                ),
            ),
            e.let("has_prev", L.lt(L.int_(0), L.len_(e.v("prev_nodes")))),
        ]
        # create/update graph of the new version
        out += [
            e.let("cg_keys", L.new_list("str")),
            e.let("cg_data", L.new_list(opt_diff())),
            e.let("cg_edges", L.new_list(("list", "int"))),
            e.let("cg_lookup", L.new_map("str", "int_box")),
            L.each(
                version,
                "ent",
                e.call_m(
                    e.v("cg_lookup"),
                    "put",
                    e.tup(e.fld(e.v("ent"), "key"), e.mb.as_(L.len_(e.v("cg_keys")), L.TL("int_box"))),
                ),
                L.push(e.v("cg_keys"), e.fld(e.v("ent"), "key")),
                L.push(e.v("cg_data"), L.none("diff")),
                L.push(e.v("cg_edges"), L.new_list("int")),
            ),
            L.each(
                version,
                "ent",
                e.let("gk", ilookup(e.v("cg_lookup"), e.fld(e.v("ent"), "key"))),
                L.each(
                    e.fld(e.v("ent"), "deps"),
                    "dep",
                    L.push(L.get(e.v("cg_edges"), ilookup(e.v("cg_lookup"), e.v("dep"))), e.v("gk")),
                ),
            ),
            e.let("version_by_key", L.new_map("str", "gentry")),
            L.each(version, "ent", e.call_m(e.v("version_by_key"), "put", e.tup(e.fld(e.v("ent"), "key"), e.v("ent")))),
            e.let("prev_by_key", L.new_map("str", "gentry")),
            L.each(
                e.v("prev_nodes"),
                "ent",
                e.call_m(e.v("prev_by_key"), "put", e.tup(e.fld(e.v("ent"), "key"), e.v("ent"))),
            ),
        ]
        # compare: what each new node is
        out += [
            e.let("recreated_old", L.new_list("int")),
            e.let("recreated_new", L.new_list("int")),
            *zeros(L.len_(e.v("cg_keys")), "updated_old"),
            L.range_(L.len_(e.v("cg_keys")), "uo", L.lset(e.v("updated_old"), e.v("uo"), L.int_(-1))),
            e.let("created", L.new_map("str", "int_box")),
            e.let("w", L.call("walker_whole", e.v("cg_edges"))),
            walk(
                e.v("w"),
                [
                    L.m(e.v("w"), "enter", e.v("cg_edges")),
                    e.let("key", L.get(e.v("cg_keys"), e.v("k"))),
                    e.let("node", e.fld(lookup(e.v("version_by_key"), e.v("key")), "body")),
                    e.let(
                        "old_k",
                        e.match_of(
                            L.call("node_renamed_from", e.v("node")),
                            "rf",
                            None,
                            ("some", e.v("rf")),
                            ("none", e.v("key")),
                        ),
                    ),
                    L.cell("create_it", L.false()),
                    L.ifel(
                        e.call_m(e.v("prev_by_key"), "has", e.v("old_k")),
                        [
                            e.let("old_node", e.fld(lookup(e.v("prev_by_key"), e.v("old_k")), "body")),
                            e.let("dk", ilookup(e.v("dg_lookup"), e.v("old_k"))),
                            e.match_of(
                                L.call("node_compare", e.tup(e.v("node"), e.v("old_node"), e.v("created"))),
                                "_",
                                None,
                                ("do_nothing", L.lset(e.v("dg_data"), e.v("dk"), L.none("node"))),
                                (
                                    "update",
                                    e.seq(
                                        e.let(
                                            "old_data",
                                            L.unwrap(L.get(e.v("dg_data"), e.v("dk")), "update of a consumed node"),
                                        ),
                                        L.lset(e.v("dg_data"), e.v("dk"), L.none("node")),
                                        L.lset(
                                            e.v("cg_data"),
                                            e.v("k"),
                                            L.some(
                                                "diff",
                                                L.var(
                                                    "diff",
                                                    "update",
                                                    L.mk(
                                                        "diff_update",
                                                        p("old", e.v("old_data")),
                                                        p("new", L.call("node_clone", e.v("node"))),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        L.lset(e.v("updated_old"), e.v("k"), e.v("dk")),
                                    ),
                                ),
                                (
                                    "recreate",
                                    e.seq(
                                        e.mb.set(e.fld(e.v("create_it"), "v"), L.true()),
                                        L.push(e.v("recreated_old"), e.v("dk")),
                                        L.push(e.v("recreated_new"), e.v("k")),
                                    ),
                                ),
                            ),
                        ],
                        [e.mb.set(e.fld(e.v("create_it"), "v"), L.true())],
                    ),
                    L.if_(
                        e.fld(e.v("create_it"), "v"),
                        e.call_m(e.v("created"), "put", e.tup(e.v("key"), e.mb.as_(L.int_(1), L.TL("int_box")))),
                        L.lset(
                            e.v("cg_data"),
                            e.v("k"),
                            L.some("diff", L.var("diff", "create", L.call("node_clone", e.v("node")))),
                        ),
                    ),
                ],
            ),
        ]
        # coalesce deletes
        out += [
            *zeros(L.len_(e.v("dg_data")), "delete_coalesced"),
            L.range_(L.len_(e.v("dg_data")), "dc", L.lset(e.v("delete_coalesced"), e.v("dc"), L.int_(-1))),
            e.let("w2", L.call("walker_whole", e.v("dg_edges"))),
            walk(
                e.v("w2"),
                [
                    L.m(e.v("w2"), "enter", e.v("dg_edges")),
                    e.let("gk", e.v("k")),
                    e.match_of(
                        L.get(e.v("dg_data"), e.v("gk")),
                        "root0",
                        None,
                        ("none", e.seq()),
                        (
                            "some",
                            e.seq(
                                L.lset(e.v("dg_data"), e.v("gk"), L.none("node")),
                                e.let("root", e.v("root0")),
                                e.let("ci", L.call("walker_rooted", e.tup(e.v("dg_edges"), e.v("gk")))),
                                L.m(e.v("ci"), "enter", e.v("dg_edges")),
                                _walk_named(
                                    L,
                                    e.v("ci"),
                                    "ok",
                                    [
                                        e.match_of(
                                            L.get(e.v("dg_data"), e.v("ok")),
                                            "other",
                                            None,
                                            ("none", L.m(e.v("ci"), "enter", e.v("dg_edges"))),
                                            (
                                                "some",
                                                e.seq(
                                                    L.lset(e.v("dg_data"), e.v("ok"), L.none("node")),
                                                    e.match_of(
                                                        L.call(
                                                            "node_delete_coalesce", e.tup(e.v("root"), e.v("other"))
                                                        ),
                                                        "back",
                                                        None,
                                                        (
                                                            "some",
                                                            e.seq(
                                                                L.lset(
                                                                    e.v("dg_data"),
                                                                    e.v("ok"),
                                                                    L.some("node", e.v("back")),
                                                                ),
                                                                L.m(e.v("ci"), "skip", e.v("dg_edges")),
                                                            ),
                                                        ),
                                                        (
                                                            "none",
                                                            e.seq(
                                                                L.lset(e.v("delete_coalesced"), e.v("ok"), e.v("gk")),
                                                                L.m(e.v("ci"), "enter", e.v("dg_edges")),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        )
                                    ],
                                ),
                                L.lset(e.v("dg_data"), e.v("gk"), L.some("node", e.v("root"))),
                            ),
                        ),
                    ),
                ],
            ),
        ]
        # coalesce creates
        out += [
            *zeros(L.len_(e.v("cg_keys")), "create_coalesced"),
            L.range_(L.len_(e.v("cg_keys")), "cc", L.lset(e.v("create_coalesced"), e.v("cc"), L.int_(-1))),
            e.let("w3", L.call("walker_whole", e.v("cg_edges"))),
            walk(
                e.v("w3"),
                [
                    L.m(e.v("w3"), "enter", e.v("cg_edges")),
                    e.let("gk", e.v("k")),
                    e.match_of(
                        L.get(e.v("cg_data"), e.v("gk")),
                        "d0",
                        None,
                        ("none", e.seq()),
                        (
                            "some",
                            e.match_of(
                                e.v("d0"),
                                "root",
                                None,
                                ("update", e.seq()),
                                (
                                    "create",
                                    e.seq(
                                        e.let("ci", L.call("walker_rooted", e.tup(e.v("cg_edges"), e.v("gk")))),
                                        L.m(e.v("ci"), "enter", e.v("cg_edges")),
                                        _walk_named(
                                            L,
                                            e.v("ci"),
                                            "ok",
                                            [
                                                e.match_of(
                                                    L.get(e.v("cg_data"), e.v("ok")),
                                                    "od",
                                                    None,
                                                    ("none", L.m(e.v("ci"), "enter", e.v("cg_edges"))),
                                                    (
                                                        "some",
                                                        e.match_of(
                                                            e.v("od"),
                                                            "other",
                                                            None,
                                                            ("update", L.m(e.v("ci"), "skip", e.v("cg_edges"))),
                                                            (
                                                                "create",
                                                                e.match_of(
                                                                    L.call(
                                                                        "node_create_coalesce",
                                                                        e.tup(e.v("root"), e.v("other")),
                                                                    ),
                                                                    "back",
                                                                    None,
                                                                    (
                                                                        "some",
                                                                        e.seq(
                                                                            L.lset(
                                                                                e.v("cg_data"),
                                                                                e.v("ok"),
                                                                                L.some(
                                                                                    "diff",
                                                                                    L.var(
                                                                                        "diff", "create", e.v("back")
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                            L.m(e.v("ci"), "skip", e.v("cg_edges")),
                                                                        ),
                                                                    ),
                                                                    (
                                                                        "none",
                                                                        e.seq(
                                                                            L.lset(
                                                                                e.v("cg_data"),
                                                                                e.v("ok"),
                                                                                L.none("diff"),
                                                                            ),
                                                                            L.lset(
                                                                                e.v("create_coalesced"),
                                                                                e.v("ok"),
                                                                                e.v("gk"),
                                                                            ),
                                                                            L.m(e.v("ci"), "enter", e.v("cg_edges")),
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
            e.let("op_old", L.new_list("int")),
            e.let("op_new", L.new_list("int")),
            *zeros(L.len_(e.v("dg_data")), "old_op"),
            L.range_(L.len_(e.v("dg_data")), "oo", L.lset(e.v("old_op"), e.v("oo"), L.int_(-1))),
            *zeros(L.len_(e.v("cg_keys")), "new_op"),
            L.range_(L.len_(e.v("cg_keys")), "no", L.lset(e.v("new_op"), e.v("no"), L.int_(-1))),
            e.let("dw_edges", L.new_list(("list", "int"))),
            L.range_(L.len_(e.v("dg_data")), "dwi", L.push(e.v("dw_edges"), L.new_list("int"))),
            L.each(
                e.v("prev_nodes"),
                "ent",
                e.let("gk", ilookup(e.v("dg_lookup"), e.fld(e.v("ent"), "key"))),
                L.each(
                    e.fld(e.v("ent"), "deps"),
                    "dep",
                    L.push(L.get(e.v("dw_edges"), e.v("gk")), ilookup(e.v("dg_lookup"), e.v("dep"))),
                ),
            ),
            e.let("w4", L.call("walker_whole", e.v("dw_edges"))),
            walk(
                e.v("w4"),
                [
                    L.m(e.v("w4"), "enter", e.v("dw_edges")),
                    L.if_(
                        L.is_some(L.get(e.v("dg_data"), e.v("k"))),
                        L.lset(e.v("old_op"), e.v("k"), L.len_(e.v("op_old"))),
                        L.push(e.v("op_old"), e.v("k")),
                        L.push(e.v("op_new"), L.int_(-1)),
                    ),
                ],
            ),
            e.let("w5", L.call("walker_whole", e.v("cg_edges"))),
            walk(
                e.v("w5"),
                [
                    L.m(e.v("w5"), "enter", e.v("cg_edges")),
                    e.match_of(
                        L.get(e.v("cg_data"), e.v("k")),
                        "dd",
                        None,
                        ("none", e.seq()),
                        (
                            "some",
                            e.match_of(
                                e.v("dd"),
                                "_",
                                None,
                                (
                                    "create",
                                    e.seq(
                                        L.lset(e.v("new_op"), e.v("k"), L.len_(e.v("op_old"))),
                                        L.push(e.v("op_old"), L.int_(-1)),
                                        L.push(e.v("op_new"), e.v("k")),
                                    ),
                                ),
                                (
                                    "update",
                                    e.seq(
                                        e.let("ogk", L.get(e.v("updated_old"), e.v("k"))),
                                        L.lset(e.v("old_op"), e.v("ogk"), L.len_(e.v("op_old"))),
                                        L.lset(e.v("new_op"), e.v("k"), L.len_(e.v("op_old"))),
                                        L.push(e.v("op_old"), e.v("ogk")),
                                        L.push(e.v("op_new"), e.v("k")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ],
            ),
            # absorbed nodes act through their roots' ops (BTreeMap order of the absorbed key)
            L.range_(
                L.len_(e.v("dg_data")),
                "ab",
                L.if_(
                    L.not_(L.eq(L.get(e.v("delete_coalesced"), e.v("ab")), L.int_(-1))),
                    L.lset(e.v("old_op"), e.v("ab"), L.get(e.v("old_op"), L.get(e.v("delete_coalesced"), e.v("ab")))),
                ),
            ),
            L.range_(
                L.len_(e.v("cg_keys")),
                "ab2",
                L.if_(
                    L.not_(L.eq(L.get(e.v("create_coalesced"), e.v("ab2")), L.int_(-1))),
                    L.lset(e.v("new_op"), e.v("ab2"), L.get(e.v("new_op"), L.get(e.v("create_coalesced"), e.v("ab2")))),
                ),
            ),
            e.let("ops", L.new_list("op")),
            L.range_(
                L.len_(e.v("op_old")),
                "oi",
                e.let("o_old", L.get(e.v("op_old"), e.v("oi"))),
                e.let("o_new", L.get(e.v("op_new"), e.v("oi"))),
                L.ifel(
                    L.eq(e.v("o_new"), L.int_(-1)),
                    [
                        L.push(
                            e.v("ops"),
                            L.var(
                                "op", "delete", L.unwrap(L.get(e.v("dg_data"), e.v("o_old")), "deleted node consumed")
                            ),
                        )
                    ],
                    [
                        e.match_of(
                            L.unwrap(L.get(e.v("cg_data"), e.v("o_new")), "op node consumed"),
                            "dv",
                            None,
                            ("create", L.push(e.v("ops"), L.var("op", "create", e.v("dv")))),
                            (
                                "update",
                                L.push(
                                    e.v("ops"),
                                    L.var(
                                        "op",
                                        "update",
                                        L.mk(
                                            "op_update",
                                            p("new", e.fld(e.v("dv"), "new")),
                                            p("old", e.fld(e.v("dv"), "old")),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ],
                ),
            ),
            e.let("nops", L.len_(e.v("ops"))),
        ]
        # ordering edges between ops
        out += [
            e.let("ea", L.new_list("int")),
            e.let("eb", L.new_list("int")),
            L.range_(
                L.len_(e.v("prev_nodes")),
                "gk2",
                e.let("op2", L.get(e.v("old_op"), e.v("gk2"))),
                L.if_(
                    L.and_(
                        L.not_(L.eq(e.v("op2"), L.int_(-1))),
                        L.eq(
                            L.get(e.v("op_new"), L.cond(L.eq(e.v("op2"), L.int_(-1)), L.int_(0), e.v("op2"))),
                            L.int_(-1),
                        ),
                    ),
                    L.each(
                        e.fld(L.get(e.v("prev_nodes"), e.v("gk2")), "deps"),
                        "dep",
                        e.let("dep_op", L.get(e.v("old_op"), ilookup(e.v("dg_lookup"), e.v("dep")))),
                        L.if_(
                            L.not_(L.eq(e.v("dep_op"), L.int_(-1))),
                            L.push(e.v("ea"), e.v("op2")),
                            L.push(e.v("eb"), e.v("dep_op")),
                        ),
                    ),
                ),
            ),
            L.each(
                version,
                "ent",
                e.let("gk3", ilookup(e.v("cg_lookup"), e.fld(e.v("ent"), "key"))),
                e.let("op3", L.get(e.v("new_op"), e.v("gk3"))),
                L.if_(
                    L.not_(L.eq(e.v("op3"), L.int_(-1))),
                    L.each(
                        e.fld(e.v("ent"), "deps"),
                        "dep",
                        e.let("dep_op", L.get(e.v("new_op"), ilookup(e.v("cg_lookup"), e.v("dep")))),
                        L.if_(
                            L.not_(L.eq(e.v("dep_op"), L.int_(-1))),
                            L.push(e.v("ea"), e.v("dep_op")),
                            L.push(e.v("eb"), e.v("op3")),
                        ),
                    ),
                ),
            ),
            L.range_(
                L.len_(e.v("recreated_old")),
                "ri",
                L.push(e.v("ea"), L.get(e.v("old_op"), L.get(e.v("recreated_old"), e.v("ri")))),
                L.push(e.v("eb"), L.get(e.v("new_op"), L.get(e.v("recreated_new"), e.v("ri")))),
            ),
        ]
        # names released by one op and acquired by another: release first
        out += [
            e.let("rel_names", L.new_list("str")),
            e.let("released", L.new_map("str", ("list", "int"))),
            e.let("acquired", L.new_map("str", ("list", "int"))),
        ]

        def note(map_, name_list, name, op):
            return e.seq(
                L.if_(
                    L.not_(e.call_m(map_, "has", name)),
                    e.call_m(map_, "put", e.tup(name, L.new_list("int"))),
                    *([L.push(name_list, name)] if name_list is not None else []),
                ),
                L.push(lookup(map_, name), op),
            )

        def names_of(list_, idx, old):
            return e.match_of(
                L.cond(
                    L.eq(idx, L.int_(-1)),
                    L.none("gentry"),
                    L.some("gentry", L.get(list_, L.cond(L.eq(idx, L.int_(-1)), L.int_(0), idx))),
                ),
                "nn",
                None,
                ("some", L.call("node_names", e.tup(e.fld(e.v("nn"), "body"), L.true() if old else L.false()))),
                ("none", L.new_list("str")),
            )

        def has_name(list_, name):
            return _contains_str(L, list_, name)

        out += [
            L.range_(
                L.len_(e.v("op_old")),
                "on",
                e.let("old_names", names_of(e.v("prev_nodes"), L.get(e.v("op_old"), e.v("on")), True)),
                e.let("new_names", names_of(version, L.get(e.v("op_new"), e.v("on")), False)),
                L.each(
                    e.v("old_names"),
                    "nm",
                    L.if_(
                        L.not_(has_name(e.v("new_names"), e.v("nm"))),
                        note(e.v("released"), e.v("rel_names"), e.v("nm"), e.v("on")),
                    ),
                ),
                L.each(
                    e.v("new_names"),
                    "nm",
                    L.if_(
                        L.not_(has_name(e.v("old_names"), e.v("nm"))), note(e.v("acquired"), None, e.v("nm"), e.v("on"))
                    ),
                ),
            ),
            L.range_(
                L.len_(e.v("dg_data")),
                "dci",
                e.let("root", L.get(e.v("delete_coalesced"), e.v("dci"))),
                L.if_(
                    L.not_(L.eq(e.v("root"), L.int_(-1))),
                    e.let("rop", L.get(e.v("old_op"), e.v("root"))),
                    L.each(
                        L.call("node_names", e.tup(e.fld(L.get(e.v("prev_nodes"), e.v("dci")), "body"), L.true())),
                        "nm",
                        note(e.v("released"), e.v("rel_names"), e.v("nm"), e.v("rop")),
                    ),
                ),
            ),
            L.range_(
                L.len_(e.v("cg_keys")),
                "cci",
                e.let("root", L.get(e.v("create_coalesced"), e.v("cci"))),
                L.if_(
                    L.not_(L.eq(e.v("root"), L.int_(-1))),
                    e.let("rop", L.get(e.v("new_op"), e.v("root"))),
                    L.each(
                        L.call("node_names", e.tup(e.fld(L.get(version, e.v("cci")), "body"), L.false())),
                        "nm",
                        note(e.v("acquired"), None, e.v("nm"), e.v("rop")),
                    ),
                ),
            ),
            L.each(
                e.v("rel_names"),
                "nm",
                L.if_(
                    e.call_m(e.v("acquired"), "has", e.v("nm")),
                    L.each(
                        lookup(e.v("acquired"), e.v("nm")),
                        "aop",
                        L.each(
                            lookup(e.v("released"), e.v("nm")),
                            "rop",
                            L.push(e.v("ea"), e.v("rop")),
                            L.push(e.v("eb"), e.v("aop")),
                        ),
                    ),
                ),
            ),
        ]
        if ordering:
            out += [
                e.let("new_for_ordering", L.new_list(("tup", "node", "int"))),
                L.each(
                    version,
                    "ent",
                    e.let("gk4", ilookup(e.v("cg_lookup"), e.fld(e.v("ent"), "key"))),
                    L.push(e.v("new_for_ordering"), e.tup(e.fld(e.v("ent"), "body"), L.get(e.v("new_op"), e.v("gk4")))),
                ),
                L.each(
                    L.call("node_ordering", e.tup(e.v("new_for_ordering"), e.v("ops"))),
                    "oe",
                    L.push(e.v("ea"), L.at(e.v("oe"), 0)),
                    L.push(e.v("eb"), L.at(e.v("oe"), 1)),
                ),
            ]
        # strongly connected groups of ops, applied in dependency order (lowest first op first)
        out += [
            e.let("adj", L.new_list(("list", "int"))),
            L.range_(e.v("nops"), "ai", L.push(e.v("adj"), L.new_list("int"))),
            L.range_(
                L.len_(e.v("ea")),
                "ei",
                L.if_(
                    L.not_(L.eq(L.get(e.v("ea"), e.v("ei")), L.get(e.v("eb"), e.v("ei")))),
                    L.push(L.get(e.v("adj"), L.get(e.v("ea"), e.v("ei"))), L.get(e.v("eb"), e.v("ei"))),
                ),
            ),
            e.let("reach", L.new_list(("list", "bool"))),
            L.range_(
                e.v("nops"),
                "start",
                e.let("seen", L.new_list("bool")),
                L.range_(e.v("nops"), "si", L.push(e.v("seen"), L.false())),
                e.let("st", L.call("istack_new")),
                L.m(e.v("st"), "push", e.v("start")),
                e.mb.labeled(
                    "rl",
                    e.mb.loop(
                        e.seq(
                            L.if_(L.eq(L.g(e.v("st"), "len"), L.int_(0)), e.mb.return_label("rl")),
                            e.let("op4", L.m(e.v("st"), "pop")),
                            L.each(
                                L.get(e.v("adj"), e.v("op4")),
                                "nx",
                                L.if_(
                                    L.not_(L.get(e.v("seen"), e.v("nx"))),
                                    L.lset(e.v("seen"), e.v("nx"), L.true()),
                                    L.m(e.v("st"), "push", e.v("nx")),
                                ),
                            ),
                        )
                    ),
                ),
                L.push(e.v("reach"), e.v("seen")),
            ),
            *zeros(e.v("nops"), "group_of"),
            L.range_(e.v("nops"), "gi", L.lset(e.v("group_of"), e.v("gi"), L.int_(-1))),
            e.let("groups", L.new_list(("list", "int"))),
            L.range_(
                e.v("nops"),
                "op5",
                L.if_(
                    L.eq(L.get(e.v("group_of"), e.v("op5")), L.int_(-1)),
                    e.let("members", L.new_list("int")),
                    L.range_(
                        e.v("nops"),
                        "other",
                        L.if_(
                            L.and_(
                                L.not_(L.lt(e.v("other"), e.v("op5"))),
                                L.or_(
                                    L.eq(e.v("other"), e.v("op5")),
                                    L.and_(
                                        L.get(L.get(e.v("reach"), e.v("op5")), e.v("other")),
                                        L.get(L.get(e.v("reach"), e.v("other")), e.v("op5")),
                                    ),
                                ),
                            ),
                            L.push(e.v("members"), e.v("other")),
                        ),
                    ),
                    L.each(e.v("members"), "mem", L.lset(e.v("group_of"), e.v("mem"), L.len_(e.v("groups")))),
                    L.push(e.v("groups"), e.v("members")),
                ),
            ),
            e.let("ngroups", L.len_(e.v("groups"))),
            e.let("group_edges", L.new_list(("list", "int"))),
            L.range_(e.v("ngroups"), "ge", L.push(e.v("group_edges"), L.new_list("int"))),
            *zeros(e.v("ngroups"), "group_deps"),
            L.range_(
                L.len_(e.v("ea")),
                "ei2",
                e.let("ga", L.get(e.v("group_of"), L.get(e.v("ea"), e.v("ei2")))),
                e.let("gb", L.get(e.v("group_of"), L.get(e.v("eb"), e.v("ei2")))),
                L.if_(
                    L.and_(
                        L.not_(L.eq(L.get(e.v("ea"), e.v("ei2")), L.get(e.v("eb"), e.v("ei2")))),
                        L.not_(L.eq(e.v("ga"), e.v("gb"))),
                        L.not_(_contains_str(L, L.get(e.v("group_edges"), e.v("ga")), e.v("gb"))),
                    ),
                    L.push(L.get(e.v("group_edges"), e.v("ga")), e.v("gb")),
                    L.lset(e.v("group_deps"), e.v("gb"), L.add(L.get(e.v("group_deps"), e.v("gb")), L.int_(1))),
                ),
            ),
            e.let("ready", L.new_list("bool")),
            L.range_(e.v("ngroups"), "rg", L.push(e.v("ready"), L.eq(L.get(e.v("group_deps"), e.v("rg")), L.int_(0)))),
            e.mb.labeled(
                "apply",
                e.mb.loop(
                    e.seq(
                        L.cell("best", L.int_(-1)),
                        L.range_(
                            e.v("ngroups"),
                            "cand",
                            L.if_(
                                L.and_(
                                    L.get(e.v("ready"), e.v("cand")),
                                    L.or_(
                                        L.eq(L.cv("best"), L.int_(-1)),
                                        L.lt(
                                            L.get(L.get(e.v("groups"), e.v("cand")), L.int_(0)),
                                            L.get(
                                                L.get(
                                                    e.v("groups"),
                                                    L.cond(L.eq(L.cv("best"), L.int_(-1)), L.int_(0), L.cv("best")),
                                                ),
                                                L.int_(0),
                                            ),
                                        ),
                                    ),
                                ),
                                L.cset("best", e.v("cand")),
                            ),
                        ),
                        L.if_(L.eq(L.cv("best"), L.int_(-1)), e.mb.return_label("apply")),
                        e.let("grp", L.cv("best")),
                        L.lset(e.v("ready"), e.v("grp"), L.false()),
                        e.let("group_ops", L.new_list("op")),
                        L.each(
                            L.get(e.v("groups"), e.v("grp")),
                            "gop",
                            L.push(e.v("group_ops"), L.get(e.v("ops"), e.v("gop"))),
                        ),
                        L.call("node_apply", e.tup(L.a(0), e.v("group_ops"))),
                        L.each(
                            L.get(e.v("group_edges"), e.v("grp")),
                            "nxg",
                            e.let("cnt", L.sub(L.get(e.v("group_deps"), e.v("nxg")), L.int_(1))),
                            L.lset(e.v("group_deps"), e.v("nxg"), e.v("cnt")),
                            L.if_(L.eq(e.v("cnt"), L.int_(0)), L.lset(e.v("ready"), e.v("nxg"), L.true())),
                        ),
                    )
                ),
            ),
        ]
        return out

    L.func("migrate_graph", ("tup", "migrate_ctx", ("opt", ("list", "gentry")), ("list", "gentry")), None, body)


def _walk_named(L, w, name, body_stmts):
    e = L.e
    lbl = L.label("walk")
    return e.mb.labeled(
        lbl,
        e.mb.loop(e.seq(L.if_(L.not_(L.m(w, "has")), e.mb.return_label(lbl)), e.let(name, L.m(w, "get")), *body_stmts)),
    )


def _contains_str(L, list_, value):
    return contains(L, list_, lambda x: x, value)
