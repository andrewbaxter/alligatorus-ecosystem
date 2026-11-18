"""editor-json.atz: the editor's JSON over json-llvm.atz (llvm target): a writer owning the `bytes` it appends to and a
parser borrowing the `bytes` it reads (editor-types.atz), the number conversions (text-llvm.atz) and the value-level
helpers the components share.

Writing: `jw_new(b)` is a writer (owned, json-llvm's `vec_writer`; `jw_mut` its borrow, which the `jw_*` take)
appending compact JSON to the `bytes` `b`, moved into it; the writer keeps them until it drops: `written(e, w)` in the
builders is the buffer in place (a borrow, while the writer lives) and `jw_bytes(w)` an owned copy. The pieces are
json-llvm's, each with the comma it needs: `jw_object_begin(w)`, `jw_key(w, s)`, `jw_string(w, s)` (`s` a `str`),
`jw_int(w, n)`, `jw_bool(w, b)`, `jw_null(w)`, `jw_array_begin(w)`, `jw_array_end(w)`, `jw_object_end(w)`; `jw_num(w,
x)` writes an f64 (the shortest text reading back as `x`); `jw_key_int(w, n)` writes an integer as a key; `jw_text(w,
t)` writes the JSON value in the `bytes` `t` (parsed and re-emitted: a stored entry into a document).

Reading: `jp_new(t)` is a parser (owned, json-llvm's `bytes_parser`; `jp_mut` its borrow) over the `bytes` `t`,
which it holds a shared loan on while it lives; its events (json-llvm's `event`, read with `match`: `key`, `string`
and `number` carry a `str` of the content) come from `jp_next(p)` (`next_event` in the builders). `jr_num(s)` reads a
number's text (text-llvm.atz) and `jr_int(s)` an integer's (`s` a `str`), `jr_bool(t)` the boolean document in the
`bytes` `t`; `jp_skip(p)` skips the value after a key (one event, or a container to its end); `jp_value(p)` is the
value after a key as new `bytes`, and `jp_value_or_null(p)` the same but empty for `null` (a JSON value's text is
never empty). A malformed document traps where read: the editor's documents are its own.
"""

from ..eco_mb import p
from .component import imports, trap, use
from . import component, editor_types
from ..wasm import text_llvm
from ..llvm.kit import Kit
from ..wasm.kit import library

FILE = "editor-json.atz"

# json-llvm's writer pieces the components write with (each `jw_<piece>`).
PIECES = ["null", "bool", "int", "string", "key", "object_begin", "object_end", "array_begin", "array_end"]

TYPE_EXPORTS = []
EXPORTS = [
    "jw_new",
    *["jw_" + piece for piece in PIECES],
    "jw_num",
    "jw_key_int",
    "jw_text",
    "jw_bytes",
    "jp_new",
    "jp_next",
    "jr_num",
    "jr_int",
    "jr_bool",
    "jp_skip",
    "jp_value",
    "jp_value_or_null",
]


def next_event(k, e, parser):
    """Builders: the next event of the parser `parser` (a `jp_t` value or borrow), for a `match`."""
    return k.lib("json", "jp_next", parser)


def written(e, w):
    """Builders: the bytes the writer `w` (a writer or its borrow) wrote into, in place (its buffer's mutable borrow,
    live while the writer is)."""
    return e.fld(w, "ctx")


def expect(k, e, parser, kind, *then):
    """Builders: the parser's next event must be `kind` (anything else: a malformed text, a trap); the statements
    `then` follow, seeing the event's payload as `ev`."""
    from ..eco_mb import p as _p

    return e.match_of(next_event(k, e, parser), "ev", component.trap(e), _p(kind, e.seq(*then)))


def read_object(k, e, J, parser, cases):
    """Builders: statements reading the object the parser `parser` is at (its `object_begin` next): for each
    `(key, statements)` of `cases` (`key` a `str` expression), the statements read that key's value (`expect`);
    other keys' values are skipped. `J` calls editor-json's functions."""
    from ..eco_mb import p as _p

    def dispatch(remaining):
        if not remaining:
            return J("jp_skip", parser)
        key, stmts = remaining[0]
        return k.if_else(
            k.lib("types", "str_eq", e.v("ev"), key),
            e.seq(*stmts),
            dispatch(remaining[1:]),
        )

    return [
        expect(k, e, parser, "object_begin"),
        k.loop(
            "fields",
            e.match_of(
                next_event(k, e, parser),
                "ev",
                component.trap(e),
                _p("object_end", k.brk("fields")),
                _p("key", dispatch(list(cases))),
            ),
        ),
    ]


