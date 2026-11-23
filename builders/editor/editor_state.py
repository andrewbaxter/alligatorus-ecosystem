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

from .component import imports, map_, record, trap, use, vec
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
ST_FIELDS = [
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
    k = component.StateKit(builder, "st", LOCKED)
    x = []
    k.bind(x)
    imports(
        builder,
        x,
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
    use(builder, x, "types", editor_types.EXPORTS)
    # a section's handle: its index (a `usize`) viewed as its own type (only `st_section` makes one)
    x.append(builder.let("sec_h", builder.call(builder.field(builder.use("handle"), "type"), builder.use("t_usize"))))
    for f_ in ["t", "of", "raw"]:
        x.append(builder.let("sec_" + f_, builder.field(builder.use("sec_h"), "type" if f_ == "t" else f_)))
    x.append(builder.let("opt_sec_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("sec_t"))))
    for f_, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("opt_sec_" + f_, builder.field(builder.use("opt_sec_r"), g)))
    # an entry's text in a change, none when the entry is absent on that side
    x.append(
        builder.let("opt_bytes_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("bytes_t")))
    )
    for f_, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("opt_bytes_" + f_, builder.field(builder.use("opt_bytes_r"), g)))
    record(
        builder,
        x,
        "change",
        [
            ("sec", "sec_t"),
            ("id", "t_i32"),
            ("before", "opt_bytes_t"),
            ("after", "opt_bytes_t"),
        ],
    )
    record(builder, x, "extra", [("key", "bytes_t"), ("value", "bytes_t")])
    x.append(builder.let("opt_str_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("str_t"))))
    for f in ["t", "some", "none"]:
        x.append(builder.let("opt_str_" + f, builder.field(builder.use("opt_str_r"), "type" if f == "t" else f)))
    vec(builder, x, "entries", "bytes_t", lib="idmap")
    vec(builder, x, "changes", "change_t")
    vec(builder, x, "extras", "extra_t")
    # an entry id to the index of its change
    map_(builder, x, "pending", "t_i32", "t_usize")
    record(
        builder,
        x,
        "section",
        [
            ("key", "bytes_t"),
            ("entries", "entries_t"),
            ("changed", "ints_t"),
            ("pending", "pending_t"),
        ],
    )
    vec(builder, x, "sections", "section_t")
    # The store: an owned record of its fields in a cell, shared (component.shared_record); the operations below
    # are over the record (`<op>_in`), the exported ones over a borrow of an owner, holding the store's guard
    component.shared_record(builder, x, "st", ST_FIELDS)
    k.text(x, "st_null", "null")
    v = builder.use

    def J(f, *args):
        return k.lib("json", f, *args)

    def T(f, *args):
        return k.lib("types", f, *args)

    def st(name):
        return builder.field(v("st"), name)

    def sec_at(i):
        """Section `i` (an index) of the store (a borrow of the record)."""
        return k.m(st("sections"), "at", i)

    def sec(h):
        """The section of the handle `h`."""
        return sec_at(k.call("sec_raw", h))

    def entries_of(s, kind="ref"):
        """Statements binding `ents` to section `s`'s entries map (a shared borrow, or `mut`)."""
        return [builder.let("ents", getattr(k, kind)(builder.field(sec(s), "entries"), "entries"))]

    def new_bytes():
        return k.call("bytes_new", builder.tuple())

    def bytes_copy(name, src):
        """Statements binding `name` to a new owned buffer holding the bytes of the `str` `src`."""
        return [builder.let(name, new_bytes()), k.m(v(name), "extend", src)]

    def with_text(ents, id_, use):
        """A statement running `use(s)` with `s` the text of entry `id_` in the map `ents` as a `str` (an entry the
        order lists is in the map: a missing one traps). The arms are statements: a handle value merged through a
        match comes out as its representation."""
        return builder.match_of(
            k.m(ents, "get", id_),
            "pl",
            None,
            entry("some", use(k.bytes_str(k.at(v("pl"), 0)))),
            entry("none", trap(builder)),
        )

    def with_entry(ents, id_, use):
        """A statement running `use(b)` with `b` the `bytes` of entry `id_` in the map `ents` (its place there; a
        missing entry traps)."""
        return builder.match_of(
            k.m(ents, "get", id_),
            "pl",
            None,
            entry("some", use(k.at(v("pl"), 0))),
            entry("none", trap(builder)),
        )

    def secs_count():
        return builder.field(st("sections"), "len")

    k.dep(
        x,
        "st_new",
        [],
        [],
        "st_t",
        builder.sequence(
            builder.let("sections", k.call("sections_new", builder.tuple())),
            builder.let("changes", k.call("changes_new", builder.tuple())),
            builder.let("doc", new_bytes()),
            builder.let("level", new_bytes()),
            builder.let("extra", k.call("extras_new", builder.tuple())),
            builder.return_(
                component.shared_new(builder, k, "st", [(f, k.m(v(f), "move", builder.tuple())) for f, _ in ST_FIELDS])
            ),
        ),
    )
    k.dep(
        x,
        "st_share",
        ["st"],
        ["st_sref"],
        "st_t",
        builder.return_(builder.call(k.lo("st_clone"), v("st"))),
    )
    k.dep(
        x,
        "st_section",
        ["st", "key"],
        ["st_mut", "str_t"],
        "sec_t",
        builder.sequence(
            builder.let("i", secs_count()),
            builder.let("entries", k.call("entries_new", builder.tuple())),
            builder.let("changed", k.call("ints_new", builder.tuple())),
            builder.let("pending", k.call("pending_new", builder.tuple())),
            # the section keeps its own copy of the key: the caller's text may not outlive the store
            builder.let("keyb", k.call("bytes_new", builder.tuple())),
            k.m(v("keyb"), "extend", v("key")),
            k.m(
                st("sections"),
                "push",
                k.call(
                    "section_make",
                    builder.record(
                        entry("key", k.m(v("keyb"), "move", builder.tuple())),
                        entry("entries", k.m(v("entries"), "move", builder.tuple())),
                        entry("changed", k.m(v("changed"), "move", builder.tuple())),
                        entry("pending", k.m(v("pending"), "move", builder.tuple())),
                    ),
                ),
            ),
            builder.return_(k.call("sec_of", v("i"))),
        ),
    )

    def key_of(sa):
        return k.bytes_str(builder.field(sa, "key"))

    # The index of entry `id` in the section's order (ids ascending), none when missing.
    k.dep(
        x,
        "st_find",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_usize_t",
        builder.sequence(*entries_of(v("sec")), builder.return_(k.m(v("ents"), "index_of", v("id")))),
    )
    k.dep(
        x,
        "st_mark",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(
            builder.let("ch", k.mut(builder.field(sec(v("sec")), "changed"), "ints")),
            T("ints_add", v("ch"), v("id")),
        ),
    )
    # Sets entry `id` to `text` (a buffer the store takes); marks it changed.
    k.dep(
        x,
        "st_set_raw",
        ["st", "sec", "id", "text"],
        ["st_mut", "sec_t", "t_i32", "bytes_t"],
        "t_void",
        builder.sequence(
            k.call("st_mark", v("st"), v("sec"), v("id")),
            *entries_of(v("sec"), "mut"),
            k.m(v("ents"), "put", builder.tuple(v("id"), k.m(v("text"), "move", builder.tuple()))),
        ),
    )
    # Removes entry `id` (nothing for a missing one); marks it changed.
    k.dep(
        x,
        "st_remove_raw",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(
            k.call("st_mark", v("st"), v("sec"), v("id")),
            *entries_of(v("sec"), "mut"),
            builder.sequence(builder.let("gone", k.m(v("ents"), "remove", v("id")))),
        ),
    )
    k.dep(
        x,
        "st_get_in",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_str_t",
        builder.sequence(
            *entries_of(v("sec")),
            builder.match_of(
                k.m(v("ents"), "get", v("id")),
                "pl",
                None,
                entry(
                    "some",
                    k.ret(k.call("opt_str_some", k.bytes_str(k.at(v("pl"), 0)))),
                ),
                entry("none", k.ret(k.call("opt_str_none", builder.tuple()))),
            ),
        ),
    )
    k.dep(
        x,
        "st_changes_clear",
        ["st"],
        ["st_mut"],
        "t_void",
        builder.sequence(
            k.for_(
                "s",
                k.num(0, "t_usize"),
                secs_count(),
                "secs",
                k.m(builder.field(sec_at(v("s")), "pending"), "clear", builder.tuple()),
            ),
            k.m(st("changes"), "clear", builder.tuple()),
        ),
    )

    def change_recorded(after_text, apply):
        """Statements recording a change of entry `id` (its text before the first change since the last commit, and
        after: `after_text`, a `str` or none), then applying it (`apply`)."""
        return [
            builder.let("found", k.call("opt_usize_none")),
            # each borrow of the store is held in its own block, so the calls on `st` between them see no live borrow
            builder.sequence(
                builder.let("pending", k.ref(builder.field(sec(v("sec")), "pending"), "pending")),
                builder.match_of(
                    k.m(v("pending"), "get", v("id")),
                    "pl",
                    None,
                    entry(
                        "some",
                        builder.module_builder.set(
                            v("found"),
                            k.call("opt_usize_some", k.at(v("pl"), 0)),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            builder.let("at", k.num(0, "t_usize")),
            builder.match_of(
                v("found"),
                "f",
                None,
                entry("some", builder.module_builder.set(v("at"), v("f"))),
                entry(
                    "none",
                    builder.sequence(
                        # The text before the first change (none when the entry is new) goes into the new change
                        # record.
                        builder.let("old", k.call("opt_bytes_none")),
                        builder.match_of(
                            k.call("st_get_in", v("st"), v("sec"), v("id")),
                            "o",
                            None,
                            entry(
                                "some",
                                builder.sequence(
                                    *bytes_copy("ob", v("o")),
                                    builder.module_builder.set(
                                        v("old"),
                                        k.call(
                                            "opt_bytes_some",
                                            k.m(v("ob"), "move", builder.tuple()),
                                        ),
                                    ),
                                ),
                            ),
                            entry("none", builder.sequence()),
                        ),
                        builder.sequence(
                            builder.let("chs", k.mut(st("changes"), "changes")),
                            k.m(
                                v("chs"),
                                "push",
                                k.call(
                                    "change_make",
                                    builder.record(
                                        entry("sec", v("sec")),
                                        entry("id", v("id")),
                                        entry("before", v("old")),
                                        entry("after", k.call("opt_bytes_none")),
                                    ),
                                ),
                            ),
                            builder.module_builder.set(
                                v("at"), k.sub(builder.field(v("chs"), "len"), builder.number(1))
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "pending",
                                k.mut(builder.field(sec(v("sec")), "pending"), "pending"),
                            ),
                            k.m(v("pending"), "put", builder.tuple(v("id"), v("at"))),
                        ),
                    ),
                ),
            ),
            builder.sequence(
                builder.let("chs", k.mut(st("changes"), "changes")),
                builder.let("c3", k.mut(k.m(v("chs"), "at", v("at")), "change")),
                *(
                    [
                        *bytes_copy("ab", after_text),
                        k.set(
                            builder.field(v("c3"), "after"),
                            k.call("opt_bytes_some", k.m(v("ab"), "move", builder.tuple())),
                        ),
                    ]
                    if after_text is not None
                    else [k.set(builder.field(v("c3"), "after"), k.call("opt_bytes_none"))]
                ),
            ),
            apply,
        ]

    # Records a change of entry `id`, then sets it to `text` (taken).
    k.dep(
        x,
        "st_change",
        ["st", "sec", "id", "text"],
        ["st_mut", "sec_t", "t_i32", "bytes_t"],
        "t_void",
        builder.sequence(
            *change_recorded(
                k.bytes_str(v("text")),
                k.call(
                    "st_set_raw",
                    v("st"),
                    v("sec"),
                    v("id"),
                    k.m(v("text"), "move", builder.tuple()),
                ),
            )
        ),
    )
    # Records a change of entry `id`, then removes it.
    k.dep(
        x,
        "st_change_del",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(*change_recorded(None, k.call("st_remove_raw", v("st"), v("sec"), v("id")))),
    )
    k.dep(
        x,
        "st_put",
        ["st", "sec", "id", "text"],
        ["st_mut", "sec_t", "t_i32", "bytes_ref"],
        "t_void",
        builder.sequence(
            *bytes_copy("copy", k.bytes_str(v("text"))),
            k.call("st_change", v("st"), v("sec"), v("id"), k.m(v("copy"), "move", builder.tuple())),
        ),
    )
    k.dep(
        x,
        "st_del",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        builder.sequence(
            builder.match_of(
                k.call("st_find", v("st"), v("sec"), v("id")),
                "_",
                None,
                entry("none", k.ret()),
                entry("some", builder.sequence()),
            ),
            k.call("st_change_del", v("st"), v("sec"), v("id")),
        ),
    )
    k.dep(
        x,
        "st_count",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_usize",
        builder.return_(k.val(builder.field(builder.field(sec(v("sec")), "entries"), "len"), "t_usize")),
    )
    k.dep(
        x,
        "st_id_at",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_usize"],
        "t_i32",
        builder.return_(k.m(builder.field(sec(v("sec")), "entries"), "id_at", v("i"))),
    )
    k.dep(
        x,
        "st_text_at_in",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_usize"],
        "str_t",
        builder.sequence(
            *entries_of(v("sec")),
            with_text(v("ents"), k.m(v("ents"), "id_at", v("i")), lambda s_: k.ret(s_)),
        ),
    )
    k.dep(
        x,
        "st_next_id",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_i32",
        builder.sequence(
            *entries_of(v("sec")),
            builder.let("n", builder.field(v("ents"), "len")),
            k.if_(k.eq(v("n"), builder.number(0)), k.ret(k.i32(1))),
            builder.return_(k.add(k.m(v("ents"), "id_at", k.sub(v("n"), builder.number(1))), builder.number(1))),
        ),
    )

    def W(piece, *args):
        return J("jw_" + piece, v("w"), *args)

    k.dep(
        x,
        "st_serialize",
        ["st"],
        ["st_mut"],
        "t_void",
        builder.sequence(
            builder.let("w", J("jw_new", new_bytes())),
            W("object_begin"),
            k.for_(
                "s",
                k.num(0, "t_usize"),
                secs_count(),
                "secs",
                builder.let("sa", k.ref(sec_at(v("s")), "section")),
                W("key", key_of(v("sa"))),
                W("object_begin"),
                builder.let("ents", k.ref(builder.field(v("sa"), "entries"), "entries")),
                k.for_(
                    "i",
                    k.num(0, "t_usize"),
                    builder.field(v("ents"), "len"),
                    "ents",
                    builder.let("id", k.m(v("ents"), "id_at", v("i"))),
                    J("jw_key_int", v("w"), v("id")),
                    with_entry(v("ents"), v("id"), lambda b_: J("jw_text", v("w"), b_)),
                ),
                W("object_end"),
            ),
            k.for_(
                "j",
                k.num(0, "t_usize"),
                builder.field(st("extra"), "len"),
                "extra",
                builder.let("ex", k.ref(k.m(st("extra"), "at", v("j")), "extra")),
                W("key", k.bytes_str(builder.field(v("ex"), "key"))),
                J("jw_text", v("w"), builder.field(v("ex"), "value")),
            ),
            W("object_end"),
            k.set(st("doc"), J("jw_into", v("w"))),
        ),
    )
    k.dep(
        x,
        "st_commit",
        ["st"],
        ["st_mut"],
        "t_bool",
        builder.sequence(
            k.if_(k.eq(builder.field(st("changes"), "len"), builder.number(0)), k.ret(k.b(False))),
            # the borrows end with this block (the level's text its value), before the store is cleared and serialized
            builder.let(
                "lv",
                builder.module_builder.labeled(
                    "lv",
                    builder.sequence(
                        builder.let("w", J("jw_new", new_bytes())),
                        builder.let("chs", k.ref(st("changes"), "changes")),
                        W("array_begin"),
                        k.for_(
                            "i",
                            k.num(0, "t_usize"),
                            builder.field(v("chs"), "len"),
                            "chs",
                            builder.let("c", k.ref(k.m(v("chs"), "at", v("i")), "change")),
                            builder.let("sa", k.ref(sec(builder.field(v("c"), "sec")), "section")),
                            W("array_begin"),
                            W("string", key_of(v("sa"))),
                            W("int", builder.field(v("c"), "id")),
                            *[
                                builder.match_of(
                                    builder.field(v("c"), side),
                                    "t",
                                    None,
                                    entry("some", J("jw_text", v("w"), v("t"))),
                                    entry("none", W("null")),
                                )
                                for side in ["before", "after"]
                            ],
                            W("array_end"),
                        ),
                        W("array_end"),
                        builder.module_builder.return_to("lv", J("jw_into", v("w"))),
                    ),
                ),
            ),
            k.set(st("level"), k.m(v("lv"), "move", builder.tuple())),
            k.call("st_changes_clear", v("st")),
            k.call("st_serialize", v("st")),
            builder.return_(k.b(True)),
        ),
    )
    # The index of the registered section whose key is `key`, none for an unknown key.
    k.dep(
        x,
        "st_section_of",
        ["st", "key"],
        ["st_ref", "str_t"],
        "opt_sec_t",
        builder.sequence(
            k.for_(
                "s",
                k.num(0, "t_usize"),
                secs_count(),
                "secs",
                k.if_(
                    T("str_eq", v("key"), key_of(sec_at(v("s")))),
                    k.ret(k.call("opt_sec_some", k.call("sec_of", v("s")))),
                ),
            ),
            builder.return_(k.call("opt_sec_none")),
        ),
    )

    def ev():
        return next_event(k, builder, v("p"))

    def expect(kind, *then):
        """The parser's next event must be `kind` (anything else: a malformed text, a trap); `then` follows."""
        return builder.match_of(ev(), "ev", trap(builder), entry(kind, builder.sequence(*then)))

    k.dep(
        x,
        "st_level",
        ["st", "text", "redo"],
        ["st_mut", "bytes_ref", "t_bool"],
        "t_void",
        builder.sequence(
            # a level replaces the document: edits pending since the last commit are discarded, not recorded over it
            k.call("st_changes_clear", v("st")),
            builder.let("p", J("jp_new", v("text"))),
            expect("array_begin"),
            k.loop(
                "chs",
                builder.match_of(
                    ev(),
                    "ev",
                    trap(builder),
                    entry("array_end", k.brk("chs")),
                    entry(
                        "array_begin",
                        builder.sequence(
                            builder.let("sec", k.call("opt_sec_none")),
                            expect(
                                "string",
                                builder.module_builder.set(v("sec"), k.call("st_section_of", v("st"), v("ev"))),
                            ),
                            builder.let("id", k.i32(0)),
                            expect("number", builder.module_builder.set(v("id"), J("jr_int", v("ev")))),
                            # before, then after: the side the direction wants is kept (empty: null, the entry
                            # absent)
                            builder.let("val", new_bytes()),
                            k.if_else(
                                k.not_(v("redo")),
                                builder.sequence(
                                    builder.module_builder.set(v("val"), J("jp_value_or_null", v("p"))),
                                    J("jp_skip", v("p")),
                                ),
                                builder.sequence(
                                    J("jp_skip", v("p")),
                                    builder.module_builder.set(v("val"), J("jp_value_or_null", v("p"))),
                                ),
                            ),
                            builder.let("has", k.gt(builder.field(v("val"), "len"), builder.number(0))),
                            expect("array_end"),
                            # a change of a section nobody registered is not applied
                            builder.match_of(
                                v("sec"),
                                "s",
                                None,
                                entry(
                                    "some",
                                    k.if_else(
                                        v("has"),
                                        k.call(
                                            "st_set_raw",
                                            v("st"),
                                            v("s"),
                                            v("id"),
                                            k.m(v("val"), "move", builder.tuple()),
                                        ),
                                        builder.sequence(
                                            k.call(
                                                "st_remove_raw",
                                                v("st"),
                                                v("s"),
                                                v("id"),
                                            ),
                                            k.m(v("val"), "drop", builder.tuple()),
                                        ),
                                    ),
                                ),
                                entry("none", k.m(v("val"), "drop", builder.tuple())),
                            ),
                        ),
                    ),
                ),
            ),
            k.call("st_serialize", v("st")),
        ),
    )
    k.dep(
        x,
        "st_load",
        ["st", "text"],
        ["st_mut", "bytes_ref"],
        "t_void",
        builder.sequence(
            # Every entry there was is changed (it may be gone).
            k.for_(
                "s",
                k.num(0, "t_usize"),
                secs_count(),
                "clear",
                builder.let("sh", k.call("sec_of", v("s"))),
                k.loop(
                    "drop",
                    builder.let("n", k.call("st_count", v("st"), v("sh"))),
                    k.if_(k.eq(v("n"), builder.number(0)), k.brk("drop")),
                    k.call(
                        "st_remove_raw",
                        v("st"),
                        v("sh"),
                        k.call("st_id_at", v("st"), v("sh"), k.sub(v("n"), builder.number(1))),
                    ),
                ),
            ),
            k.m(st("extra"), "clear", builder.tuple()),
            k.call("st_changes_clear", v("st")),
            # an empty text is the empty document
            k.if_(
                k.eq(builder.field(v("text"), "len"), builder.number(0)),
                k.call("st_serialize", v("st")),
                k.ret(),
            ),
            builder.let("p", J("jp_new", v("text"))),
            expect("object_begin"),
            k.loop(
                "secs",
                builder.match_of(
                    ev(),
                    "ev",
                    trap(builder),
                    entry("object_end", k.brk("secs")),
                    entry(
                        "key",
                        builder.sequence(
                            builder.match_of(
                                k.call("st_section_of", v("st"), v("ev")),
                                "sec",
                                None,
                                entry(
                                    "none",
                                    # a section nobody registered: kept as it is
                                    builder.sequence(
                                        *bytes_copy("ka", v("ev")),
                                        builder.let("va", J("jp_value", v("p"))),
                                        k.m(
                                            st("extra"),
                                            "push",
                                            k.call(
                                                "extra_make",
                                                builder.record(
                                                    entry(
                                                        "key",
                                                        k.m(v("ka"), "move", builder.tuple()),
                                                    ),
                                                    entry(
                                                        "value",
                                                        k.m(v("va"), "move", builder.tuple()),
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
                                        k.loop(
                                            "ents",
                                            builder.match_of(
                                                ev(),
                                                "ev",
                                                trap(builder),
                                                entry("object_end", k.brk("ents")),
                                                entry(
                                                    "key",
                                                    builder.sequence(
                                                        builder.let("id", J("jr_int", v("ev"))),
                                                        builder.let("ev_text", J("jp_value", v("p"))),
                                                        k.call(
                                                            "st_set_raw",
                                                            v("st"),
                                                            v("sec"),
                                                            v("id"),
                                                            k.m(
                                                                v("ev_text"),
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
            k.call("st_serialize", v("st")),
        ),
    )
    k.dep(x, "st_doc_in", ["st"], ["st_ref"], "str_t", builder.return_(k.bytes_str(st("doc"))))
    k.dep(x, "st_level_text_in", ["st"], ["st_ref"], "str_t", builder.return_(k.bytes_str(st("level"))))
    k.dep(
        x,
        "st_changed_count",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_usize",
        builder.return_(k.val(builder.field(builder.field(sec(v("sec")), "changed"), "len"), "t_usize")),
    )
    k.dep(
        x,
        "st_changed_at",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_usize"],
        "t_i32",
        builder.return_(k.val(k.m(builder.field(sec(v("sec")), "changed"), "at", v("i")), "t_i32")),
    )
    k.dep(
        x,
        "st_changed_clear",
        ["st", "sec"],
        ["st_mut", "sec_t"],
        "t_void",
        k.m(builder.field(sec(v("sec")), "changed"), "clear", builder.tuple()),
    )
    # The exported operations over a borrow of an owner, each holding the store's guard for the call (StateKit).
    k.finish(x)

    # The texts leave the store as owned copies (a view into it would outlive the guard and dangle once the entry
    # changes).
    def copied(name, params, types, ret, value):
        k.dep(
            x,
            name,
            [params[0] + "_o"] + params[1:],
            ["st_sref"] + types[1:],
            ret,
            component.locked(builder, k, "st", v(params[0] + "_o"), "st", "ref", value, True),
        )

    copied(
        "st_get",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_bytes_t",
        builder.module_builder.labeled(
            "__g",
            builder.match_of(
                k.call("st_get_in", v("st"), v("sec"), v("id")),
                "t",
                None,
                entry(
                    "some",
                    builder.sequence(
                        *bytes_copy("c", v("t")),
                        builder.module_builder.return_to(
                            "__g", k.call("opt_bytes_some", k.m(v("c"), "move", builder.tuple()))
                        ),
                    ),
                ),
                entry("none", builder.module_builder.return_to("__g", k.call("opt_bytes_none"))),
            ),
        ),
    )
    for name, params, types in [
        ("st_text_at", ["st", "sec", "i"], ["st_ref", "sec_t", "t_usize"]),
        ("st_doc", ["st"], ["st_ref"]),
        ("st_level_text", ["st"], ["st_ref"]),
    ]:
        copied(
            name,
            params,
            types,
            "bytes_t",
            builder.module_builder.labeled(
                "__c",
                builder.sequence(
                    *bytes_copy("c", k.call(name + "_in", *[v(pn) for pn in params])),
                    builder.module_builder.return_to("__c", k.m(v("c"), "move", builder.tuple())),
                ),
            ),
        )
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
