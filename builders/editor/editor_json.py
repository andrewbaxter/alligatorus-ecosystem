"""editor-json.atz: the editor's JSON over json-wasm.atz (wat target): a writer appending to a `bytes` and a parser
over a `str` (editor-types.atz), the number conversions the browser provides (webidl-wasm.atz intrinsics) and the
value-level helpers the components share.

Writing: `jw_new(buf)` is a writer (owned, `jw_t`; `jw_mut` its borrow, which the `jw_*` take) appending compact JSON
to the `bytes` `buf`
(json-wasm's pieces: `object_begin()`, `key(s)`, `string(s)`, `int(n)`, `bool(b)`, `null()`, `array_begin()`,
`array_end()`, `object_end()`, each with the comma it needs); `jw_num(w, x)` writes an f64 (the shortest text
reading back as `x`); `jw_key_int(w, n)` writes an integer as a key; `jw_text(w, s)` writes the JSON value in the text
`s` (parsed and re-emitted: a stored entry into a document).

Reading: `jp_new(s)` is a parser (owned, `jp_t`; `jp_mut` its borrow) over the text `s`; its events (json-wasm's
`event`, read
with `match`: `key`, `string` and `number` carry a `str` of the content) come from `next_event` in the builders.
`jr_num(s)` reads a number's text (text-wasm.atz), `jr_int(s)` an integer's and `jr_bool(s)` a
boolean's; `jp_skip(p)` skips
the value after a key (one event, or a container
to its end); `jp_value(p, out)` writes the value after a key into the `bytes` `out` (emptied), and
`jp_value_or_null(p, out)` the same but false (and `out` empty) for `null`, else true. A malformed document traps where
read: the editor's documents are its own.
"""

from ..eco_mb import p
from .component import imports, record, trap, use
from ..memory import destructor
from . import component, editor_types
from ..wasm import text_wasm
from ..wasm.kit import Kit, library

FILE = "editor-json.atz"
# The widest text `f64_text` writes (the shortest round-trip form: at most 17 significant digits, a sign, a point
# and an exponent).

TYPE_EXPORTS = []
EXPORTS = [
    "jw_new",
    "jw_num",
    "jw_key_int",
    "jw_text",
    "jp_new",
    "jr_num",
    "jr_int",
    "jr_bool",
    "jp_skip",
    "jp_value",
    "jp_value_or_null",
]


def next_event(k, e, parser):
    """Builders: the next event of the parser `parser` (a `jp_t` value or borrow), for a `match`."""
    return k.m(e.fld(parser, "p"), "next", e.tup())


def expect(k, e, parser, kind, *then):
    """Builders: the parser's next event must be `kind` (anything else: a malformed text, a trap); the statements
    `then` follow, seeing the event's payload as `ev`."""
    from ..eco_mb import p as _p

    return e.match_of(
        next_event(k, e, parser), "ev", component.trap(e), _p(kind, e.seq(*then))
    )


