"""editor-state.atz: an editor's document, kept in the ide's undo history (llvm target; dependencies; the ecosystem's
records, vecs, maps and editor-types.atz's `str` and `bytes`).

The document is one JSON object of sections, each an object of entries keyed by an entry id (a positive i32 as
text), each entry any JSON value: `{"<section>": {"<id>": <entry>, ...}, ...}`. Each component of an editor owns a
section (registered with the key the editor gives it) and keeps its entries as JSON text in the store; the store is
the one truth, and a component rebuilds what it shows from the entries that changed.

The store is shared state (component.shared_record: an owned record of its fields in a cell, shared by reference
count; `st_t` an owner, `st_sref` a borrow of one; every operation takes an `st_sref` and holds the store's reader or
writer for the call, so an operation never runs inside another): `st_new()` makes one (owned) and `st_share(st)`
another owner of the same store (a component keeps one: the store lives while any owner does, so no drop order is
relied on); it owns its sections, entries, changes and texts, freed when the last owner drops. A section holds its
entries in an idmap from id to text (idmap-llvm.atz, which owns the texts and keeps the ids in ascending order, the
iteration order), the changed ids (sorted) and an index from id to its change since the last commit (`pending`).
`st_section(st, key)` registers a section (a constant `str` key) and is its handle (`sec_t`: handle-llvm.atz over
its `usize` index, which nothing but `st_section` makes). `st_put(st, sec, id, text)` sets
entry `id` to the bytes of the `bytes` buffer `text` (copied) and `st_del(st, sec, id)` removes it;
`st_get(st, sec, id)` is `some` of a copy of the entry's text (owned `bytes`) or `none`. `st_count(st, sec)` (a
`usize`), `st_id_at(st, sec, i)` and `st_text_at(st, sec, i)` (a copy; `i` a `usize` position) walk a section's
entries in id order, and `st_next_id(st,
sec)` is one past its largest id (1 for an empty section).

Every put and delete since the last commit is one change of the document: `st_commit(st)` serializes the document
and an undo level holding each changed entry before and after (`[["<section>", <id>, <before or null>, <after or
null>], ...]`), and is true when there was anything to commit (the editor then hands `st_level_text(st)` to `doc_edit`;
`st_doc(st)` is the serialized document, both copies). `st_level(st, text, redo)` applies a level handed back by
undo (the `before`s) or redo (the `after`s), and `st_load(st, text)` replaces everything with a document's text
(empty text: an empty document; `text` a borrowed `bytes`, both); both re-serialize the document. Sections in a document
that no component registered are kept as they are.

Every entry that a put, delete, level or load touches is listed as changed in its section until the component
takes the list: `st_changed_count(st, sec)` (a `usize`), `st_changed_at(st, sec, i)` (`i` a `usize` position; an id,
ascending; the entry may be gone),
`st_changed_clear(st, sec)`."""

from .component import imports, map_, record, trap, import_names, vec
from ..eco_mb import entry
from . import component, editor_json, editor_types
from .editor_json import next_event
from ..llvm.kit import library

FILE = "editor-state.atz"

# The exported operations over the store (StateKit: each defined as `<op>_in` over the record).
LOCKED = [
    "st_section",
    "st_put",
    "st_del",
    "st_count",
    "st_id_at",
    "st_next_id",
    "st_commit",
    "st_level",
    "st_load",
    "st_changed_count",
    "st_changed_at",
    "st_changed_clear",
]
# The store's fields.
STORE_FIELDS = [
    ("sections", "sections_t"),
    ("changes", "changes_t"),
    ("doc", "bytes_t"),
    ("level", "bytes_t"),
    ("extra", "extras_t"),
]

TYPE_EXPORTS = ["st_t", "st_sref", "sec_t"]
EXPORTS = [
    "st_new",
    "st_share",
    "st_section",
    "st_put",
    "st_del",
    "st_get",
    "st_count",
    "st_id_at",
    "st_text_at",
    "st_next_id",
    "st_commit",
    "st_level",
    "st_load",
    "st_doc",
    "st_level_text",
    "st_changed_count",
    "st_changed_at",
    "st_changed_clear",
]


