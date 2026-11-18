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
its index, which nothing but `st_section` makes). `st_put(st, sec, id, text)` sets
entry `id` to the bytes of the `bytes` buffer `text` (copied) and `st_del(st, sec, id)` removes it;
`st_get(st, sec, id)` is `some` of a copy of the entry's text (owned `bytes`) or `none`. `st_count(st, sec)`,
`st_id_at(st, sec, i)` and `st_text_at(st, sec, i)` (a copy) walk a section's entries in id order, and `st_next_id(st,
sec)` is one past its largest id (1 for an empty section).

Every put and delete since the last commit is one change of the document: `st_commit(st)` serializes the document
and an undo level holding each changed entry before and after (`[["<section>", <id>, <before or null>, <after or
null>], ...]`), and is true when there was anything to commit (the editor then hands `st_level_text(st)` to `doc_edit`;
`st_doc(st)` is the serialized document, both copies; `st_doc_addr(st)` (a `ptr(u8)`)/`st_doc_len(st)` are where
the document's bytes are, for the app's export to merman's host, which reads them before the store changes).
`st_level(st, text, redo)` applies a level handed back by undo (the `before`s) or redo (the `after`s), and `st_load(st,
text)` replaces everything with a document's text (empty text: an empty document; `text` a borrowed `bytes`, both); both
re-serialize the document. Sections in a document that no component registered are kept as they are.

Every entry that a put, delete, level or load touches is listed as changed in its section until the component
takes the list: `st_changed_count(st, sec)`, `st_changed_at(st, sec, i)` (an id, ascending; the entry may be gone),
`st_changed_clear(st, sec)`."""

from .component import imports, map_, record, trap, use, vec
from ..eco_mb import p
from . import component, editor_json, editor_types
from .editor_json import next_event
from ..wasm.kit import library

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
    "st_doc_addr",
    "st_doc_len",
    "st_level_text",
    "st_changed_count",
    "st_changed_at",
    "st_changed_clear",
]


def module(e):
    k = component.StateKit(e, "st", LOCKED)
    x = []
    k.bind(x)
    imports(
        e,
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
    use(e, x, "types", editor_types.EXPORTS)
    # a section's handle: its index viewed as its own type (only `st_section` makes one)
    x.append(e.let("sec_h", e.call(e.fld(e.v("handle"), "type"), e.v("t_i32"))))
    for f_ in ["t", "of", "raw"]:
        x.append(e.let("sec_" + f_, e.fld(e.v("sec_h"), "type" if f_ == "t" else f_)))
    x.append(e.let("opt_sec_r", e.call(e.fld(e.v("option"), "type"), e.v("sec_t"))))
    for f_, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("opt_sec_" + f_, e.fld(e.v("opt_sec_r"), g)))
    # an entry's text in a change, none when the entry is absent on that side
    x.append(e.let("opt_bytes_r", e.call(e.fld(e.v("option"), "type"), e.v("bytes_t"))))
    for f_, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("opt_bytes_" + f_, e.fld(e.v("opt_bytes_r"), g)))
    record(
        e,
        x,
        "change",
        [
            ("sec", "sec_t"),
            ("id", "t_i32"),
            ("before", "opt_bytes_t"),
            ("after", "opt_bytes_t"),
        ],
    )
    record(e, x, "extra", [("key", "bytes_t"), ("value", "bytes_t")])
    x.append(e.let("opt_str_r", e.call(e.fld(e.v("option"), "type"), e.v("str_t"))))
    for f in ["t", "some", "none"]:
        x.append(e.let("opt_str_" + f, e.fld(e.v("opt_str_r"), "type" if f == "t" else f)))
    vec(e, x, "entries", "bytes_t", lib="idmap")
    vec(e, x, "changes", "change_t")
    vec(e, x, "extras", "extra_t")
    map_(e, x, "pending", "t_i32", "t_i32")
    record(
        e,
        x,
        "section",
        [
            ("key", "bytes_t"),
            ("entries", "entries_t"),
            ("changed", "ints_t"),
            ("pending", "pending_t"),
        ],
    )
    vec(e, x, "sections", "section_t")
    # The store: an owned record of its fields in a cell, shared (component.shared_record); the operations below
    # are over the record (`<op>_in`), the exported ones over a borrow of an owner, holding the store's guard
    component.shared_record(e, x, "st", ST_FIELDS)
    k.text(x, "st_null", "null")
    v = e.v

    def J(f, *args):
        return k.lib("json", f, *args)

    def T(f, *args):
        return k.lib("types", f, *args)

    def st(name):
        return e.fld(v("st"), name)

    def sec_at(i):
        """Section `i` (an index) of the store (a borrow of the record)."""
        return k.m(st("sections"), "at", i)

    def sec(h):
        """The section of the handle `h`."""
        return sec_at(k.call("sec_raw", h))

    def entries_of(s, kind="ref"):
        """Statements binding `ents` to section `s`'s entries map (a shared borrow, or `mut`)."""
        return [e.let("ents", getattr(k, kind)(e.fld(sec(s), "entries"), "entries"))]

    def new_bytes():
        return k.call("bytes_new", e.tup())

    def bytes_copy(name, src):
        """Statements binding `name` to a new owned buffer holding the bytes of the `str` `src`."""
        return [e.let(name, new_bytes()), k.m(v(name), "extend", src)]

    def with_text(ents, id_, use):
        """A statement running `use(s)` with `s` the text of entry `id_` in the map `ents` as a `str` (an entry the
        order lists is in the map: a missing one traps). The arms are statements: a handle value merged through a
        match comes out as its representation."""
        return e.match_of(
            k.m(ents, "get", id_),
            "pl",
            None,
            p("some", use(k.bytes_str(k.at(v("pl"), 0)))),
            p("none", trap(e)),
        )

    def with_entry(ents, id_, use):
        """A statement running `use(b)` with `b` the `bytes` of entry `id_` in the map `ents` (its place there; a
        missing entry traps)."""
        return e.match_of(
            k.m(ents, "get", id_),
            "pl",
            None,
            p("some", use(k.at(v("pl"), 0))),
            p("none", trap(e)),
        )

    def secs_count():
        return e.fld(st("sections"), "len")

    k.dep(
        x,
        "st_new",
        [],
        [],
        "st_t",
        e.seq(
            e.let("sections", k.call("sections_new", e.tup())),
            e.let("changes", k.call("changes_new", e.tup())),
            e.let("doc", new_bytes()),
            e.let("level", new_bytes()),
            e.let("extra", k.call("extras_new", e.tup())),
            e.ret(component.shared_new(e, k, "st", [(f, k.m(v(f), "move", e.tup())) for f, _ in ST_FIELDS])),
        ),
    )
    k.dep(
        x,
        "st_share",
        ["st"],
        ["st_sref"],
        "st_t",
        e.ret(e.call(k.lo("st_clone"), v("st"))),
    )
    k.dep(
        x,
        "st_section",
        ["st", "key"],
        ["st_mut", "str_t"],
        "sec_t",
        e.seq(
            e.let("i", secs_count()),
            e.let("entries", k.call("entries_new", e.tup())),
            e.let("changed", k.call("ints_new", e.tup())),
            e.let("pending", k.call("pending_new", e.tup())),
            # the section keeps its own copy of the key: the caller's text may not outlive the store
            e.let("keyb", k.call("bytes_new", e.tup())),
            k.m(v("keyb"), "extend", v("key")),
            k.m(
                st("sections"),
                "push",
                k.call(
                    "section_make",
                    e.rec(
                        p("key", k.m(v("keyb"), "move", e.tup())),
                        p("entries", k.m(v("entries"), "move", e.tup())),
                        p("changed", k.m(v("changed"), "move", e.tup())),
                        p("pending", k.m(v("pending"), "move", e.tup())),
                    ),
                ),
            ),
            e.ret(k.call("sec_of", v("i"))),
        ),
    )

    def key_of(sa):
        return k.bytes_str(e.fld(sa, "key"))

    # The index of entry `id` in the section's order (ids ascending), none when missing.
    k.dep(
        x,
        "st_find",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_i32_t",
        e.seq(*entries_of(v("sec")), e.ret(k.m(v("ents"), "index_of", v("id")))),
    )
    k.dep(
        x,
        "st_mark",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        e.seq(
            e.let("ch", k.mut(e.fld(sec(v("sec")), "changed"), "ints")),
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
        e.seq(
            k.call("st_mark", v("st"), v("sec"), v("id")),
            *entries_of(v("sec"), "mut"),
            k.m(v("ents"), "put", e.tup(v("id"), k.m(v("text"), "move", e.tup()))),
        ),
    )
    # Removes entry `id` (nothing for a missing one); marks it changed.
    k.dep(
        x,
        "st_remove_raw",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        e.seq(
            k.call("st_mark", v("st"), v("sec"), v("id")),
            *entries_of(v("sec"), "mut"),
            e.seq(e.let("gone", k.m(v("ents"), "remove", v("id")))),
        ),
    )
    k.dep(
        x,
        "st_get_in",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_str_t",
        e.seq(
            *entries_of(v("sec")),
            e.match_of(
                k.m(v("ents"), "get", v("id")),
                "pl",
                None,
                p(
                    "some",
                    k.ret(k.call("opt_str_some", k.bytes_str(k.at(v("pl"), 0)))),
                ),
                p("none", k.ret(k.call("opt_str_none", e.tup()))),
            ),
        ),
    )
    k.dep(
        x,
        "st_changes_clear",
        ["st"],
        ["st_mut"],
        "t_void",
        e.seq(
            k.for_(
                "s",
                0,
                secs_count(),
                "secs",
                k.m(e.fld(sec_at(v("s")), "pending"), "clear", e.tup()),
            ),
            k.m(st("changes"), "clear", e.tup()),
        ),
    )

    def change_recorded(after_text, apply):
        """Statements recording a change of entry `id` (its text before the first change since the last commit, and
        after: `after_text`, a `str` or none), then applying it (`apply`)."""
        return [
            e.let("found", k.call("opt_i32_none")),
            # each borrow of the store is held in its own block, so the calls on `st` between them see no live borrow
            e.seq(
                e.let("pending", k.ref(e.fld(sec(v("sec")), "pending"), "pending")),
                e.match_of(
                    k.m(v("pending"), "get", v("id")),
                    "pl",
                    None,
                    p(
                        "some",
                        e.mb.set(
                            v("found"),
                            k.call("opt_i32_some", k.at(v("pl"), 0)),
                        ),
                    ),
                    p("none", e.seq()),
                ),
            ),
            e.let("at", k.i32(0)),
            e.match_of(
                v("found"),
                "f",
                None,
                p("some", e.mb.set(v("at"), v("f"))),
                p(
                    "none",
                    e.seq(
                        # The text before the first change (none when the entry is new) goes into the new change
                        # record.
                        e.let("old", k.call("opt_bytes_none")),
                        e.match_of(
                            k.call("st_get_in", v("st"), v("sec"), v("id")),
                            "o",
                            None,
                            p(
                                "some",
                                e.seq(
                                    *bytes_copy("ob", v("o")),
                                    e.mb.set(
                                        v("old"),
                                        k.call(
                                            "opt_bytes_some",
                                            k.m(v("ob"), "move", e.tup()),
                                        ),
                                    ),
                                ),
                            ),
                            p("none", e.seq()),
                        ),
                        e.seq(
                            e.let("chs", k.mut(st("changes"), "changes")),
                            k.m(
                                v("chs"),
                                "push",
                                k.call(
                                    "change_make",
                                    e.rec(
                                        p("sec", v("sec")),
                                        p("id", v("id")),
                                        p("before", v("old")),
                                        p("after", k.call("opt_bytes_none")),
                                    ),
                                ),
                            ),
                            e.mb.set(v("at"), k.sub(e.fld(v("chs"), "len"), e.n(1))),
                        ),
                        e.seq(
                            e.let(
                                "pending",
                                k.mut(e.fld(sec(v("sec")), "pending"), "pending"),
                            ),
                            k.m(v("pending"), "put", e.tup(v("id"), v("at"))),
                        ),
                    ),
                ),
            ),
            e.seq(
                e.let("chs", k.mut(st("changes"), "changes")),
                e.let("c3", k.mut(k.m(v("chs"), "at", v("at")), "change")),
                *(
                    [
                        *bytes_copy("ab", after_text),
                        k.set(
                            e.fld(v("c3"), "after"),
                            k.call("opt_bytes_some", k.m(v("ab"), "move", e.tup())),
                        ),
                    ]
                    if after_text is not None
                    else [k.set(e.fld(v("c3"), "after"), k.call("opt_bytes_none"))]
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
        e.seq(
            *change_recorded(
                k.bytes_str(v("text")),
                k.call(
                    "st_set_raw",
                    v("st"),
                    v("sec"),
                    v("id"),
                    k.m(v("text"), "move", e.tup()),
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
        e.seq(*change_recorded(None, k.call("st_remove_raw", v("st"), v("sec"), v("id")))),
    )
    k.dep(
        x,
        "st_put",
        ["st", "sec", "id", "text"],
        ["st_mut", "sec_t", "t_i32", "bytes_ref"],
        "t_void",
        e.seq(
            *bytes_copy("copy", k.bytes_str(v("text"))),
            k.call("st_change", v("st"), v("sec"), v("id"), k.m(v("copy"), "move", e.tup())),
        ),
    )
    k.dep(
        x,
        "st_del",
        ["st", "sec", "id"],
        ["st_mut", "sec_t", "t_i32"],
        "t_void",
        e.seq(
            e.match_of(
                k.call("st_find", v("st"), v("sec"), v("id")),
                "_",
                None,
                p("none", k.ret()),
                p("some", e.seq()),
            ),
            k.call("st_change_del", v("st"), v("sec"), v("id")),
        ),
    )
    k.dep(
        x,
        "st_count",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_i32",
        e.ret(e.fld(e.fld(sec(v("sec")), "entries"), "len")),
    )
    k.dep(
        x,
        "st_id_at",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_i32"],
        "t_i32",
        e.ret(k.m(e.fld(sec(v("sec")), "entries"), "id_at", v("i"))),
    )
    k.dep(
        x,
        "st_text_at_in",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_i32"],
        "str_t",
        e.seq(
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
        e.seq(
            *entries_of(v("sec")),
            e.let("n", e.fld(v("ents"), "len")),
            k.if_(k.eq(v("n"), e.n(0)), k.ret(k.i32(1))),
            e.ret(k.add(k.m(v("ents"), "id_at", k.sub(v("n"), e.n(1))), e.n(1))),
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
        e.seq(
            e.let("w", J("jw_new", new_bytes())),
            W("object_begin"),
            k.for_(
                "s",
                0,
                secs_count(),
                "secs",
                e.let("sa", k.ref(sec_at(v("s")), "section")),
                W("key", key_of(v("sa"))),
                W("object_begin"),
                e.let("ents", k.ref(e.fld(v("sa"), "entries"), "entries")),
                k.for_(
                    "i",
                    0,
                    e.fld(v("ents"), "len"),
                    "ents",
                    e.let("id", k.m(v("ents"), "id_at", v("i"))),
                    J("jw_key_int", v("w"), v("id")),
                    with_entry(v("ents"), v("id"), lambda b_: J("jw_text", v("w"), b_)),
                ),
                W("object_end"),
            ),
            k.for_(
                "j",
                0,
                e.fld(st("extra"), "len"),
                "extra",
                e.let("ex", k.ref(k.m(st("extra"), "at", v("j")), "extra")),
                W("key", k.bytes_str(e.fld(v("ex"), "key"))),
                J("jw_text", v("w"), e.fld(v("ex"), "value")),
            ),
            W("object_end"),
            k.set(st("doc"), J("jw_bytes", v("w"))),
        ),
    )
    k.dep(
        x,
        "st_commit",
        ["st"],
        ["st_mut"],
        "t_bool",
        e.seq(
            k.if_(k.eq(e.fld(st("changes"), "len"), e.n(0)), k.ret(k.b(False))),
            # the borrows end with this block (the level's text its value), before the store is cleared and serialized
            e.let(
                "lv",
                e.mb.labeled(
                    "lv",
                    e.seq(
                        e.let("w", J("jw_new", new_bytes())),
                        e.let("chs", k.ref(st("changes"), "changes")),
                        W("array_begin"),
                        k.for_(
                            "i",
                            0,
                            e.fld(v("chs"), "len"),
                            "chs",
                            e.let("c", k.ref(k.m(v("chs"), "at", v("i")), "change")),
                            e.let("sa", k.ref(sec(e.fld(v("c"), "sec")), "section")),
                            W("array_begin"),
                            W("string", key_of(v("sa"))),
                            W("int", e.fld(v("c"), "id")),
                            *[
                                e.match_of(
                                    e.fld(v("c"), side),
                                    "t",
                                    None,
                                    p("some", J("jw_text", v("w"), v("t"))),
                                    p("none", W("null")),
                                )
                                for side in ["before", "after"]
                            ],
                            W("array_end"),
                        ),
                        W("array_end"),
                        e.mb.return_to("lv", J("jw_bytes", v("w"))),
                    ),
                ),
            ),
            k.set(st("level"), k.m(v("lv"), "move", e.tup())),
            k.call("st_changes_clear", v("st")),
            k.call("st_serialize", v("st")),
            e.ret(k.b(True)),
        ),
    )
    # The index of the registered section whose key is `key`, none for an unknown key.
    k.dep(
        x,
        "st_section_of",
        ["st", "key"],
        ["st_ref", "str_t"],
        "opt_sec_t",
        e.seq(
            k.for_(
                "s",
                0,
                secs_count(),
                "secs",
                k.if_(
                    T("str_eq", v("key"), key_of(sec_at(v("s")))),
                    k.ret(k.call("opt_sec_some", k.call("sec_of", v("s")))),
                ),
            ),
            e.ret(k.call("opt_sec_none")),
        ),
    )

    def ev():
        return next_event(k, e, v("p"))

    def expect(kind, *then):
        """The parser's next event must be `kind` (anything else: a malformed text, a trap); `then` follows."""
        return e.match_of(ev(), "ev", trap(e), p(kind, e.seq(*then)))

    k.dep(
        x,
        "st_level",
        ["st", "text", "redo"],
        ["st_mut", "bytes_ref", "t_bool"],
        "t_void",
        e.seq(
            # a level replaces the document: edits pending since the last commit are discarded, not recorded over it
            k.call("st_changes_clear", v("st")),
            e.let("p", J("jp_new", v("text"))),
            expect("array_begin"),
            k.loop(
                "chs",
                e.match_of(
                    ev(),
                    "ev",
                    trap(e),
                    p("array_end", k.brk("chs")),
                    p(
                        "array_begin",
                        e.seq(
                            e.let("sec", k.call("opt_sec_none")),
                            expect(
                                "string",
                                e.mb.set(v("sec"), k.call("st_section_of", v("st"), v("ev"))),
                            ),
                            e.let("id", k.i32(0)),
                            expect("number", e.mb.set(v("id"), J("jr_int", v("ev")))),
                            # before, then after: the side the direction wants is kept (empty: null, the entry
                            # absent)
                            e.let("val", new_bytes()),
                            k.if_else(
                                k.not_(v("redo")),
                                e.seq(
                                    e.mb.set(v("val"), J("jp_value_or_null", v("p"))),
                                    J("jp_skip", v("p")),
                                ),
                                e.seq(
                                    J("jp_skip", v("p")),
                                    e.mb.set(v("val"), J("jp_value_or_null", v("p"))),
                                ),
                            ),
                            e.let("has", k.gt(e.fld(v("val"), "len"), e.n(0))),
                            expect("array_end"),
                            # a change of a section nobody registered is not applied
                            e.match_of(
                                v("sec"),
                                "s",
                                None,
                                p(
                                    "some",
                                    k.if_else(
                                        v("has"),
                                        k.call(
                                            "st_set_raw",
                                            v("st"),
                                            v("s"),
                                            v("id"),
                                            k.m(v("val"), "move", e.tup()),
                                        ),
                                        e.seq(
                                            k.call(
                                                "st_remove_raw",
                                                v("st"),
                                                v("s"),
                                                v("id"),
                                            ),
                                            k.m(v("val"), "drop", e.tup()),
                                        ),
                                    ),
                                ),
                                p("none", k.m(v("val"), "drop", e.tup())),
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
        e.seq(
            # Every entry there was is changed (it may be gone).
            k.for_(
                "s",
                0,
                secs_count(),
                "clear",
                e.let("sh", k.call("sec_of", v("s"))),
                k.loop(
                    "drop",
                    e.let("n", k.call("st_count", v("st"), v("sh"))),
                    k.if_(k.eq(v("n"), e.n(0)), k.brk("drop")),
                    k.call(
                        "st_remove_raw",
                        v("st"),
                        v("sh"),
                        k.call("st_id_at", v("st"), v("sh"), k.sub(v("n"), e.n(1))),
                    ),
                ),
            ),
            k.m(st("extra"), "clear", e.tup()),
            k.call("st_changes_clear", v("st")),
            # an empty text is the empty document
            k.if_(
                k.eq(e.fld(v("text"), "len"), e.n(0)),
                k.call("st_serialize", v("st")),
                k.ret(),
            ),
            e.let("p", J("jp_new", v("text"))),
            expect("object_begin"),
            k.loop(
                "secs",
                e.match_of(
                    ev(),
                    "ev",
                    trap(e),
                    p("object_end", k.brk("secs")),
                    p(
                        "key",
                        e.seq(
                            e.match_of(
                                k.call("st_section_of", v("st"), v("ev")),
                                "sec",
                                None,
                                p(
                                    "none",
                                    # a section nobody registered: kept as it is
                                    e.seq(
                                        *bytes_copy("ka", v("ev")),
                                        e.let("va", J("jp_value", v("p"))),
                                        k.m(
                                            st("extra"),
                                            "push",
                                            k.call(
                                                "extra_make",
                                                e.rec(
                                                    p(
                                                        "key",
                                                        k.m(v("ka"), "move", e.tup()),
                                                    ),
                                                    p(
                                                        "value",
                                                        k.m(v("va"), "move", e.tup()),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                p(
                                    "some",
                                    e.seq(
                                        expect("object_begin"),
                                        k.loop(
                                            "ents",
                                            e.match_of(
                                                ev(),
                                                "ev",
                                                trap(e),
                                                p("object_end", k.brk("ents")),
                                                p(
                                                    "key",
                                                    e.seq(
                                                        e.let("id", J("jr_int", v("ev"))),
                                                        e.let("ev_text", J("jp_value", v("p"))),
                                                        k.call(
                                                            "st_set_raw",
                                                            v("st"),
                                                            v("sec"),
                                                            v("id"),
                                                            k.m(
                                                                v("ev_text"),
                                                                "move",
                                                                e.tup(),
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
    k.dep(x, "st_doc_in", ["st"], ["st_ref"], "str_t", e.ret(k.bytes_str(st("doc"))))
    k.dep(x, "st_level_text_in", ["st"], ["st_ref"], "str_t", e.ret(k.bytes_str(st("level"))))
    k.dep(
        x,
        "st_changed_count",
        ["st", "sec"],
        ["st_ref", "sec_t"],
        "t_i32",
        e.ret(e.fld(e.fld(sec(v("sec")), "changed"), "len")),
    )
    k.dep(
        x,
        "st_changed_at",
        ["st", "sec", "i"],
        ["st_ref", "sec_t", "t_i32"],
        "t_i32",
        e.ret(k.m(e.fld(sec(v("sec")), "changed"), "at", v("i"))),
    )
    k.dep(
        x,
        "st_changed_clear",
        ["st", "sec"],
        ["st_mut", "sec_t"],
        "t_void",
        k.m(e.fld(sec(v("sec")), "changed"), "clear", e.tup()),
    )
    # The exported operations over a borrow of an owner, each holding the store's guard for the call (StateKit).
    k.finish(x)

    # The texts leave the store as owned copies (a view into it would outlive the guard and dangle once the entry
    # changes), but the serialized document's address and length, which the app hands to merman's host (the foreign
    # boundary) while the store is unchanged.
    def copied(name, params, types, ret, value):
        k.dep(
            x,
            name,
            [params[0] + "_o"] + params[1:],
            ["st_sref"] + types[1:],
            ret,
            component.locked(e, k, "st", v(params[0] + "_o"), "st", "ref", value, True),
        )

    copied(
        "st_get",
        ["st", "sec", "id"],
        ["st_ref", "sec_t", "t_i32"],
        "opt_bytes_t",
        e.mb.labeled(
            "__g",
            e.match_of(
                k.call("st_get_in", v("st"), v("sec"), v("id")),
                "t",
                None,
                p(
                    "some",
                    e.seq(
                        *bytes_copy("c", v("t")),
                        e.mb.return_to("__g", k.call("opt_bytes_some", k.m(v("c"), "move", e.tup()))),
                    ),
                ),
                p("none", e.mb.return_to("__g", k.call("opt_bytes_none"))),
            ),
        ),
    )
    for name, params, types in [
        ("st_text_at", ["st", "sec", "i"], ["st_ref", "sec_t", "t_i32"]),
        ("st_doc", ["st"], ["st_ref"]),
        ("st_level_text", ["st"], ["st_ref"]),
    ]:
        copied(
            name,
            params,
            types,
            "bytes_t",
            e.mb.labeled(
                "__c",
                e.seq(
                    *bytes_copy("c", k.call(name + "_in", *[v(pn) for pn in params])),
                    e.mb.return_to("__c", k.m(v("c"), "move", e.tup())),
                ),
            ),
        )
    for name, part, ty in [("st_doc_addr", "data", "t_pu8"), ("st_doc_len", "len", "t_i32")]:
        copied(name, ["st"], ["st_ref"], ty, e.fld(k.call("st_doc_in", v("st")), part))
    return library(e, x, TYPE_EXPORTS, EXPORTS)
