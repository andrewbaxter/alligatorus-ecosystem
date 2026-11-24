"""editor-state.atz: an editor's document, kept in the ide's undo history (llvm target; dependencies; the ecosystem's
records, vecs, maps and editor-types.atz's `str` and `bytes`).

The document is one JSON object of sections, each an object of entries keyed by an entry id (a positive i32 as
text), each entry any JSON value: `{"<section>": {"<id>": <entry>, ...}, ...}`. Each component of an editor owns a
section (registered with the key the editor gives it) and keeps its entries as JSON text in the store; the store is
the one truth, and a component rebuilds what it shows from the entries that changed.

The store is shared state (component.shared_record: an owned record of its fields in a cell, shared by reference
count; `store_type` an owner, `store_shared_ref` a borrow of one; every operation takes a `store_shared_ref` and holds
the store's reader or writer for the call, so an operation never runs inside another): `store_new()` makes one (owned)
and `store_share(store)` another owner of the same store (a component keeps one: the store lives while any owner does,
so no drop order is relied on); it owns its sections, entries, changes and texts, freed when the last owner drops. A
section holds its entries in an idmap from id to text (idmap-llvm.atz, which owns the texts and keeps the ids in
ascending order, the iteration order), the changed ids (sorted) and an index from id to its change since the last commit
(`pending`). `store_section(store, key)` registers a section (a constant `str` key) and is its handle (`section_type`:
handle-llvm.atz over its `usize` index, which nothing but `store_section` makes). `store_put(store, section, id, text)`
sets entry `id` to the bytes of the `bytes` buffer `text` (copied) and `store_delete(store, section, id)` removes it;
`store_get(store, section, id)` is `some` of a copy of the entry's text (owned `bytes`) or `none`. `store_count(store,
section)` (a `usize`), `store_id_at(store, section, i)` and `store_text_at(store, section, i)` (a copy; `i` a `usize`
position) walk a section's entries in id order, and `store_next_id(store,
section)` is one past its largest id (1 for an empty section).

Every put and delete since the last commit is one change of the document: `store_commit(store)` serializes the document
and an undo level holding each changed entry before and after (`[["<section>", <id>, <before or null>, <after or
null>], ...]`), and is true when there was anything to commit (the editor then hands `store_level_text(store)` to
`doc_edit`; `store_document(store)` is the serialized document, both copies). `store_level(store, text, redo)` applies a
level handed back by undo (the `before`s) or redo (the `after`s), and `store_load(store, text)` replaces everything with
a document's text (empty text: an empty document; `text` a borrowed `bytes`, both); both re-serialize the document.
Sections in a document that no component registered are kept as they are.

Every entry that a put, delete, level or load touches is listed as changed in its section until the component
takes the list: `store_changed_count(store, section)` (a `usize`), `store_changed_at(store, section, i)` (`i` a `usize`
position; an id, ascending; the entry may be gone),
`store_changed_clear(store, section)`."""

from .component import imports, map_, record, trap, import_names, vec
from ..source_builder import entry
from . import component, editor_json, editor_types
from .editor_json import next_event
from ..llvm.kit import library

FILE = "editor-state.atz"

# The exported operations over the store (StateKit: each defined as `<op>_inner` over the record).
LOCKED = [
    "store_section",
    "store_put",
    "store_delete",
    "store_count",
    "store_id_at",
    "store_next_id",
    "store_commit",
    "store_level",
    "store_load",
    "store_changed_count",
    "store_changed_at",
    "store_changed_clear",
]
# The store's fields.
STORE_FIELDS = [
    ("sections", "sections_type"),
    ("changes", "changes_type"),
    ("document", "bytes_type"),
    ("level", "bytes_type"),
    ("extra", "extras_type"),
]

TYPE_EXPORTS = ["store_type", "store_shared_ref", "section_type"]
EXPORTS = [
    "store_new",
    "store_share",
    "store_section",
    "store_put",
    "store_delete",
    "store_get",
    "store_count",
    "store_id_at",
    "store_text_at",
    "store_next_id",
    "store_commit",
    "store_level",
    "store_load",
    "store_document",
    "store_level_text",
    "store_changed_count",
    "store_changed_at",
    "store_changed_clear",
]


