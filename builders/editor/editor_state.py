"""editor-state.atz: an editor's document, kept in the ide's undo history (wat target; dependencies; the ecosystem's
records, vecs, maps and editor-types.atz's `str` and `bytes`).

The document is one JSON object of sections, each an object of entries keyed by an entry id (a positive i32 as
text), each entry any JSON value: `{"<section>": {"<id>": <entry>, ...}, ...}`. Each component of an editor owns a
section (registered with the key the editor gives it) and keeps its entries as JSON text in the store; the store is
the one truth, and a component rebuilds what it shows from the entries that changed.

The store is an owned record (`st_t`; `st_raw` the raw handle, `st_ref`/`st_mut` its borrow types: every operation
takes the store as a shared or mutable borrow, destructor.atz): `st_new()` makes one (owned) (it owns its sections,
entries, changes, texts; dropping it frees everything). A section holds its entries in a map from id to text
(map-wasm.atz, which owns the texts), their ids in a sorted vec (`order`), the iteration order, the changed ids
(sorted) and an index from id to its change since the last commit (`pending`).
`st_section(st, key)` registers a section (a constant `str` key) and is its index. `st_put(st, sec, id, text)` sets
entry `id` to the bytes of the `bytes` buffer `text` (copied) and `st_del(st, sec, id)` removes it;
`st_get(st, sec, id)` is `some` of the entry's text (a `str` view into the store, valid until the entry changes) or
`none` (`opt_str`: option.atz over `str`). `st_count(st, sec)`, `st_id_at(st, sec, i)` and `st_text_at(st, sec, i)`
walk a section's entries in id order, and `st_next_id(st, sec)` is one past its largest id (1 for an empty section).

Every put and delete since the last commit is one change of the document: `st_commit(st)` serializes the document
and an undo level holding each changed entry before and after (`[["<section>", <id>, <before or null>, <after or
null>], ...]`), and is 1 when there was anything to commit (the editor then hands `st_level_text(st)` to `doc_edit`;
`st_doc(st)` is the serialized document, both `str` views). `st_level(st, text, redo)` applies a level handed back by
undo (the `before`s) or redo (the `after`s), and `st_load(st, text)` replaces everything with a document's text
(empty text: an empty document); both re-serialize the document. Sections in a document that no component
registered are kept as they are.

Every entry that a put, delete, level or load touches is listed as changed in its section until the component
takes the list: `st_changed_count(st, sec)`, `st_changed_at(st, sec, i)` (an id, ascending; the entry may be gone),
`st_changed_clear(st, sec)`. An entry's text is never empty (a JSON value has a byte), so an empty `bytes` stands
for an absent `before`/`after` in a change."""

from ..collections import record_wasm
from ..eco_mb import p
from ..target_mb import fn_of
from . import editor_json, editor_types
from .editor_json import next_event
from ..wasm.kit import Kit, library, stack

FILE = "editor-state.atz"