def module(builder):
    kit = component.StateKit(builder, "st", LOCKED)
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
    # a section's handle: its index (a `usize`) viewed as its own type (only `st_section` makes one)
    statements.append(
        builder.let("sec_h", builder.call(builder.field(builder.use("handle"), "type"), builder.use("t_usize")))
    )
    for part in ["t", "of", "raw"]:
        statements.append(
            builder.let("sec_" + part, builder.field(builder.use("sec_h"), "type" if part == "t" else part))
        )
    statements.append(
        builder.let("opt_sec_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("sec_t")))
    )
    for part, field in [("t", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("opt_sec_" + part, builder.field(builder.use("opt_sec_r"), field)))
    # an entry's text in a change, none when the entry is absent on that side
    statements.append(
        builder.let("opt_bytes_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("bytes_t")))
    )
    for part, field in [("t", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("opt_bytes_" + part, builder.field(builder.use("opt_bytes_r"), field)))
    record(
        builder,
        statements,
        "change",
        [
            ("sec", "sec_t"),
            ("id", "t_i32"),
            ("before", "opt_bytes_t"),
            ("after", "opt_bytes_t"),
        ],
    )
    record(builder, statements, "extra", [("key", "bytes_t"), ("value", "bytes_t")])
    statements.append(
        builder.let("opt_str_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("str_t")))
    )
    for field_name in ["t", "some", "none"]:
        statements.append(
            builder.let(
                "opt_str_" + field_name,
                builder.field(builder.use("opt_str_r"), "type" if field_name == "t" else field_name),
            )
        )
    vec(builder, statements, "entries", "bytes_t", library="idmap")
    vec(builder, statements, "changes", "change_t")
    vec(builder, statements, "extras", "extra_t")
    # an entry id to the index of its change
    map_(builder, statements, "pending", "t_i32", "t_usize")
    record(
        builder,
        statements,
        "section",
        [
            ("key", "bytes_t"),
            ("entries", "entries_t"),
            ("changed", "ints_t"),
            ("pending", "pending_t"),
        ],
    )
    vec(builder, statements, "sections", "section_t")
    # The store: an owned record of its fields in a cell, shared (component.shared_record); the operations below
    # are over the record (`<op>_in`), the exported ones over a borrow of an owner, holding the store's guard
    component.shared_record(builder, statements, "st", STORE_FIELDS)
    kit.text(statements, "st_null", "null")
    binding = builder.use

    def json_call(function, *arguments):
        return kit.lib("json", function, *arguments)

    def types_call(function, *arguments):
        return kit.lib("types", function, *arguments)

    def store_field(name):
        return builder.field(binding("st"), name)

    def section_at(i):
        """Section `i` (an index) of the store (a borrow of the record)."""
        return kit.m(store_field("sections"), "at", i)

    def section_of_handle(handle):
        """The section of the handle `h`."""
        return section_at(kit.call("sec_raw", handle))

    def entries_of(handle, kind="ref"):
        """Statements binding `ents` to section `s`'s entries map (a shared borrow, or `mut`)."""
        return [builder.let("ents", getattr(kit, kind)(builder.field(section_of_handle(handle), "entries"), "entries"))]

    def new_bytes():
        return kit.call("bytes_new", builder.tuple())

    def bytes_copy(name, text):
        """Statements binding `name` to a new owned buffer holding the bytes of the `str` `src`."""
        return [builder.let(name, new_bytes()), kit.m(binding(name), "extend", text)]

    def with_text(entry_map, id_, run):
        """A statement running `use(s)` with `s` the text of entry `id_` in the map `ents` as a `str` (an entry the
        order lists is in the map: a missing one traps). The arms are statements: a handle value merged through a
        match comes out as its representation."""
        return builder.match_of(
            kit.m(entry_map, "get", id_),
            "pl",
            None,
            entry("some", run(kit.bytes_str(kit.at(binding("pl"), 0)))),
            entry("none", trap(builder)),
        )

    def with_entry(entry_map, id_, run):
        """A statement running `use(b)` with `b` the `bytes` of entry `id_` in the map `ents` (its place there; a
        missing entry traps)."""
        return builder.match_of(
            kit.m(entry_map, "get", id_),
            "pl",
            None,
            entry("some", run(kit.at(binding("pl"), 0))),
            entry("none", trap(builder)),
        )

    def section_count():
        return builder.field(store_field("sections"), "len")

    kit.dep(
        statements,
        "st_new",
        [],
        [],
        "st_t",
        builder.sequence(
            builder.let("sections", kit.call("sections_new", builder.tuple())),
            builder.let("changes", kit.call("changes_new", builder.tuple())),
            builder.let("doc", new_bytes()),
            builder.let("level", new_bytes()),
            builder.let("extra", kit.call("extras_new", builder.tuple())),
            builder.return_(
                component.shared_new(
                    builder,
                    kit,
                    "st",
                    [
                        (field_name, kit.m(binding(field_name), "move", builder.tuple()))
                        for field_name, _ in STORE_FIELDS
                    ],
                )
            ),
        ),
    )
    kit.dep(
        statements,
        "st_share",
        ["st"],
        ["st_sref"],
        "st_t",
        builder.return_(builder.call(kit.lo("st_clone"), binding("st"))),
    )
    kit.dep(
        statements,
        "st_section",
        ["st", "key"],
        ["st_mut", "str_t"],
        "sec_t",
        builder.sequence(
            builder.let("i", section_count()),
            builder.let("entries", kit.call("entries_new", builder.tuple())),
            builder.let("changed", kit.call("ints_new", builder.tuple())),
            builder.let("pending", kit.call("pending_new", builder.tuple())),
            # the section keeps its own copy of the key: the caller's text may not outlive the store
            builder.let("keyb", kit.call("bytes_new", builder.tuple())),
            kit.m(binding("keyb"), "extend", binding("key")),
            kit.m(
                store_field("sections"),
                "push",
                kit.call(
                    "section_make",
                    builder.record(
                        entry("key", kit.m(binding("keyb"), "move", builder.tuple())),
                        entry("entries", kit.m(binding("entries"), "move", builder.tuple())),
                        entry("changed", kit.m(binding("changed"), "move", builder.tuple())),
                        entry("pending", kit.m(binding("pending"), "move", builder.tuple())),
                    ),
                ),
            ),
            builder.return_(kit.call("sec_of", binding("i"))),
        ),
    )

    def key_of(section_view):
        return kit.bytes_str(builder.field(section_view, "key"))

    # The index of entry `id` in the section's order (ids ascending), none when missing.
    kit.dep(
        statements,
        "st_find",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_usize_t",
        builder.sequence(
            *entries_of(binding("sec")), builder.return_(kit.m(binding("ents"), "index_of", binding("id")))
        ),
    )
    kit.dep(
        statements,
        "st_mark",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(
            builder.let("ch", kit.mut(builder.field(section_of_handle(binding("sec")), "changed"), "ints")),
            types_call("ints_add", binding("ch"), binding("id")),
        ),
    )
    # Sets entry `id` to `text` (a buffer the store takes); marks it changed.
    kit.dep(
        statements,
        "st_set_raw",
        ["st", "sec", "id", "text"],
        ["st_mut", "sec_t", "t_i32", "bytes_t"],
        "t_void",
        builder.sequence(
            kit.call("st_mark", binding("st"), binding("sec"), binding("id")),
            *entries_of(binding("sec"), "mut"),
            kit.m(
                binding("ents"), "put", builder.tuple(binding("id"), kit.m(binding("text"), "move", builder.tuple()))
            ),
        ),
    )
    # Removes entry `id` (nothing for a missing one); marks it changed.
    kit.dep(
        statements,
        "st_remove_raw",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(
            kit.call("st_mark", binding("st"), binding("sec"), binding("id")),
            *entries_of(binding("sec"), "mut"),
            builder.sequence(builder.let("gone", kit.m(binding("ents"), "remove", binding("id")))),
        ),
    )
    kit.dep(
        statements,
        "st_get_in",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_str_t",
        builder.sequence(
            *entries_of(binding("sec")),
            builder.match_of(
                kit.m(binding("ents"), "get", binding("id")),
                "pl",
                None,
                entry(
                    "some",
                    kit.ret(kit.call("opt_str_some", kit.bytes_str(kit.at(binding("pl"), 0)))),
                ),
                entry("none", kit.ret(kit.call("opt_str_none", builder.tuple()))),
            ),
        ),
    )
    kit.dep(
        statements,
        "st_changes_clear",
        ["st"],
        ["st_mut"],
        "t_void",
        builder.sequence(
            kit.for_(
                "s",
                kit.num(0, "t_usize"),
                section_count(),
                "secs",
                kit.m(builder.field(section_at(binding("s")), "pending"), "clear", builder.tuple()),
            ),
            kit.m(store_field("changes"), "clear", builder.tuple()),
        ),
    )

    def change_recorded(after_text, apply):
        """Statements recording a change of entry `id` (its text before the first change since the last commit, and
        after: `after_text`, a `str` or none), then applying it (`apply`)."""
        return [
            builder.let("found", kit.call("opt_usize_none")),
            # each borrow of the store is held in its own block, so the calls on `st` between them see no live borrow
            builder.sequence(
                builder.let("pending", kit.ref(builder.field(section_of_handle(binding("sec")), "pending"), "pending")),
                builder.match_of(
                    kit.m(binding("pending"), "get", binding("id")),
                    "pl",
                    None,
                    entry(
                        "some",
                        builder.module_builder.set(
                            binding("found"),
                            kit.call("opt_usize_some", kit.at(binding("pl"), 0)),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            builder.let("at", kit.num(0, "t_usize")),
            builder.match_of(
                binding("found"),
                "f",
                None,
                entry("some", builder.module_builder.set(binding("at"), binding("f"))),
                entry(
                    "none",
                    builder.sequence(
                        # The text before the first change (none when the entry is new) goes into the new change
                        # record.
                        builder.let("old", kit.call("opt_bytes_none")),
                        builder.match_of(
                            kit.call("st_get_in", binding("st"), binding("sec"), binding("id")),
                            "o",
                            None,
                            entry(
                                "some",
                                builder.sequence(
                                    *bytes_copy("ob", binding("o")),
                                    builder.module_builder.set(
                                        binding("old"),
                                        kit.call(
                                            "opt_bytes_some",
                                            kit.m(binding("ob"), "move", builder.tuple()),
                                        ),
                                    ),
                                ),
                            ),
                            entry("none", builder.sequence()),
                        ),
                        builder.sequence(
                            builder.let("chs", kit.mut(store_field("changes"), "changes")),
                            kit.m(
                                binding("chs"),
                                "push",
                                kit.call(
                                    "change_make",
                                    builder.record(
                                        entry("sec", binding("sec")),
                                        entry("id", binding("id")),
                                        entry("before", binding("old")),
                                        entry("after", kit.call("opt_bytes_none")),
                                    ),
                                ),
                            ),
                            builder.module_builder.set(
                                binding("at"), kit.sub(builder.field(binding("chs"), "len"), builder.number(1))
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "pending",
                                kit.mut(builder.field(section_of_handle(binding("sec")), "pending"), "pending"),
                            ),
                            kit.m(binding("pending"), "put", builder.tuple(binding("id"), binding("at"))),
                        ),
                    ),
                ),
            ),
            builder.sequence(
                builder.let("chs", kit.mut(store_field("changes"), "changes")),
                builder.let("c3", kit.mut(kit.m(binding("chs"), "at", binding("at")), "change")),
                *(
                    [
                        *bytes_copy("ab", after_text),
                        kit.set(
                            builder.field(binding("c3"), "after"),
                            kit.call("opt_bytes_some", kit.m(binding("ab"), "move", builder.tuple())),
                        ),
                    ]
                    if after_text is not None
                    else [kit.set(builder.field(binding("c3"), "after"), kit.call("opt_bytes_none"))]
                ),
            ),
            apply,
        ]

    # Records a change of entry `id`, then sets it to `text` (taken).
    kit.dep(
        statements,
        "st_change",
        ["st", "sec", "id", "text"],
        ["st_mut", "sec_t", "t_i32", "bytes_t"],
        "t_void",
        builder.sequence(
            *change_recorded(
                kit.bytes_str(binding("text")),
                kit.call(
                    "st_set_raw",
                    binding("st"),
                    binding("sec"),
                    binding("id"),
                    kit.m(binding("text"), "move", builder.tuple()),
                ),
            )
        ),
    )
    # Records a change of entry `id`, then removes it.
    kit.dep(
        statements,
        "st_change_del",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(
            *change_recorded(None, kit.call("st_remove_raw", binding("st"), binding("sec"), binding("id")))
        ),
    )
    kit.dep(
        statements,
        "st_put",
        ["st", "sec", "id", "text"],
        ["st_mut", "sec_t", "t_i32", "bytes_ref"],
        "t_void",
        builder.sequence(
            *bytes_copy("copy", kit.bytes_str(binding("text"))),
            kit.call(
                "st_change",
                binding("st"),
                binding("sec"),
                binding("id"),
                kit.m(binding("copy"), "move", builder.tuple()),
            ),
        ),
    )
    kit.dep(
        statements,
        "st_del",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(
            builder.match_of(
                kit.call("st_find", binding("st"), binding("sec"), binding("id")),
                "_",
                None,
                entry("none", kit.ret()),
                entry("some", builder.sequence()),
            ),
            kit.call("st_change_del", binding("st"), binding("sec"), binding("id")),
        ),
    )
    kit.dep(
        statements,
        "st_count",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_usize",
        builder.return_(
            kit.val(builder.field(builder.field(section_of_handle(binding("sec")), "entries"), "len"), "t_usize")
        ),
    )
    kit.dep(
        statements,
        "st_id_at",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_usize"],
        "t_i32",
        builder.return_(kit.m(builder.field(section_of_handle(binding("sec")), "entries"), "id_at", binding("i"))),
    )
    kit.dep(
        statements,
        "st_text_at_in",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_usize"],
        "str_t",
        builder.sequence(
            *entries_of(binding("sec")),
            with_text(binding("ents"), kit.m(binding("ents"), "id_at", binding("i")), lambda text: kit.ret(text)),
        ),
    )
    kit.dep(
        statements,
        "st_next_id",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_i32",
        builder.sequence(
            *entries_of(binding("sec")),
            builder.let("n", builder.field(binding("ents"), "len")),
            kit.if_(kit.eq(binding("n"), builder.number(0)), kit.ret(kit.i32(1))),
            builder.return_(
                kit.add(kit.m(binding("ents"), "id_at", kit.sub(binding("n"), builder.number(1))), builder.number(1))
            ),
        ),
    )

    def write_piece(piece, *arguments):
        return json_call("jw_" + piece, binding("w"), *arguments)

    kit.dep(
        statements,
        "st_serialize",
        ["st"],
        ["st_mut"],
        "t_void",
        builder.sequence(
            builder.let("w", json_call("jw_new", new_bytes())),
            write_piece("object_begin"),
            kit.for_(
                "s",
                kit.num(0, "t_usize"),
                section_count(),
                "secs",
                builder.let("sa", kit.ref(section_at(binding("s")), "section")),
                write_piece("key", key_of(binding("sa"))),
                write_piece("object_begin"),
                builder.let("ents", kit.ref(builder.field(binding("sa"), "entries"), "entries")),
                kit.for_(
                    "i",
                    kit.num(0, "t_usize"),
                    builder.field(binding("ents"), "len"),
                    "ents",
                    builder.let("id", kit.m(binding("ents"), "id_at", binding("i"))),
                    json_call("jw_key_int", binding("w"), binding("id")),
                    with_entry(
                        binding("ents"),
                        binding("id"),
                        lambda entry_bytes: json_call("jw_text", binding("w"), entry_bytes),
                    ),
                ),
                write_piece("object_end"),
            ),
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                builder.field(store_field("extra"), "len"),
                "extra",
                builder.let("ex", kit.ref(kit.m(store_field("extra"), "at", binding("j")), "extra")),
                write_piece("key", kit.bytes_str(builder.field(binding("ex"), "key"))),
                json_call("jw_text", binding("w"), builder.field(binding("ex"), "value")),
            ),
            write_piece("object_end"),
            kit.set(store_field("doc"), json_call("jw_into", binding("w"))),
        ),
    )
    kit.dep(
        statements,
        "st_commit",
        ["st"],
        ["st_mut"],
        "t_bool",
        builder.sequence(
            kit.if_(kit.eq(builder.field(store_field("changes"), "len"), builder.number(0)), kit.ret(kit.b(False))),
            # the borrows end with this block (the level's text its value), before the store is cleared and serialized
            builder.let(
                "lv",
                builder.module_builder.labeled(
                    "lv",
                    builder.sequence(
                        builder.let("w", json_call("jw_new", new_bytes())),
                        builder.let("chs", kit.ref(store_field("changes"), "changes")),
                        write_piece("array_begin"),
                        kit.for_(
                            "i",
                            kit.num(0, "t_usize"),
                            builder.field(binding("chs"), "len"),
                            "chs",
                            builder.let("c", kit.ref(kit.m(binding("chs"), "at", binding("i")), "change")),
                            builder.let(
                                "sa", kit.ref(section_of_handle(builder.field(binding("c"), "sec")), "section")
                            ),
                            write_piece("array_begin"),
                            write_piece("string", key_of(binding("sa"))),
                            write_piece("int", builder.field(binding("c"), "id")),
                            *[
                                builder.match_of(
                                    builder.field(binding("c"), side),
                                    "t",
                                    None,
                                    entry("some", json_call("jw_text", binding("w"), binding("t"))),
                                    entry("none", write_piece("null")),
                                )
                                for side in ["before", "after"]
                            ],
                            write_piece("array_end"),
                        ),
                        write_piece("array_end"),
                        builder.module_builder.return_to("lv", json_call("jw_into", binding("w"))),
                    ),
                ),
            ),
            kit.set(store_field("level"), kit.m(binding("lv"), "move", builder.tuple())),
            kit.call("st_changes_clear", binding("st")),
            kit.call("st_serialize", binding("st")),
            builder.return_(kit.b(True)),
        ),
    )
    # The index of the registered section whose key is `key`, none for an unknown key.
    kit.dep(
        statements,
        "st_section_of",
        ["st", "key"],
        ["st_ref", "str_t"],
        "opt_sec_t",
        builder.sequence(
            kit.for_(
                "s",
                kit.num(0, "t_usize"),
                section_count(),
                "secs",
                kit.if_(
                    types_call("str_eq", binding("key"), key_of(section_at(binding("s")))),
                    kit.ret(kit.call("opt_sec_some", kit.call("sec_of", binding("s")))),
                ),
            ),
            builder.return_(kit.call("opt_sec_none")),
        ),
    )

    def next_parser_event():
        return next_event(kit, builder, binding("p"))

    def expect(kind, *then):
        """The parser's next event must be `kind` (anything else: a malformed text, a trap); `then` follows."""
        return builder.match_of(next_parser_event(), "ev", trap(builder), entry(kind, builder.sequence(*then)))

    kit.dep(
        statements,
        "st_level",
        ["st", "text", "redo"],
        ["st_mut", "bytes_ref", "t_bool"],
        "t_void",
        builder.sequence(
            # a level replaces the document: edits pending since the last commit are discarded, not recorded over it
            kit.call("st_changes_clear", binding("st")),
            builder.let("p", json_call("jp_new", binding("text"))),
            expect("array_begin"),
            kit.loop(
                "chs",
                builder.match_of(
                    next_parser_event(),
                    "ev",
                    trap(builder),
                    entry("array_end", kit.brk("chs")),
                    entry(
                        "array_begin",
                        builder.sequence(
                            builder.let("sec", kit.call("opt_sec_none")),
                            expect(
                                "string",
                                builder.module_builder.set(
                                    binding("sec"), kit.call("st_section_of", binding("st"), binding("ev"))
                                ),
                            ),
                            builder.let("id", kit.i32(0)),
                            expect(
                                "number", builder.module_builder.set(binding("id"), json_call("jr_int", binding("ev")))
                            ),
                            # before, then after: the side the direction wants is kept (empty: null, the entry
                            # absent)
                            builder.let("val", new_bytes()),
                            kit.if_else(
                                kit.not_(binding("redo")),
                                builder.sequence(
                                    builder.module_builder.set(
                                        binding("val"), json_call("jp_value_or_null", binding("p"))
                                    ),
                                    json_call("jp_skip", binding("p")),
                                ),
                                builder.sequence(
                                    json_call("jp_skip", binding("p")),
                                    builder.module_builder.set(
                                        binding("val"), json_call("jp_value_or_null", binding("p"))
                                    ),
                                ),
                            ),
                            builder.let("has", kit.gt(builder.field(binding("val"), "len"), builder.number(0))),
                            expect("array_end"),
                            # a change of a section nobody registered is not applied
                            builder.match_of(
                                binding("sec"),
                                "s",
                                None,
                                entry(
                                    "some",
                                    kit.if_else(
                                        binding("has"),
                                        kit.call(
                                            "st_set_raw",
                                            binding("st"),
                                            binding("s"),
                                            binding("id"),
                                            kit.m(binding("val"), "move", builder.tuple()),
                                        ),
                                        builder.sequence(
                                            kit.call(
                                                "st_remove_raw",
                                                binding("st"),
                                                binding("s"),
                                                binding("id"),
                                            ),
                                            kit.m(binding("val"), "drop", builder.tuple()),
                                        ),
                                    ),
                                ),
                                entry("none", kit.m(binding("val"), "drop", builder.tuple())),
                            ),
                        ),
                    ),
                ),
            ),
            kit.call("st_serialize", binding("st")),
        ),
    )
    kit.dep(
        statements,
        "st_load",
        ["st", "text"],
        ["st_mut", "bytes_ref"],
        "t_void",
        builder.sequence(
            # Every entry there was is changed (it may be gone).
            kit.for_(
                "s",
                kit.num(0, "t_usize"),
                section_count(),
                "clear",
                builder.let("sh", kit.call("sec_of", binding("s"))),
                kit.loop(
                    "drop",
                    builder.let("n", kit.call("st_count", binding("st"), binding("sh"))),
                    kit.if_(kit.eq(binding("n"), builder.number(0)), kit.brk("drop")),
                    kit.call(
                        "st_remove_raw",
                        binding("st"),
                        binding("sh"),
                        kit.call("st_id_at", binding("st"), binding("sh"), kit.sub(binding("n"), builder.number(1))),
                    ),
                ),
            ),
            kit.m(store_field("extra"), "clear", builder.tuple()),
            kit.call("st_changes_clear", binding("st")),
            # an empty text is the empty document
            kit.if_(
                kit.eq(builder.field(binding("text"), "len"), builder.number(0)),
                kit.call("st_serialize", binding("st")),
                kit.ret(),
            ),
            builder.let("p", json_call("jp_new", binding("text"))),
            expect("object_begin"),
            kit.loop(
                "secs",
                builder.match_of(
                    next_parser_event(),
                    "ev",
                    trap(builder),
                    entry("object_end", kit.brk("secs")),
                    entry(
                        "key",
                        builder.sequence(
                            builder.match_of(
                                kit.call("st_section_of", binding("st"), binding("ev")),
                                "sec",
                                None,
                                entry(
                                    "none",
                                    # a section nobody registered: kept as it is
                                    builder.sequence(
                                        *bytes_copy("ka", binding("ev")),
                                        builder.let("va", json_call("jp_value", binding("p"))),
                                        kit.m(
                                            store_field("extra"),
                                            "push",
                                            kit.call(
                                                "extra_make",
                                                builder.record(
                                                    entry(
                                                        "key",
                                                        kit.m(binding("ka"), "move", builder.tuple()),
                                                    ),
                                                    entry(
                                                        "value",
                                                        kit.m(binding("va"), "move", builder.tuple()),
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
                                            "ents",
                                            builder.match_of(
                                                next_parser_event(),
                                                "ev",
                                                trap(builder),
                                                entry("object_end", kit.brk("ents")),
                                                entry(
                                                    "key",
                                                    builder.sequence(
                                                        builder.let("id", json_call("jr_int", binding("ev"))),
                                                        builder.let("ev_text", json_call("jp_value", binding("p"))),
                                                        kit.call(
                                                            "st_set_raw",
                                                            binding("st"),
                                                            binding("sec"),
                                                            binding("id"),
                                                            kit.m(
                                                                binding("ev_text"),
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
            kit.call("st_serialize", binding("st")),
        ),
    )
    kit.dep(statements, "st_doc_in", ["st"], ["st_ref"], "str_t", builder.return_(kit.bytes_str(store_field("doc"))))
    kit.dep(
        statements,
        "st_level_text_in",
        ["st"],
        ["st_ref"],
        "str_t",
        builder.return_(kit.bytes_str(store_field("level"))),
    )
    kit.dep(
        statements,
        "st_changed_count",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_usize",
        builder.return_(
            kit.val(builder.field(builder.field(section_of_handle(binding("sec")), "changed"), "len"), "t_usize")
        ),
    )
    kit.dep(
        statements,
        "st_changed_at",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_usize"],
        "t_i32",
        builder.return_(
            kit.val(kit.m(builder.field(section_of_handle(binding("sec")), "changed"), "at", binding("i")), "t_i32")
        ),
    )
    kit.dep(
        statements,
        "st_changed_clear",
        ["st", "sec"],
        ["st_mut", "sec_t"],
        "t_void",
        kit.m(builder.field(section_of_handle(binding("sec")), "changed"), "clear", builder.tuple()),
    )
    # The exported operations over a borrow of an owner, each holding the store's guard for the call (StateKit).
    kit.finish(statements)

    # The texts leave the store as owned copies (a view into it would outlive the guard and dangle once the entry
    # changes).
    def copied(name, parameters, types, return_type, value):
        kit.dep(
            statements,
            name,
            [parameters[0] + "_o"] + parameters[1:],
            ["st_sref"] + types[1:],
            return_type,
            component.locked(builder, kit, "st", binding(parameters[0] + "_o"), "st", "ref", value, True),
        )

    copied(
        "st_get",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_bytes_t",
        builder.module_builder.labeled(
            "__g",
            builder.match_of(
                kit.call("st_get_in", binding("st"), binding("sec"), binding("id")),
                "t",
                None,
                entry(
                    "some",
                    builder.sequence(
                        *bytes_copy("c", binding("t")),
                        builder.module_builder.return_to(
                            "__g", kit.call("opt_bytes_some", kit.m(binding("c"), "move", builder.tuple()))
                        ),
                    ),
                ),
                entry("none", builder.module_builder.return_to("__g", kit.call("opt_bytes_none"))),
            ),
        ),
    )
    for name, parameters, types in [
        ("st_text_at", ["st", "sec", "i"], ["st_ref", "sec_t", "t_usize"]),
        ("st_doc", ["st"], ["st_ref"]),
        ("st_level_text", ["st"], ["st_ref"]),
    ]:
        copied(
            name,
            parameters,
            types,
            "bytes_t",
            builder.module_builder.labeled(
                "__c",
                builder.sequence(
                    *bytes_copy(
                        "c", kit.call(name + "_in", *[binding(parameter_name) for parameter_name in parameters])
                    ),
                    builder.module_builder.return_to("__c", kit.m(binding("c"), "move", builder.tuple())),
                ),
            ),
        )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