def module(builder):
    kit = component.StateKit(builder, "store", LOCKED)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("map", "map-llvm.atz"),
        ("idmap", "idmap-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("handle", "handle-llvm.atz"),
        ("shared", "shared-llvm.atz"),
        ("cell", "cell-llvm.atz"),
        ("types", editor_types.FILE),
        ("json", editor_json.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    # a section's handle: its index (a `usize`) viewed as its own type (only `store_section` makes one)
    statements.append(
        builder.let(
            "section_handle_definition",
            builder.call(builder.field(builder.use("handle"), "type"), builder.use("type_usize")),
        )
    )
    for part in ["type", "of", "raw"]:
        statements.append(
            builder.let(
                "section_" + part,
                builder.field(builder.use("section_handle_definition"), "type" if part == "type" else part),
            )
        )
    statements.append(
        builder.let(
            "option_section_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("section_type")),
        )
    )
    for part, field in [("type", "type"), ("some", "some"), ("none", "none")]:
        statements.append(
            builder.let("option_section_" + part, builder.field(builder.use("option_section_definition"), field))
        )
    # an entry's text in a change, none when the entry is absent on that side
    statements.append(
        builder.let(
            "option_bytes_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("bytes_type")),
        )
    )
    for part, field in [("type", "type"), ("some", "some"), ("none", "none")]:
        statements.append(
            builder.let("option_bytes_" + part, builder.field(builder.use("option_bytes_definition"), field))
        )
    record(
        builder,
        statements,
        "change",
        [
            ("section", "section_type"),
            ("id", "type_i32"),
            ("before", "option_bytes_type"),
            ("after", "option_bytes_type"),
        ],
    )
    record(builder, statements, "extra", [("key", "bytes_type"), ("value", "bytes_type")])
    statements.append(
        builder.let(
            "option_string_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("string_type")),
        )
    )
    for field_name in ["type", "some", "none"]:
        statements.append(
            builder.let(
                "option_string_" + field_name,
                builder.field(builder.use("option_string_definition"), "type" if field_name == "type" else field_name),
            )
        )
    vec(builder, statements, "entries", "bytes_type", library="idmap")
    vec(builder, statements, "changes", "change_type")
    vec(builder, statements, "extras", "extra_type")
    # an entry id to the index of its change
    map_(builder, statements, "pending", "type_i32", "type_usize")
    record(
        builder,
        statements,
        "section_record",
        [
            ("key", "bytes_type"),
            ("entries", "entries_type"),
            ("changed", "integers_type"),
            ("pending", "pending_type"),
        ],
    )
    vec(builder, statements, "sections", "section_record_type")
    # The store: an owned record of its fields in a cell, shared (component.shared_record); the operations below
    # are over the record (`<op>_inner`), the exported ones over a borrow of an owner, holding the store's guard
    component.shared_record(builder, statements, "store", STORE_FIELDS)
    kit.text(statements, "store_null", "null")
    binding = builder.use

    def json_call(function, *arguments):
        return kit.library_call("json", function, *arguments)

    def types_call(function, *arguments):
        return kit.library_call("types", function, *arguments)

    def store_field(name):
        return builder.field(binding("store"), name)

    def section_at(i):
        """Section `i` (an index) of the store (a borrow of the record)."""
        return kit.call_method(store_field("sections"), "at", i)

    def section_of_handle(handle):
        """The section of the handle `handle`."""
        return section_at(kit.call("section_raw", handle))

    def entries_of(handle, kind="ref"):
        """Statements binding `entry_map` to section `handle`'s entries map (a shared borrow, or `mut`)."""
        return [
            builder.let("entry_map", getattr(kit, kind)(builder.field(section_of_handle(handle), "entries"), "entries"))
        ]

    def new_bytes():
        return kit.call("bytes_new", builder.tuple())

    def bytes_copy(name, text):
        """Statements binding `name` to a new owned buffer holding the bytes of the `str` `text`."""
        return [builder.let(name, new_bytes()), kit.call_method(binding(name), "extend", text)]

    def with_text(entry_map, id_, run):
        """A statement running `run(text)` with `text` the text of entry `id_` in the map `entry_map` as a `str` (an
        entry the order lists is in the map: a missing one traps). The arms are statements: a handle value merged
        through a match comes out as its representation."""
        return builder.match_of(
            kit.call_method(entry_map, "get", id_),
            "payload",
            None,
            entry("some", run(kit.bytes_string(kit.at(binding("payload"), 0)))),
            entry("none", trap(builder)),
        )

    def with_entry(entry_map, id_, run):
        """A statement running `run(entry_bytes)` with `entry_bytes` the `bytes` of entry `id_` in the map `entry_map`
        (its place there; a missing entry traps)."""
        return builder.match_of(
            kit.call_method(entry_map, "get", id_),
            "payload",
            None,
            entry("some", run(kit.at(binding("payload"), 0))),
            entry("none", trap(builder)),
        )

    def section_count():
        return builder.field(store_field("sections"), "len")

    kit.dependency(
        statements,
        "store_new",
        [],
        [],
        "store_type",
        builder.sequence(
            builder.let("sections", kit.call("sections_new", builder.tuple())),
            builder.let("changes", kit.call("changes_new", builder.tuple())),
            builder.let("document", new_bytes()),
            builder.let("level", new_bytes()),
            builder.let("extra", kit.call("extras_new", builder.tuple())),
            builder.return_(
                component.shared_new(
                    builder,
                    kit,
                    "store",
                    [
                        (field_name, kit.call_method(binding(field_name), "move", builder.tuple()))
                        for field_name, _ in STORE_FIELDS
                    ],
                )
            ),
        ),
    )
    kit.dependency(
        statements,
        "store_share",
        ["store"],
        ["store_shared_ref"],
        "store_type",
        builder.return_(builder.call(kit.lower_use("store_clone"), binding("store"))),
    )
    kit.dependency(
        statements,
        "store_section",
        ["store", "key"],
        ["store_mut", "string_type"],
        "section_type",
        builder.sequence(
            builder.let("i", section_count()),
            builder.let("entries", kit.call("entries_new", builder.tuple())),
            builder.let("changed", kit.call("integers_new", builder.tuple())),
            builder.let("pending", kit.call("pending_new", builder.tuple())),
            # the section keeps its own copy of the key: the caller's text may not outlive the store
            builder.let("key_bytes", kit.call("bytes_new", builder.tuple())),
            kit.call_method(binding("key_bytes"), "extend", binding("key")),
            kit.call_method(
                store_field("sections"),
                "push",
                kit.call(
                    "section_record_make",
                    builder.record(
                        entry("key", kit.call_method(binding("key_bytes"), "move", builder.tuple())),
                        entry("entries", kit.call_method(binding("entries"), "move", builder.tuple())),
                        entry("changed", kit.call_method(binding("changed"), "move", builder.tuple())),
                        entry("pending", kit.call_method(binding("pending"), "move", builder.tuple())),
                    ),
                ),
            ),
            builder.return_(kit.call("section_of", binding("i"))),
        ),
    )

    def key_of(section_view):
        return kit.bytes_string(builder.field(section_view, "key"))

    # The index of entry `id` in the section's order (ids ascending), none when missing.
    kit.dependency(
        statements,
        "store_find",
        ["store", "section", "id"],
        ["store_ref", "section_type", "type_i32"],
        "option_usize_type",
        builder.sequence(
            *entries_of(binding("section")),
            builder.return_(kit.call_method(binding("entry_map"), "index_of", binding("id"))),
        ),
    )
    kit.dependency(
        statements,
        "store_mark",
        ["store", "section", "id"],
        ["store_mut", "section_type", "type_i32"],
        "type_void",
        builder.sequence(
            builder.let(
                "changed_ids", kit.mut(builder.field(section_of_handle(binding("section")), "changed"), "integers")
            ),
            types_call("integers_add", binding("changed_ids"), binding("id")),
        ),
    )
    # Sets entry `id` to `text` (a buffer the store takes); marks it changed.
    kit.dependency(
        statements,
        "store_set_raw",
        ["store", "section", "id", "text"],
        ["store_mut", "section_type", "type_i32", "bytes_type"],
        "type_void",
        builder.sequence(
            kit.call("store_mark", binding("store"), binding("section"), binding("id")),
            *entries_of(binding("section"), "mut"),
            kit.call_method(
                binding("entry_map"),
                "put",
                builder.tuple(binding("id"), kit.call_method(binding("text"), "move", builder.tuple())),
            ),
        ),
    )
    # Removes entry `id` (nothing for a missing one); marks it changed.
    kit.dependency(
        statements,
        "store_remove_raw",
        ["store", "section", "id"],
        ["store_mut", "section_type", "type_i32"],
        "type_void",
        builder.sequence(
            kit.call("store_mark", binding("store"), binding("section"), binding("id")),
            *entries_of(binding("section"), "mut"),
            builder.sequence(builder.let("gone", kit.call_method(binding("entry_map"), "remove", binding("id")))),
        ),
    )
    kit.dependency(
        statements,
        "store_get_inner",
        ["store", "section", "id"],
        ["store_ref", "section_type", "type_i32"],
        "option_string_type",
        builder.sequence(
            *entries_of(binding("section")),
            builder.match_of(
                kit.call_method(binding("entry_map"), "get", binding("id")),
                "payload",
                None,
                entry(
                    "some",
                    kit.return_(kit.call("option_string_some", kit.bytes_string(kit.at(binding("payload"), 0)))),
                ),
                entry("none", kit.return_(kit.call("option_string_none", builder.tuple()))),
            ),
        ),
    )
    kit.dependency(
        statements,
        "store_changes_clear",
        ["store"],
        ["store_mut"],
        "type_void",
        builder.sequence(
            kit.for_(
                "section_index",
                kit.number(0, "type_usize"),
                section_count(),
                "section_loop",
                kit.call_method(
                    builder.field(section_at(binding("section_index")), "pending"), "clear", builder.tuple()
                ),
            ),
            kit.call_method(store_field("changes"), "clear", builder.tuple()),
        ),
    )

    def change_recorded(after_text, apply):
        """Statements recording a change of entry `id` (its text before the first change since the last commit, and
        after: `after_text`, a `str` or none), then applying it (`apply`)."""
        return [
            builder.let("found", kit.call("option_usize_none")),
            # each borrow of the store is held in its own block, so the calls on `store` between them see no live borrow
            builder.sequence(
                builder.let(
                    "pending", kit.ref(builder.field(section_of_handle(binding("section")), "pending"), "pending")
                ),
                builder.match_of(
                    kit.call_method(binding("pending"), "get", binding("id")),
                    "payload",
                    None,
                    entry(
                        "some",
                        builder.module_builder.set(
                            binding("found"),
                            kit.call("option_usize_some", kit.at(binding("payload"), 0)),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            builder.let("at", kit.number(0, "type_usize")),
            builder.match_of(
                binding("found"),
                "found_index",
                None,
                entry("some", builder.module_builder.set(binding("at"), binding("found_index"))),
                entry(
                    "none",
                    builder.sequence(
                        # The text before the first change (none when the entry is new) goes into the new change
                        # record.
                        builder.let("old", kit.call("option_bytes_none")),
                        builder.match_of(
                            kit.call("store_get_inner", binding("store"), binding("section"), binding("id")),
                            "before_text",
                            None,
                            entry(
                                "some",
                                builder.sequence(
                                    *bytes_copy("before_bytes", binding("before_text")),
                                    builder.module_builder.set(
                                        binding("old"),
                                        kit.call(
                                            "option_bytes_some",
                                            kit.call_method(binding("before_bytes"), "move", builder.tuple()),
                                        ),
                                    ),
                                ),
                            ),
                            entry("none", builder.sequence()),
                        ),
                        builder.sequence(
                            builder.let("change_list", kit.mut(store_field("changes"), "changes")),
                            kit.call_method(
                                binding("change_list"),
                                "push",
                                kit.call(
                                    "change_make",
                                    builder.record(
                                        entry("section", binding("section")),
                                        entry("id", binding("id")),
                                        entry("before", binding("old")),
                                        entry("after", kit.call("option_bytes_none")),
                                    ),
                                ),
                            ),
                            builder.module_builder.set(
                                binding("at"),
                                kit.subtract(builder.field(binding("change_list"), "len"), builder.number(1)),
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "pending",
                                kit.mut(builder.field(section_of_handle(binding("section")), "pending"), "pending"),
                            ),
                            kit.call_method(binding("pending"), "put", builder.tuple(binding("id"), binding("at"))),
                        ),
                    ),
                ),
            ),
            builder.sequence(
                builder.let("change_list", kit.mut(store_field("changes"), "changes")),
                builder.let(
                    "current_change", kit.mut(kit.call_method(binding("change_list"), "at", binding("at")), "change")
                ),
                *(
                    [
                        *bytes_copy("after_bytes", after_text),
                        kit.set(
                            builder.field(binding("current_change"), "after"),
                            kit.call(
                                "option_bytes_some", kit.call_method(binding("after_bytes"), "move", builder.tuple())
                            ),
                        ),
                    ]
                    if after_text is not None
                    else [kit.set(builder.field(binding("current_change"), "after"), kit.call("option_bytes_none"))]
                ),
            ),
            apply,
        ]

    # Records a change of entry `id`, then sets it to `text` (taken).
    kit.dependency(
        statements,
        "store_change",
        ["store", "section", "id", "text"],
        ["store_mut", "section_type", "type_i32", "bytes_type"],
        "type_void",
        builder.sequence(
            *change_recorded(
                kit.bytes_string(binding("text")),
                kit.call(
                    "store_set_raw",
                    binding("store"),
                    binding("section"),
                    binding("id"),
                    kit.call_method(binding("text"), "move", builder.tuple()),
                ),
            )
        ),
    )
    # Records a change of entry `id`, then removes it.
    kit.dependency(
        statements,
        "store_change_delete",
        ["store", "section", "id"],
        ["store_mut", "section_type", "type_i32"],
        "type_void",
        builder.sequence(
            *change_recorded(None, kit.call("store_remove_raw", binding("store"), binding("section"), binding("id")))
        ),
    )
    kit.dependency(
        statements,
        "store_put",
        ["store", "section", "id", "text"],
        ["store_mut", "section_type", "type_i32", "bytes_ref"],
        "type_void",
        builder.sequence(
            *bytes_copy("copy", kit.bytes_string(binding("text"))),
            kit.call(
                "store_change",
                binding("store"),
                binding("section"),
                binding("id"),
                kit.call_method(binding("copy"), "move", builder.tuple()),
            ),
        ),
    )
    kit.dependency(
        statements,
        "store_delete",
        ["store", "section", "id"],
        ["store_mut", "section_type", "type_i32"],
        "type_void",
        builder.sequence(
            builder.match_of(
                kit.call("store_find", binding("store"), binding("section"), binding("id")),
                "_",
                None,
                entry("none", kit.return_()),
                entry("some", builder.sequence()),
            ),
            kit.call("store_change_delete", binding("store"), binding("section"), binding("id")),
        ),
    )
    kit.dependency(
        statements,
        "store_count",
        ["store", "section"],
        ["store_ref", "section_type"],
        "type_usize",
        builder.return_(
            kit.value_copy(
                builder.field(builder.field(section_of_handle(binding("section")), "entries"), "len"), "type_usize"
            )
        ),
    )
    kit.dependency(
        statements,
        "store_id_at",
        ["store", "section", "i"],
        ["store_ref", "section_type", "type_usize"],
        "type_i32",
        builder.return_(
            kit.call_method(builder.field(section_of_handle(binding("section")), "entries"), "id_at", binding("i"))
        ),
    )
    kit.dependency(
        statements,
        "store_text_at_inner",
        ["store", "section", "i"],
        ["store_ref", "section_type", "type_usize"],
        "string_type",
        builder.sequence(
            *entries_of(binding("section")),
            with_text(
                binding("entry_map"),
                kit.call_method(binding("entry_map"), "id_at", binding("i")),
                lambda text: kit.return_(text),
            ),
        ),
    )
    kit.dependency(
        statements,
        "store_next_id",
        ["store", "section"],
        ["store_ref", "section_type"],
        "type_i32",
        builder.sequence(
            *entries_of(binding("section")),
            builder.let("count", builder.field(binding("entry_map"), "len")),
            kit.if_(kit.equal(binding("count"), builder.number(0)), kit.return_(kit.i32(1))),
            builder.return_(
                kit.add(
                    kit.call_method(binding("entry_map"), "id_at", kit.subtract(binding("count"), builder.number(1))),
                    builder.number(1),
                )
            ),
        ),
    )

    def write_piece(piece, *arguments):
        return json_call("json_writer_" + piece, binding("writer"), *arguments)

    kit.dependency(
        statements,
        "store_serialize",
        ["store"],
        ["store_mut"],
        "type_void",
        builder.sequence(
            builder.let("writer", json_call("json_writer_new", new_bytes())),
            write_piece("object_begin"),
            kit.for_(
                "section_index",
                kit.number(0, "type_usize"),
                section_count(),
                "section_loop",
                builder.let("current_section", kit.ref(section_at(binding("section_index")), "section_record")),
                write_piece("key", key_of(binding("current_section"))),
                write_piece("object_begin"),
                builder.let("entry_map", kit.ref(builder.field(binding("current_section"), "entries"), "entries")),
                kit.for_(
                    "i",
                    kit.number(0, "type_usize"),
                    builder.field(binding("entry_map"), "len"),
                    "entry_map",
                    builder.let("id", kit.call_method(binding("entry_map"), "id_at", binding("i"))),
                    json_call("json_writer_key_int", binding("writer"), binding("id")),
                    with_entry(
                        binding("entry_map"),
                        binding("id"),
                        lambda entry_bytes: json_call("json_writer_text", binding("writer"), entry_bytes),
                    ),
                ),
                write_piece("object_end"),
            ),
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                builder.field(store_field("extra"), "len"),
                "extra",
                builder.let(
                    "extra_section", kit.ref(kit.call_method(store_field("extra"), "at", binding("j")), "extra")
                ),
                write_piece("key", kit.bytes_string(builder.field(binding("extra_section"), "key"))),
                json_call("json_writer_text", binding("writer"), builder.field(binding("extra_section"), "value")),
            ),
            write_piece("object_end"),
            kit.set(store_field("document"), json_call("json_writer_into", binding("writer"))),
        ),
    )
    kit.dependency(
        statements,
        "store_commit",
        ["store"],
        ["store_mut"],
        "type_bool",
        builder.sequence(
            kit.if_(
                kit.equal(builder.field(store_field("changes"), "len"), builder.number(0)),
                kit.return_(kit.boolean(False)),
            ),
            # the borrows end with this block (the level's text its value), before the store is cleared and serialized
            builder.let(
                "level_text",
                builder.module_builder.labeled(
                    "level_text",
                    builder.sequence(
                        builder.let("writer", json_call("json_writer_new", new_bytes())),
                        builder.let("change_list", kit.ref(store_field("changes"), "changes")),
                        write_piece("array_begin"),
                        kit.for_(
                            "i",
                            kit.number(0, "type_usize"),
                            builder.field(binding("change_list"), "len"),
                            "change_list",
                            builder.let(
                                "recorded_change",
                                kit.ref(kit.call_method(binding("change_list"), "at", binding("i")), "change"),
                            ),
                            builder.let(
                                "current_section",
                                kit.ref(
                                    section_of_handle(builder.field(binding("recorded_change"), "section")),
                                    "section_record",
                                ),
                            ),
                            write_piece("array_begin"),
                            write_piece("string", key_of(binding("current_section"))),
                            write_piece("int", builder.field(binding("recorded_change"), "id")),
                            *[
                                builder.match_of(
                                    builder.field(binding("recorded_change"), side),
                                    "entry_text",
                                    None,
                                    entry(
                                        "some", json_call("json_writer_text", binding("writer"), binding("entry_text"))
                                    ),
                                    entry("none", write_piece("null")),
                                )
                                for side in ["before", "after"]
                            ],
                            write_piece("array_end"),
                        ),
                        write_piece("array_end"),
                        builder.module_builder.return_to(
                            "level_text", json_call("json_writer_into", binding("writer"))
                        ),
                    ),
                ),
            ),
            kit.set(store_field("level"), kit.call_method(binding("level_text"), "move", builder.tuple())),
            kit.call("store_changes_clear", binding("store")),
            kit.call("store_serialize", binding("store")),
            builder.return_(kit.boolean(True)),
        ),
    )
    # The index of the registered section whose key is `key`, none for an unknown key.
    kit.dependency(
        statements,
        "store_section_of",
        ["store", "key"],
        ["store_ref", "string_type"],
        "option_section_type",
        builder.sequence(
            kit.for_(
                "section_index",
                kit.number(0, "type_usize"),
                section_count(),
                "section_loop",
                kit.if_(
                    types_call("string_equal", binding("key"), key_of(section_at(binding("section_index")))),
                    kit.return_(kit.call("option_section_some", kit.call("section_of", binding("section_index")))),
                ),
            ),
            builder.return_(kit.call("option_section_none")),
        ),
    )

    def next_parser_event():
        return next_event(kit, builder, binding("parser"))

    def expect(kind, *then):
        """The parser's next event must be `kind` (anything else: a malformed text, a trap); `then` follows."""
        return builder.match_of(next_parser_event(), "event", trap(builder), entry(kind, builder.sequence(*then)))

    kit.dependency(
        statements,
        "store_level",
        ["store", "text", "redo"],
        ["store_mut", "bytes_ref", "type_bool"],
        "type_void",
        builder.sequence(
            # a level replaces the document: edits pending since the last commit are discarded, not recorded over it
            kit.call("store_changes_clear", binding("store")),
            builder.let("parser", json_call("json_parser_new", binding("text"))),
            expect("array_begin"),
            kit.loop(
                "change_list",
                builder.match_of(
                    next_parser_event(),
                    "event",
                    trap(builder),
                    entry("array_end", kit.break_("change_list")),
                    entry(
                        "array_begin",
                        builder.sequence(
                            builder.let("section", kit.call("option_section_none")),
                            expect(
                                "string",
                                builder.module_builder.set(
                                    binding("section"), kit.call("store_section_of", binding("store"), binding("event"))
                                ),
                            ),
                            builder.let("id", kit.i32(0)),
                            expect(
                                "number",
                                builder.module_builder.set(binding("id"), json_call("json_read_int", binding("event"))),
                            ),
                            # before, then after: the side the direction wants is kept (empty: null, the entry
                            # absent)
                            builder.let("entry_value", new_bytes()),
                            kit.if_else(
                                kit.not_(binding("redo")),
                                builder.sequence(
                                    builder.module_builder.set(
                                        binding("entry_value"),
                                        json_call("json_parser_value_or_null", binding("parser")),
                                    ),
                                    json_call("json_parser_skip", binding("parser")),
                                ),
                                builder.sequence(
                                    json_call("json_parser_skip", binding("parser")),
                                    builder.module_builder.set(
                                        binding("entry_value"),
                                        json_call("json_parser_value_or_null", binding("parser")),
                                    ),
                                ),
                            ),
                            builder.let(
                                "has_value",
                                kit.greater(builder.field(binding("entry_value"), "len"), builder.number(0)),
                            ),
                            expect("array_end"),
                            # a change of a section nobody registered is not applied
                            builder.match_of(
                                binding("section"),
                                "registered_section",
                                None,
                                entry(
                                    "some",
                                    kit.if_else(
                                        binding("has_value"),
                                        kit.call(
                                            "store_set_raw",
                                            binding("store"),
                                            binding("registered_section"),
                                            binding("id"),
                                            kit.call_method(binding("entry_value"), "move", builder.tuple()),
                                        ),
                                        builder.sequence(
                                            kit.call(
                                                "store_remove_raw",
                                                binding("store"),
                                                binding("registered_section"),
                                                binding("id"),
                                            ),
                                            kit.call_method(binding("entry_value"), "drop", builder.tuple()),
                                        ),
                                    ),
                                ),
                                entry("none", kit.call_method(binding("entry_value"), "drop", builder.tuple())),
                            ),
                        ),
                    ),
                ),
            ),
            kit.call("store_serialize", binding("store")),
        ),
    )
    kit.dependency(
        statements,
        "store_load",
        ["store", "text"],
        ["store_mut", "bytes_ref"],
        "type_void",
        builder.sequence(
            # Every entry there was is changed (it may be gone).
            kit.for_(
                "section_index",
                kit.number(0, "type_usize"),
                section_count(),
                "clear",
                builder.let("section_handle", kit.call("section_of", binding("section_index"))),
                kit.loop(
                    "drop",
                    builder.let("count", kit.call("store_count", binding("store"), binding("section_handle"))),
                    kit.if_(kit.equal(binding("count"), builder.number(0)), kit.break_("drop")),
                    kit.call(
                        "store_remove_raw",
                        binding("store"),
                        binding("section_handle"),
                        kit.call(
                            "store_id_at",
                            binding("store"),
                            binding("section_handle"),
                            kit.subtract(binding("count"), builder.number(1)),
                        ),
                    ),
                ),
            ),
            kit.call_method(store_field("extra"), "clear", builder.tuple()),
            kit.call("store_changes_clear", binding("store")),
            # an empty text is the empty document
            kit.if_(
                kit.equal(builder.field(binding("text"), "len"), builder.number(0)),
                kit.call("store_serialize", binding("store")),
                kit.return_(),
            ),
            builder.let("parser", json_call("json_parser_new", binding("text"))),
            expect("object_begin"),
            kit.loop(
                "section_loop",
                builder.match_of(
                    next_parser_event(),
                    "event",
                    trap(builder),
                    entry("object_end", kit.break_("section_loop")),
                    entry(
                        "key",
                        builder.sequence(
                            builder.match_of(
                                kit.call("store_section_of", binding("store"), binding("event")),
                                "section",
                                None,
                                entry(
                                    "none",
                                    # a section nobody registered: kept as it is
                                    builder.sequence(
                                        *bytes_copy("extra_key", binding("event")),
                                        builder.let("extra_value", json_call("json_parser_value", binding("parser"))),
                                        kit.call_method(
                                            store_field("extra"),
                                            "push",
                                            kit.call(
                                                "extra_make",
                                                builder.record(
                                                    entry(
                                                        "key",
                                                        kit.call_method(binding("extra_key"), "move", builder.tuple()),
                                                    ),
                                                    entry(
                                                        "value",
                                                        kit.call_method(
                                                            binding("extra_value"), "move", builder.tuple()
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                entry(
                                    "some",
                                    builder.sequence(
                                        expect("object_begin"),
                                        kit.loop(
                                            "entry_map",
                                            builder.match_of(
                                                next_parser_event(),
                                                "event",
                                                trap(builder),
                                                entry("object_end", kit.break_("entry_map")),
                                                entry(
                                                    "key",
                                                    builder.sequence(
                                                        builder.let("id", json_call("json_read_int", binding("event"))),
                                                        builder.let(
                                                            "loaded_text",
                                                            json_call("json_parser_value", binding("parser")),
                                                        ),
                                                        kit.call(
                                                            "store_set_raw",
                                                            binding("store"),
                                                            binding("section"),
                                                            binding("id"),
                                                            kit.call_method(
                                                                binding("loaded_text"),
                                                                "move",
                                                                builder.tuple(),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            ),
            kit.call("store_serialize", binding("store")),
        ),
    )
    kit.dependency(
        statements,
        "store_document_inner",
        ["store"],
        ["store_ref"],
        "string_type",
        builder.return_(kit.bytes_string(store_field("document"))),
    )
    kit.dependency(
        statements,
        "store_level_text_inner",
        ["store"],
        ["store_ref"],
        "string_type",
        builder.return_(kit.bytes_string(store_field("level"))),
    )
    kit.dependency(
        statements,
        "store_changed_count",
        ["store", "section"],
        ["store_ref", "section_type"],
        "type_usize",
        builder.return_(
            kit.value_copy(
                builder.field(builder.field(section_of_handle(binding("section")), "changed"), "len"), "type_usize"
            )
        ),
    )
    kit.dependency(
        statements,
        "store_changed_at",
        ["store", "section", "i"],
        ["store_ref", "section_type", "type_usize"],
        "type_i32",
        builder.return_(
            kit.value_copy(
                kit.call_method(builder.field(section_of_handle(binding("section")), "changed"), "at", binding("i")),
                "type_i32",
            )
        ),
    )
    kit.dependency(
        statements,
        "store_changed_clear",
        ["store", "section"],
        ["store_mut", "section_type"],
        "type_void",
        kit.call_method(builder.field(section_of_handle(binding("section")), "changed"), "clear", builder.tuple()),
    )
    # The exported operations over a borrow of an owner, each holding the store's guard for the call (StateKit).
    kit.finish(statements)

    # The texts leave the store as owned copies (a view into it would outlive the guard and dangle once the entry
    # changes).
    def copied(name, parameters, types, return_type, value):
        kit.dependency(
            statements,
            name,
            [parameters[0] + "_owner"] + parameters[1:],
            ["store_shared_ref"] + types[1:],
            return_type,
            component.locked(builder, kit, "store", binding(parameters[0] + "_owner"), "store", "ref", value, True),
        )

    copied(
        "store_get",
        ["store", "section", "id"],
        ["store_ref", "section_type", "type_i32"],
        "option_bytes_type",
        builder.module_builder.labeled(
            "__entry_copy",
            builder.match_of(
                kit.call("store_get_inner", binding("store"), binding("section"), binding("id")),
                "entry_text",
                None,
                entry(
                    "some",
                    builder.sequence(
                        *bytes_copy("text_copy", binding("entry_text")),
                        builder.module_builder.return_to(
                            "__entry_copy",
                            kit.call(
                                "option_bytes_some", kit.call_method(binding("text_copy"), "move", builder.tuple())
                            ),
                        ),
                    ),
                ),
                entry("none", builder.module_builder.return_to("__entry_copy", kit.call("option_bytes_none"))),
            ),
        ),
    )
    for name, parameters, types in [
        ("store_text_at", ["store", "section", "i"], ["store_ref", "section_type", "type_usize"]),
        ("store_document", ["store"], ["store_ref"]),
        ("store_level_text", ["store"], ["store_ref"]),
    ]:
        copied(
            name,
            parameters,
            types,
            "bytes_type",
            builder.module_builder.labeled(
                "__text_copy",
                builder.sequence(
                    *bytes_copy(
                        "text_copy",
                        kit.call(name + "_inner", *[binding(parameter_name) for parameter_name in parameters]),
                    ),
                    builder.module_builder.return_to(
                        "__text_copy", kit.call_method(binding("text_copy"), "move", builder.tuple())
                    ),
                ),
            ),
        )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