TYPE_EXPORTS = ["st_t", "st_raw", "st_ref", "st_mut"]
EXPORTS = [
    "st_new",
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


def _record(e, x, name, fields):
    """A record type `name` over `fields` (name, type binding): binds `<name>_t/_own/_raw/_make`."""
    x.append(
        e.let(
            name + "_r",
            e.call(e.fld(e.v("record"), "type"), e.rec(p("fields", e.rec(*[p(f, e.v(t)) for f, t in fields])))),
        )
    )
    for f in ["t", "raw", "ref", "mut"]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_r"), "type" if f == "t" else f)))
    x.append(e.let(name + "_make", e.fld(e.v(name + "_r"), "new")))
    return [name + "_" + f for f in ["t", "raw", "ref", "mut", "make"]]


def _vec(e, x, name, elem):
    """A vec type `name` of `elem` (a type binding): binds `<name>_t/_own/_raw/_new`."""
    x.append(e.let(name + "_r", e.call(e.fld(e.v("vec"), "type"), e.v(elem))))
    for f in ["t", "own", "raw", "new", "ref", "mut"]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_r"), "type" if f == "t" else f)))
    return [name + "_" + f for f in ["t", "own", "raw", "new", "ref", "mut"]]


def _map(e, x, name, key, value):
    """A map type `name` from `key` to `value` (type bindings): binds `<name>_t/_own/_raw/_new`."""
    x.append(e.let(name + "_r", e.call(e.fld(e.v("map"), "type"), e.tup(e.v(key), e.v(value)))))
    for f in ["t", "own", "raw", "new", "ref", "mut"]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_r"), "type" if f == "t" else f)))
    return [name + "_" + f for f in ["t", "own", "raw", "new", "ref", "mut"]]


def _imports(e, x):
    x.append(e.let("record", e.import_local("record", record_wasm.FILE)))
    x.append(e.let("vec", e.import_local("vec", "vec-wasm.atz")))
    x.append(e.let("map", e.import_local("map", "map-wasm.atz")))
    x.append(e.let("option", e.import_local("option", "option-wasm.atz")))
    x.append(e.let("types", e.import_local("types", editor_types.FILE)))


def module(e):
    k = Kit(e)

    def level1(x):
        _imports(e, x)
        for n in editor_types.EXPORTS:
            x.append(e.let(n, e.fld(e.v("types"), n)))
        names = list(editor_types.EXPORTS)
        names += _record(
            e, x, "change", [("sec", "t_i32"), ("id", "t_i32"), ("before", "bytes_t"), ("after", "bytes_t")]
        )
        names += _record(e, x, "extra", [("key", "bytes_t"), ("value", "bytes_t")])
        x.append(e.let("opt_str_r", e.call(e.fld(e.v("option"), "type"), e.v("str_t"))))
        for f in ["t", "some", "none"]:
            x.append(e.let("opt_str_" + f, e.fld(e.v("opt_str_r"), "type" if f == "t" else f)))
        return names + ["opt_str_t", "opt_str_some", "opt_str_none"]

    def level2(x):
        _imports(e, x)
        names = []
        names += _map(e, x, "entries", "t_i32", "bytes_t")
        names += _vec(e, x, "changes", "change_t")
        names += _vec(e, x, "extras", "extra_t")
        names += _map(e, x, "pending", "t_i32", "t_i32")
        return names

    def level3(x):
        _imports(e, x)
        return _record(
            e,
            x,
            "section",
            [
                ("key", "bytes_t"),
                ("entries", "entries_t"),
                ("order", "ints_t"),
                ("changed", "ints_t"),
                ("pending", "pending_t"),
            ],
        )

    def level4(x):
        _imports(e, x)
        return _vec(e, x, "sections", "section_t")

    def level5(x):
        _imports(e, x)
        return _record(
            e,
            x,
            "st",
            [
                ("sections", "sections_t"),
                ("changes", "changes_t"),
                ("doc", "bytes_t"),
                ("level", "bytes_t"),
                ("extra", "extras_t"),
            ],
        )

    x, names = stack(e, k, [level1, level2, level3, level4, level5])
    x.append(e.let("json", e.import_local("json", editor_json.FILE)))
    x.append(e.let("types", e.import_local("types", editor_types.FILE)))
    k.text(x, "st_null", "null")
    v = e.v

    def J(f, *args):
        return k.lib("json", f, *args)

    def T(f, *args):
        return k.lib("types", f, *args)

    def st(name):
        return e.fld(v("st"), name)

    def sec(i):
        """Section `i` of the store (a borrow of the record)."""
        return k.m(st("sections"), "at", i)

    def order_of(s, kind="ref"):
        """Statements binding `order` to section `s`'s sorted ids (a shared borrow, or `mut`)."""
        return [e.let("order", getattr(k, kind)(e.fld(sec(s), "order"), "ints"))]

    def entries_of(s, kind="ref"):
        """Statements binding `ents` to section `s`'s entries map (a shared borrow, or `mut`)."""
        return [e.let("ents", getattr(k, kind)(e.fld(sec(s), "entries"), "entries"))]

    def new_bytes():
        return k.call("bytes_new", e.tup())

    def bytes_copy(name, src):
        """Statements binding `name` to a new owned buffer holding the bytes of the `str` `src`."""
        return [e.let(name, new_bytes()), k.m(v(name), "extend", src)]

    def trap():
        return e.call(fn_of(e, e.lower(e.fld(e.v("wasm"), "trap"))), e.tup())

    def with_text(ents, id_, use):
        """A statement running `use(s)` with `s` the text of entry `id_` in the map `ents` as a `str` (an entry the
        order lists is in the map: a missing one traps). The arms are statements: a handle value merged through a
        match comes out as its representation."""
        return e.match_of(
            k.m(ents, "get", id_),
            "pl",
            None,
            p("some", use(k.bytes_str(e.mb.field(v("pl"), e.n(0))))),
            p("none", trap()),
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
            e.ret(
                k.call(
                    "st_make",
                    e.rec(
                        *[p(f, k.m(v(f), "move", e.tup())) for f in ["sections", "changes", "doc", "level", "extra"]]
                    ),
                )
            ),
        ),
    )
    k.dep(
        x,
        "st_section",
        ["st", "key"],
        ["st_mut", "str_t"],
        "t_i32",
        e.seq(
            e.let("i", secs_count()),
            e.let("entries", k.call("entries_new", e.tup())),
            e.let("order", k.call("ints_new", e.tup())),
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
                        p("order", k.m(v("order"), "move", e.tup())),
                        p("changed", k.m(v("changed"), "move", e.tup())),
                        p("pending", k.m(v("pending"), "move", e.tup())),
                    ),
                ),
            ),
            e.ret(v("i")),
        ),
    )

    def key_of(sa):
        return k.bytes_str(e.fld(sa, "key"))

    # The index of entry `id` in the section's order (ids ascending), or, when missing, -(insertion index) - 1.
    k.dep(
        x,
        "st_find",
        ["st", "sec", "id"],
        ["st_ref", "t_i32", "t_i32"],
        "t_i32",
        e.seq(*order_of(v("sec")), e.ret(T("ints_find", v("order"), v("id")))),
    )
    k.dep(
        x,
        "st_mark",
        ["st", "sec", "id"],
        ["st_mut", "t_i32", "t_i32"],
        "t_void",
        e.seq(
            e.let("ch", k.mut(e.fld(sec(v("sec")), "changed"), "ints")),
            e.let("i", T("ints_find", v("ch"), v("id"))),
            k.if_(k.lt(v("i"), e.n(0)), k.m(v("ch"), "insert", e.tup(k.sub(k.neg(v("i")), e.n(1)), v("id")))),
        ),
    )
    # Sets entry `id` to `text` (a buffer the store takes), or removes it when `has` is 0; marks it changed.
    k.dep(
        x,
        "st_set_raw",
        ["st", "sec", "id", "has", "text"],
        ["st_mut", "t_i32", "t_i32", "t_i32", "bytes_t"],
        "t_void",
        e.seq(
            e.let("i", k.dcall("st_find", v("st"), v("sec"), v("id"))),
            k.dcall("st_mark", v("st"), v("sec"), v("id")),
            *entries_of(v("sec"), "mut"),
            *order_of(v("sec"), "mut"),
            # Both branches take the buffer (a binding moved on one path must be moved on every path): the removal
            # drops it.
            k.ifelse(
                k.eq(v("has"), e.n(0)),
                e.seq(
                    k.if_(
                        k.ge(v("i"), e.n(0)),
                        e.seq(e.let("gone", k.m(v("ents"), "remove", v("id")))),
                        k.m(v("order"), "remove", v("i")),
                    ),
                    e.seq(e.let("unused", k.m(v("text"), "move", e.tup()))),
                ),
                e.seq(
                    k.m(v("ents"), "put", e.tup(v("id"), k.m(v("text"), "move", e.tup()))),
                    k.if_(
                        k.lt(v("i"), e.n(0)), k.m(v("order"), "insert", e.tup(k.sub(k.neg(v("i")), e.n(1)), v("id")))
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "st_get",
        ["st", "sec", "id"],
        ["st_ref", "t_i32", "t_i32"],
        "opt_str_t",
        e.seq(
            *entries_of(v("sec")),
            e.match_of(
                k.m(v("ents"), "get", v("id")),
                "pl",
                None,
                p("some", k.ret(k.call("opt_str_some", k.bytes_str(e.mb.field(v("pl"), e.n(0)))))),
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
            k.for_("s", 0, secs_count(), "secs", k.m(e.fld(sec(v("s")), "pending"), "clear", e.tup())),
            k.m(st("changes"), "clear", e.tup()),
        ),
    )
    # Records a change of entry `id` (its text before the first change since the last commit, and after), then sets
    # it (`has` 0: removes it; `text` is taken).
    k.dep(
        x,
        "st_change",
        ["st", "sec", "id", "has", "text"],
        ["st_mut", "t_i32", "t_i32", "t_i32", "bytes_t"],
        "t_void",
        e.seq(
            e.let("found", k.i32(-1)),
            # each borrow of the store is held in its own block, so the calls on `st` between them see no live borrow
            e.seq(
                e.let("pending", k.ref(e.fld(sec(v("sec")), "pending"), "pending")),
                e.match_of(
                    k.m(v("pending"), "get", v("id")),
                    "pl",
                    None,
                    p("some", e.mb.set(v("found"), e.mb.field(v("pl"), e.n(0)))),
                    p("none", e.seq()),
                ),
            ),
            k.if_(
                k.lt(v("found"), e.n(0)),
                # The text before the first change (empty when the entry is new) goes into the new change record.
                e.let("old", new_bytes()),
                e.match_of(
                    k.dcall("st_get", v("st"), v("sec"), v("id")),
                    "o",
                    None,
                    p("some", k.m(v("old"), "extend", v("o"))),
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
                                p("before", k.m(v("old"), "move", e.tup())),
                                p("after", k.call("bytes_new", e.tup())),
                            ),
                        ),
                    ),
                    e.mb.set(v("found"), k.sub(e.fld(v("chs"), "len"), e.n(1))),
                ),
                e.seq(
                    e.let("pending", k.mut(e.fld(sec(v("sec")), "pending"), "pending")),
                    k.m(v("pending"), "put", e.tup(v("id"), v("found"))),
                ),
            ),
            e.seq(
                e.let("chs", k.mut(st("changes"), "changes")),
                e.let("c3", k.mut(k.m(v("chs"), "at", v("found")), "change")),
                k.m(e.fld(v("c3"), "after"), "clear", e.tup()),
                k.if_(k.ne(v("has"), e.n(0)), k.m(e.fld(v("c3"), "after"), "extend", k.bytes_str(v("text")))),
            ),
            k.dcall("st_set_raw", v("st"), v("sec"), v("id"), v("has"), k.m(v("text"), "move", e.tup())),
        ),
    )
    k.dep(
        x,
        "st_put",
        ["st", "sec", "id", "text"],
        ["st_mut", "t_i32", "t_i32", "bytes_ref"],
        "t_void",
        e.seq(
            *bytes_copy("copy", k.bytes_str(v("text"))),
            k.dcall("st_change", v("st"), v("sec"), v("id"), k.i32(1), k.m(v("copy"), "move", e.tup())),
        ),
    )
    k.dep(
        x,
        "st_del",
        ["st", "sec", "id"],
        ["st_mut", "t_i32", "t_i32"],
        "t_void",
        e.seq(
            k.if_(k.lt(k.dcall("st_find", v("st"), v("sec"), v("id")), e.n(0)), k.ret()),
            k.dcall("st_change", v("st"), v("sec"), v("id"), k.i32(0), new_bytes()),
        ),
    )
    k.dep(
        x, "st_count", ["st", "sec"], ["st_ref", "t_i32"], "t_i32", e.ret(e.fld(e.fld(sec(v("sec")), "order"), "len"))
    )
    k.dep(
        x,
        "st_id_at",
        ["st", "sec", "i"],
        ["st_ref", "t_i32", "t_i32"],
        "t_i32",
        e.ret(k.m(e.fld(sec(v("sec")), "order"), "at", v("i"))),
    )
    k.dep(
        x,
        "st_text_at",
        ["st", "sec", "i"],
        ["st_ref", "t_i32", "t_i32"],
        "str_t",
        e.seq(
            *entries_of(v("sec")),
            with_text(v("ents"), k.m(e.fld(sec(v("sec")), "order"), "at", v("i")), lambda s_: k.ret(s_)),
        ),
    )
    k.dep(
        x,
        "st_next_id",
        ["st", "sec"],
        ["st_ref", "t_i32"],
        "t_i32",
        e.seq(
            *order_of(v("sec")),
            e.let("n", e.fld(v("order"), "len")),
            k.if_(k.eq(v("n"), e.n(0)), k.ret(k.i32(1))),
            e.ret(k.add(k.m(v("order"), "at", k.sub(v("n"), e.n(1))), e.n(1))),
        ),
    )

    def W(piece, *args):
        return k.m(v("w"), piece, args[0] if len(args) == 1 else e.tup(*args))

    k.dep(
        x,
        "st_serialize",
        ["st"],
        ["st_mut"],
        "t_void",
        e.seq(
            e.let("d", k.mut(st("doc"), "bytes")),
            k.m(v("d"), "clear", e.tup()),
            e.let("w", J("jw_new", v("d"))),
            W("object_begin"),
            k.for_(
                "s",
                0,
                secs_count(),
                "secs",
                e.let("sa", k.ref(sec(v("s")), "section")),
                W("key", key_of(v("sa"))),
                W("object_begin"),
                e.let("ents", k.ref(e.fld(v("sa"), "entries"), "entries")),
                e.let("order", k.ref(e.fld(v("sa"), "order"), "ints")),
                k.for_(
                    "i",
                    0,
                    e.fld(v("order"), "len"),
                    "ents",
                    e.let("id", k.m(v("order"), "at", v("i"))),
                    J("jw_key_int", v("w"), v("id")),
                    with_text(v("ents"), v("id"), lambda s_: J("jw_text", v("w"), s_)),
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
                J("jw_text", v("w"), k.bytes_str(e.fld(v("ex"), "value"))),
            ),
            W("object_end"),
        ),
    )
    k.dep(
        x,
        "st_commit",
        ["st"],
        ["st_mut"],
        "t_i32",
        e.seq(
            k.if_(k.eq(e.fld(st("changes"), "len"), e.n(0)), k.ret(k.i32(0))),
            # the borrows end with this block, before the store is cleared and serialized
            e.seq(
                e.let("lv", k.mut(st("level"), "bytes")),
                k.m(v("lv"), "clear", e.tup()),
                e.let("w", J("jw_new", v("lv"))),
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
                        k.ifelse(
                            k.eq(e.fld(e.fld(v("c"), side), "len"), e.n(0)),
                            W("null"),
                            J("jw_text", v("w"), k.bytes_str(e.fld(v("c"), side))),
                        )
                        for side in ["before", "after"]
                    ],
                    W("array_end"),
                ),
                W("array_end"),
            ),
            k.dcall("st_changes_clear", v("st")),
            k.dcall("st_serialize", v("st")),
            e.ret(k.i32(1)),
        ),
    )
    # The index of the registered section whose key is `key`, or -1.
    k.dep(
        x,
        "st_section_of",
        ["st", "key"],
        ["st_ref", "str_t"],
        "t_i32",
        e.seq(
            k.for_(
                "s",
                0,
                secs_count(),
                "secs",
                k.if_(k.ne(T("str_eq", v("key"), key_of(sec(v("s")))), e.n(0)), k.ret(v("s"))),
            ),
            e.ret(k.i32(-1)),
        ),
    )

    def ev():
        return next_event(k, e, v("p"))

    def expect(kind, *then):
        """The parser's next event must be `kind` (anything else: a malformed text, a trap); `then` follows."""
        return e.match_of(ev(), "ev", trap(), p(kind, e.seq(*then)))

    k.dep(
        x,
        "st_level",
        ["st", "text", "redo"],
        ["st_mut", "str_t", "t_i32"],
        "t_void",
        e.seq(
            e.let("p", J("jp_new", v("text"))),
            expect("array_begin"),
            k.loop(
                "chs",
                e.match_of(
                    ev(),
                    "ev",
                    trap(),
                    p("array_end", k.brk("chs")),
                    p(
                        "array_begin",
                        e.seq(
                            e.let("sec", k.i32(-1)),
                            expect("string", e.mb.set(v("sec"), k.dcall("st_section_of", v("st"), v("ev")))),
                            e.let("id", k.i32(0)),
                            expect("number", e.mb.set(v("id"), J("jr_int", v("ev")))),
                            # before, then after: the side the direction wants is kept
                            e.let("val", new_bytes()),
                            e.let("has", k.i32(0)),
                            k.ifelse(
                                k.eq(v("redo"), e.n(0)),
                                e.seq(
                                    e.mb.set(v("has"), J("jp_value_or_null", v("p"), v("val"))),
                                    J("jp_skip", v("p")),
                                ),
                                e.seq(
                                    J("jp_skip", v("p")),
                                    e.mb.set(v("has"), J("jp_value_or_null", v("p"), v("val"))),
                                ),
                            ),
                            expect("array_end"),
                            # a change of a section nobody registered is not applied
                            k.ifelse(
                                k.ge(v("sec"), e.n(0)),
                                k.dcall(
                                    "st_set_raw", v("st"), v("sec"), v("id"), v("has"), k.m(v("val"), "move", e.tup())
                                ),
                                e.seq(e.let("unused", k.m(v("val"), "move", e.tup()))),
                            ),
                        ),
                    ),
                ),
            ),
            k.dcall("st_serialize", v("st")),
        ),
    )
    k.dep(
        x,
        "st_load",
        ["st", "text"],
        ["st_mut", "str_t"],
        "t_void",
        e.seq(
            # Every entry there was is changed (it may be gone).
            k.for_(
                "s",
                0,
                secs_count(),
                "clear",
                k.loop(
                    "drop",
                    e.let("n", k.dcall("st_count", v("st"), v("s"))),
                    k.if_(k.eq(v("n"), e.n(0)), k.brk("drop")),
                    k.dcall(
                        "st_set_raw",
                        v("st"),
                        v("s"),
                        k.dcall("st_id_at", v("st"), v("s"), k.sub(v("n"), e.n(1))),
                        k.i32(0),
                        new_bytes(),
                    ),
                ),
            ),
            k.m(st("extra"), "clear", e.tup()),
            k.dcall("st_changes_clear", v("st")),
            # an empty text is the empty document
            k.if_(k.eq(e.fld(v("text"), "len"), e.n(0)), k.dcall("st_serialize", v("st")), k.ret()),
            e.let("p", J("jp_new", v("text"))),
            expect("object_begin"),
            k.loop(
                "secs",
                e.match_of(
                    ev(),
                    "ev",
                    trap(),
                    p("object_end", k.brk("secs")),
                    p(
                        "key",
                        e.seq(
                            e.let("sec", k.dcall("st_section_of", v("st"), v("ev"))),
                            k.ifelse(
                                k.lt(v("sec"), e.n(0)),
                                # a section nobody registered: kept as it is
                                e.seq(
                                    *bytes_copy("ka", v("ev")),
                                    e.let("va", new_bytes()),
                                    J("jp_value", v("p"), v("va")),
                                    k.m(
                                        st("extra"),
                                        "push",
                                        k.call(
                                            "extra_make",
                                            e.rec(
                                                p("key", k.m(v("ka"), "move", e.tup())),
                                                p("value", k.m(v("va"), "move", e.tup())),
                                            ),
                                        ),
                                    ),
                                ),
                                e.seq(
                                    expect("object_begin"),
                                    k.loop(
                                        "ents",
                                        e.match_of(
                                            ev(),
                                            "ev",
                                            trap(),
                                            p("object_end", k.brk("ents")),
                                            p(
                                                "key",
                                                e.seq(
                                                    e.let("id", J("jr_int", v("ev"))),
                                                    e.let("ev_text", new_bytes()),
                                                    J("jp_value", v("p"), v("ev_text")),
                                                    k.dcall(
                                                        "st_set_raw",
                                                        v("st"),
                                                        v("sec"),
                                                        v("id"),
                                                        k.i32(1),
                                                        k.m(v("ev_text"), "move", e.tup()),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            k.dcall("st_serialize", v("st")),
        ),
    )
    k.dep(x, "st_doc", ["st"], ["st_ref"], "str_t", e.ret(k.bytes_str(st("doc"))))
    k.dep(x, "st_level_text", ["st"], ["st_ref"], "str_t", e.ret(k.bytes_str(st("level"))))
    k.dep(
        x,
        "st_changed_count",
        ["st", "sec"],
        ["st_ref", "t_i32"],
        "t_i32",
        e.ret(e.fld(e.fld(sec(v("sec")), "changed"), "len")),
    )
    k.dep(
        x,
        "st_changed_at",
        ["st", "sec", "i"],
        ["st_ref", "t_i32", "t_i32"],
        "t_i32",
        e.ret(k.m(e.fld(sec(v("sec")), "changed"), "at", v("i"))),
    )
    k.dep(
        x,
        "st_changed_clear",
        ["st", "sec"],
        ["st_mut", "t_i32"],
        "t_void",
        k.m(e.fld(sec(v("sec")), "changed"), "clear", e.tup()),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