def read_array(k, e, parser, label, kind, *per_element):
    """Builders: statements reading the array the parser is at (its `array_begin` next) whose elements all start
    with the event `kind` (`number`, `string`, `array_begin` or `object_begin`): `per_element` run for each element
    after that event, seeing its payload as `ev` (a number's or string's text; a container's is the unit, and they
    read the rest of the element). Another kind of element traps."""
    from ..eco_mb import p as _p

    return [
        expect(k, e, parser, "array_begin"),
        k.loop(
            label,
            e.match_of(
                next_event(k, e, parser),
                "ev",
                component.trap(e),
                _p("array_end", k.brk(label)),
                _p(kind, e.seq(*per_element)),
            ),
        ),
    ]


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    imports(
        e,
        x,
        ("json", "json-llvm.atz"),
        ("types", editor_types.FILE),
        ("text", text_llvm.FILE),
    )
    use(e, x, "types", ["str_t", "str_of", "bytes_t", "bytes_ref", "bytes_mut", "bytes_new"])
    # the parser holding a shared loan on the bytes it reads, the writer owning the bytes it appends to
    for f in ["type", "mut", "new", "next"]:
        x.append(e.let("jp_" + f, e.fld(e.fld(e.v("json"), "bytes_parser"), f)))
    for f in ["type", "ref", "mut", "new", *PIECES, "number"]:
        x.append(e.let("jw_" + f, e.fld(e.fld(e.v("json"), "vec_writer"), f)))
    v = e.v

    def pnext():
        return k.call("jp_next", v("p"))

    def w(piece, *args):
        return k.call("jw_" + piece, v("w"), *args)

    k.dep(
        x,
        "jw_num",
        ["w", "x"],
        ["jw_mut", "t_f64"],
        "t_void",
        e.seq(
            e.let("b", k.call("bytes_new", e.tup())),
            w("number", k.lib("text", "f64_text", k.mut(v("b"), "bytes"), v("x"))),
        ),
    )

    # A copy of what the writer wrote (json-llvm's writer keeps its buffer until it drops).
    k.dep(
        x,
        "jw_bytes",
        ["w"],
        ["jw_ref"],
        "bytes_t",
        e.seq(
            e.let("c", k.call("bytes_new", e.tup())),
            k.m(v("c"), "extend", k.bytes_str(written(e, v("w")))),
            e.ret(k.m(v("c"), "move", e.tup())),
        ),
    )
    # An integer as a key: text-llvm.atz's digits.
    k.dep(
        x,
        "jw_key_int",
        ["w", "n"],
        ["jw_mut", "t_i32"],
        "t_void",
        e.seq(
            e.let("b", k.call("bytes_new", e.tup())),
            w("key", k.lib("text", "int_text", k.mut(v("b"), "bytes"), v("n"))),
        ),
    )

    def replay(label):
        """Statements copying the events of the parser `p` into the writer `w` up to the end of the value the next
        event starts (a container to its matching end); `end` or `error` trap (a malformed text).
        """
        return [e.let("depth", k.i32(0)), *replay_rest(label)]

    def replay_rest(label):
        """Statements copying events into `w` until `depth` (an i32 binding, the containers open) returns to 0."""
        return [
            k.loop(
                label,
                e.match_of(
                    pnext(),
                    "ev",
                    None,
                    p("end", trap(e)),
                    p("error", trap(e)),
                    p("null", w("null")),
                    p("bool", w("bool", v("ev"))),
                    p("number", w("number", v("ev"))),
                    p("string", w("string", v("ev"))),
                    p("key", w("key", v("ev"))),
                    p(
                        "object_begin",
                        e.seq(
                            w("object_begin"),
                            e.mb.set(v("depth"), k.add(v("depth"), e.n(1))),
                        ),
                    ),
                    p(
                        "object_end",
                        e.seq(
                            w("object_end"),
                            e.mb.set(v("depth"), k.sub(v("depth"), e.n(1))),
                        ),
                    ),
                    p(
                        "array_begin",
                        e.seq(
                            w("array_begin"),
                            e.mb.set(v("depth"), k.add(v("depth"), e.n(1))),
                        ),
                    ),
                    p(
                        "array_end",
                        e.seq(
                            w("array_end"),
                            e.mb.set(v("depth"), k.sub(v("depth"), e.n(1))),
                        ),
                    ),
                ),
                k.if_(k.le(v("depth"), e.n(0)), k.brk(label)),
            ),
        ]

    k.dep(
        x,
        "jw_text",
        ["w", "t"],
        ["jw_mut", "bytes_ref"],
        "t_void",
        e.seq(e.let("p", k.call("jp_new", v("t"))), *replay("value")),
    )
    k.dep(
        x,
        "jr_num",
        ["s"],
        ["str_t"],
        "t_f64",
        e.seq(
            e.let("r", k.f64(0.0)),
            e.match_of(
                k.lib("text", "f64_parse", v("s")),
                "pv",
                None,
                p("some", e.mb.set(v("r"), v("pv"))),
                p("none", trap(e)),
            ),
            e.ret(v("r")),
        ),
    )
    # An integer's text (a sign and decimal digits) read here (text-llvm.atz): the editor's ids and counts need no
    # browser; other text is malformed input and traps.
    k.dep(
        x,
        "jr_int",
        ["s"],
        ["str_t"],
        "t_i32",
        e.seq(
            e.let("r", k.i32(0)),
            e.match_of(
                k.lib("text", "int_parse", v("s")),
                "pv",
                None,
                p("some", e.mb.set(v("r"), v("pv"))),
                p("none", trap(e)),
            ),
            e.ret(v("r")),
        ),
    )
    k.dep(
        x,
        "jr_bool",
        ["t"],
        ["bytes_ref"],
        "t_bool",
        e.seq(
            e.let("p", k.call("jp_new", v("t"))),
            e.let("r", k.b(False)),
            e.match_of(pnext(), "ev", trap(e), p("bool", k.set(v("r"), v("ev")))),
            e.ret(v("r")),
        ),
    )
    k.dep(
        x,
        "jp_skip",
        ["p"],
        ["jp_mut"],
        "t_void",
        e.seq(
            e.let("depth", k.i32(0)),
            k.loop(
                "skip",
                e.match_of(
                    pnext(),
                    "ev",
                    None,
                    p("end", trap(e)),
                    p("error", trap(e)),
                    p("null", e.seq()),
                    p("bool", e.seq()),
                    p("number", e.seq()),
                    p("string", e.seq()),
                    p("key", e.seq()),
                    p("object_begin", e.mb.set(v("depth"), k.add(v("depth"), e.n(1)))),
                    p("object_end", e.mb.set(v("depth"), k.sub(v("depth"), e.n(1)))),
                    p("array_begin", e.mb.set(v("depth"), k.add(v("depth"), e.n(1)))),
                    p("array_end", e.mb.set(v("depth"), k.sub(v("depth"), e.n(1)))),
                ),
                k.if_(k.le(v("depth"), e.n(0)), k.brk("skip")),
            ),
        ),
    )
    k.dep(
        x,
        "jp_value",
        ["p"],
        ["jp_mut"],
        "bytes_t",
        e.seq(
            e.let("w", k.call("jw_new", k.call("bytes_new", e.tup()))),
            *replay("value"),
            e.ret(k.call("jw_bytes", v("w"))),
        ),
    )
    # The value's first event decides: `null` is absent (nothing written); anything else is written after its first
    # piece.
    k.dep(
        x,
        "jp_value_or_null",
        ["p"],
        ["jp_mut"],
        "bytes_t",
        e.seq(
            e.let("w", k.call("jw_new", k.call("bytes_new", e.tup()))),
            e.let("depth", k.i32(0)),
            e.match_of(
                pnext(),
                "ev",
                None,
                p("end", trap(e)),
                p("error", trap(e)),
                p("null", e.seq()),
                p("bool", w("bool", v("ev"))),
                p("number", w("number", v("ev"))),
                p("string", w("string", v("ev"))),
                p("key", trap(e)),
                p(
                    "object_begin",
                    e.seq(w("object_begin"), e.mb.set(v("depth"), e.n(1))),
                ),
                p("object_end", trap(e)),
                p(
                    "array_begin",
                    e.seq(w("array_begin"), e.mb.set(v("depth"), e.n(1))),
                ),
                p("array_end", trap(e)),
            ),
            k.if_(k.gt(v("depth"), e.n(0)), *replay_rest("rest")),
            e.ret(k.call("jw_bytes", v("w"))),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