def read_object(k, e, J, parser, cases):
    """Builders: statements reading the object the parser `parser` is at (its `object_begin` next): for each
    `(key, statements)` of `cases` (`key` a `str` expression), the statements read that key's value (`expect`);
    other keys' values are skipped. `J` calls editor-json's functions."""
    from ..eco_mb import p as _p

    def dispatch(remaining):
        if not remaining:
            return J("jp_skip", parser)
        key, stmts = remaining[0]
        return k.ifelse(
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
        ("json", "json-wasm.atz"),
        ("types", editor_types.FILE),
        ("destructor", destructor.FILE),
        ("webidl", "webidl-wasm.atz"),
        ("text", text_wasm.FILE),
        ("record", component.RECORD_FILE),
    )
    x.append(e.let("t_pv", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_void"))))
    use(
        e,
        x,
        "types",
        ["t_pu8", "str_t", "str_of", "bytes_t", "bytes_raw", "bytes_mut", "bytes_new"],
    )
    # the reader over a text and the sink into a byte vec, the parser and the writer over them
    for f in ["read", "new", "free"]:
        x.append(e.let("sr_" + f, e.fld(e.fld(e.v("json"), "slice_reader"), f)))
    x.append(e.let("vw_write", e.fld(e.fld(e.v("json"), "vec_writer"), "write")))
    x.append(
        e.let(
            "jpar",
            e.call(
                e.fld(e.v("json"), "parser"),
                e.rec(p("name", e.s("slice")), p("read", e.v("sr_read"))),
            ),
        )
    )
    for f in ["type", "raw", "new"]:
        x.append(e.let("jpar_" + f, e.fld(e.v("jpar"), f)))
    x.append(
        e.let(
            "jwr",
            e.call(
                e.fld(e.v("json"), "writer"),
                e.rec(p("name", e.s("vec")), p("write", e.v("vw_write"))),
            ),
        )
    )
    x.append(e.let("jw_t", e.fld(e.v("jwr"), "type")))
    x.append(e.let("jw_raw", e.fld(e.v("jwr"), "raw")))
    x.append(e.let("jw_mut", e.fld(e.v("jwr"), "mut")))
    x.append(e.let("jw_make", e.fld(e.v("jwr"), "new")))
    # the reader's block, owned: freed with the parser over it
    x.append(
        e.let(
            "rd_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    p("under", e.v("t_pv")),
                    p("destroy", e.stage(e.call(e.lower(e.v("sr_free")), e.v("self")))),
                ),
            ),
        )
    )
    x.append(e.let("rd_t", e.fld(e.v("rd_r"), "type")))
    x.append(e.let("rd_own", e.fld(e.v("rd_r"), "own")))
    record(e, x, "jp", [("p", "jpar_type"), ("rd", "rd_t")])
    v = e.v

    def pnext():
        return k.m(e.fld(v("p"), "p"), "next", e.tup())

    def w(piece, *args):
        return k.m(v("w"), piece, args[0] if len(args) == 1 else e.tup(*args))

    k.dep(
        x,
        "jw_new",
        ["buf"],
        ["bytes_mut"],
        "jw_t",
        # the writer keeps the buffer's raw pointer: the caller keeps the buffer while the writer lives
        e.ret(
            e.mb.as_(
                e.call(k.lo("jw_make"), k.m(v("buf"), "raw", e.tup())), k.lo("jw_t")
            )
        ),
    )
    # The number's shortest text (text-wasm.atz, in a buffer of the call's own), then the writer's `number`.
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

    # An integer as a key: text-wasm.atz's digits.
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
                    p("null", w("null", e.tup())),
                    p("bool", w("bool", v("ev"))),
                    p("number", w("number", v("ev"))),
                    p("string", w("string", v("ev"))),
                    p("key", w("key", v("ev"))),
                    p(
                        "object_begin",
                        e.seq(
                            w("object_begin", e.tup()),
                            e.mb.set(v("depth"), k.add(v("depth"), e.n(1))),
                        ),
                    ),
                    p(
                        "object_end",
                        e.seq(
                            w("object_end", e.tup()),
                            e.mb.set(v("depth"), k.sub(v("depth"), e.n(1))),
                        ),
                    ),
                    p(
                        "array_begin",
                        e.seq(
                            w("array_begin", e.tup()),
                            e.mb.set(v("depth"), k.add(v("depth"), e.n(1))),
                        ),
                    ),
                    p(
                        "array_end",
                        e.seq(
                            w("array_end", e.tup()),
                            e.mb.set(v("depth"), k.sub(v("depth"), e.n(1))),
                        ),
                    ),
                ),
                k.if_(k.le(v("depth"), e.n(0)), k.brk(label)),
            ),
        ]

    k.dep(
        x,
        "jp_new",
        ["s"],
        ["str_t"],
        "jp_t",
        e.seq(
            e.let(
                "rd",
                e.mb.as_(
                    k.dcall("sr_new", e.fld(v("s"), "data"), e.fld(v("s"), "len")),
                    k.lo("rd_own"),
                ),
            ),
            # the parser keeps the block's raw pointer; the record made below owns both, the block outliving the parser
            e.let(
                "pr",
                e.mb.as_(
                    e.call(k.lo("jpar_new"), k.m(v("rd"), "raw", e.tup())),
                    k.lo("jpar_type"),
                ),
            ),
            e.ret(
                k.call(
                    "jp_make",
                    e.rec(
                        p("p", k.m(v("pr"), "move", e.tup())),
                        p("rd", k.m(v("rd"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    k.dep(
        x,
        "jw_text",
        ["w", "s"],
        ["jw_mut", "str_t"],
        "t_void",
        e.seq(e.let("p", k.dcall("jp_new", v("s"))), *replay("value")),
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
    # An integer's text (a sign and decimal digits) read here (text-wasm.atz): the editor's ids and counts need no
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
        ["s"],
        ["str_t"],
        "t_bool",
        e.seq(
            e.let("p", k.dcall("jp_new", v("s"))),
            e.let("r", k.b(False)),
            expect(k, e, v("p"), "bool", k.set(v("r"), v("ev"))),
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
        ["p", "out"],
        ["jp_mut", "bytes_mut"],
        "t_void",
        e.seq(
            k.m(v("out"), "clear", e.tup()),
            e.let("w", k.dcall("jw_new", v("out"))),
            *replay("value")
        ),
    )
    # The value's first event decides: `null` is absent; anything else is written after its first piece.
    k.dep(
        x,
        "jp_value_or_null",
        ["p", "out"],
        ["jp_mut", "bytes_mut"],
        "t_bool",
        e.seq(
            k.m(v("out"), "clear", e.tup()),
            e.let("w", k.dcall("jw_new", v("out"))),
            e.let("depth", k.i32(0)),
            e.match_of(
                pnext(),
                "ev",
                None,
                p("end", trap(e)),
                p("error", trap(e)),
                p("null", k.ret(k.b(False))),
                p("bool", w("bool", v("ev"))),
                p("number", w("number", v("ev"))),
                p("string", w("string", v("ev"))),
                p("key", trap(e)),
                p(
                    "object_begin",
                    e.seq(w("object_begin", e.tup()), e.mb.set(v("depth"), e.n(1))),
                ),
                p("object_end", trap(e)),
                p(
                    "array_begin",
                    e.seq(w("array_begin", e.tup()), e.mb.set(v("depth"), e.n(1))),
                ),
                p("array_end", trap(e)),
            ),
            k.if_(k.gt(v("depth"), e.n(0)), *replay_rest("rest")),
            e.ret(k.b(True)),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
