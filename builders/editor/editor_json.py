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
`jr_num(s)` reads a number's text (the browser's `Number`) and `jr_int(s)` an integer's (here); `jp_skip(p)` skips
the value after a key (one event, or a container
to its end); `jp_value(p, out)` writes the value after a key into the `bytes` `out` (emptied), and
`jp_value_or_null(p, out)` the same but 0 (and `out` empty) for `null`, else 1. A malformed document traps where
read: the editor's documents are its own.
"""

from ..collections import record_wasm
from ..eco_mb import p
from ..memory import destructor
from ..target_mb import fn_of
from . import editor_types
from ..wasm.kit import Kit, library, stack

FILE = "editor-json.atz"
# The widest text `num_format` gives (ECMAScript's shortest round-trip form: at most 17 significant digits, a sign, a
# point and an exponent).
NUM_TEXT_MAX = 32

TYPE_EXPORTS = []
EXPORTS = [
    "jw_new",
    "jw_num",
    "jw_key_int",
    "jw_text",
    "jp_new",
    "jr_num",
    "jr_int",
    "jp_skip",
    "jp_value",
    "jp_value_or_null",
]
HOOKS = ["num_format", "num_parse", "string_len", "string_copy"]


def next_event(k, e, parser):
    """Builders: the next event of the parser `parser` (a `jp_t` value or borrow), for a `match`."""
    return k.m(e.fld(parser, "p"), "next", e.tup())


def _trap(k, e):
    from ..target_mb import fn_of as _fn_of

    return e.call(_fn_of(e, e.lower(e.fld(e.v("wasm"), "trap"))), e.tup())


def expect(k, e, parser, kind, *then):
    """Builders: the parser's next event must be `kind` (anything else: a malformed text, a trap); the statements
    `then` follow, seeing the event's payload as `ev`."""
    from ..eco_mb import p as _p

    return e.match_of(next_event(k, e, parser), "ev", _trap(k, e), _p(kind, e.seq(*then)))


def read_object(k, e, J, parser, cases):
    """Builders: statements reading the object the parser `parser` is at (its `object_begin` next): for each
    `(key, statements)` of `cases` (`key` a `str` expression), the statements read that key's value (`expect`);
    other keys' values are skipped. `J` calls editor-json's functions."""
    from ..eco_mb import p as _p

    def dispatch(remaining):
        if not remaining:
            return J("jp_skip", parser)
        key, stmts = remaining[0]
        return k.ifelse(k.ne(k.lib("types", "str_eq", e.v("ev"), key), e.n(0)), e.seq(*stmts), dispatch(remaining[1:]))

    return [
        expect(k, e, parser, "object_begin"),
        k.loop(
            "fields",
            e.match_of(
                next_event(k, e, parser),
                "ev",
                _trap(k, e),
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
                _trap(k, e),
                _p("array_end", k.brk(label)),
                _p(kind, e.seq(*per_element)),
            ),
        ),
    ]


def module(e):
    k = Kit(e)

    def level1(x):
        x.append(e.let("json", e.import_local("json", "json-wasm.atz")))
        x.append(e.let("types", e.import_local("types", editor_types.FILE)))
        x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
        x.append(e.let("webidl", e.import_local("webidl", "webidl-wasm.atz")))
        x.append(e.let("t_pv", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_void"))))
        names = ["t_pv"]
        for n in ["t_pu8", "str_t", "str_of", "bytes_t", "bytes_raw", "bytes_mut", "bytes_new"]:
            x.append(e.let(n, e.fld(e.v("types"), n)))
            names.append(n)
        for name in HOOKS:
            x.append(
                e.let(
                    "h_" + name,
                    e.call(e.fld(e.v("webidl"), "intrinsic"), e.rec(p("iface", e.s("")), p("member", e.s(name)))),
                )
            )
            names.append("h_" + name)
        # the reader over a text and the sink into a byte vec, the parser and the writer over them
        for f in ["read", "new", "free"]:
            x.append(e.let("sr_" + f, e.fld(e.fld(e.v("json"), "slice_reader"), f)))
            names.append("sr_" + f)
        x.append(e.let("vw_write", e.fld(e.fld(e.v("json"), "vec_writer"), "write")))
        x.append(
            e.let(
                "jpar", e.call(e.fld(e.v("json"), "parser"), e.rec(p("name", e.s("slice")), p("read", e.v("sr_read"))))
            )
        )
        for f in ["type", "raw", "new"]:
            x.append(e.let("jpar_" + f, e.fld(e.v("jpar"), f)))
            names.append("jpar_" + f)
        x.append(
            e.let(
                "jwr", e.call(e.fld(e.v("json"), "writer"), e.rec(p("name", e.s("vec")), p("write", e.v("vw_write"))))
            )
        )
        x.append(e.let("jw_t", e.fld(e.v("jwr"), "type")))
        x.append(e.let("jw_raw", e.fld(e.v("jwr"), "raw")))
        x.append(e.let("jw_mut", e.fld(e.v("jwr"), "mut")))
        x.append(e.let("jw_make", e.fld(e.v("jwr"), "new")))
        names += ["jw_t", "jw_raw", "jw_mut", "jw_make"]
        # the reader's block, owned: freed with the parser over it
        x.append(
            e.let(
                "rd_r",
                e.call(e.fld(e.v("destructor"), "type"), e.rec(p("under", e.v("t_pv")), p("destroy", e.v("sr_free")))),
            )
        )
        x.append(e.let("rd_t", e.fld(e.v("rd_r"), "type")))
        x.append(e.let("rd_own", e.fld(e.v("rd_r"), "own")))
        names += ["rd_t", "rd_own"]
        return names

    def level2(x):
        x.append(e.let("record", e.import_local("record", record_wasm.FILE)))
        x.append(
            e.let(
                "jp_r",
                e.call(
                    e.fld(e.v("record"), "type"),
                    e.rec(p("fields", e.rec(p("p", e.v("jpar_type")), p("rd", e.v("rd_t"))))),
                ),
            )
        )
        x.append(e.let("jp_t", e.fld(e.v("jp_r"), "type")))
        x.append(e.let("jp_raw", e.fld(e.v("jp_r"), "raw")))
        x.append(e.let("jp_mut", e.fld(e.v("jp_r"), "mut")))
        x.append(e.let("jp_make", e.fld(e.v("jp_r"), "new")))
        return ["jp_t", "jp_raw", "jp_mut", "jp_make"]

    x, names = stack(e, k, [level1, level2])
    v = e.v

    def trap():
        return e.call(fn_of(e, e.lower(e.fld(e.v("wasm"), "trap"))), e.tup())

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
        e.ret(e.mb.as_(e.call(k.lo("jw_make"), k.m(v("buf"), "raw", e.tup())), k.lo("jw_t"))),
    )
    # The number's text from the browser into a scratch block, then the writer's `number`.
    k.block(x, "jw_numbuf", NUM_TEXT_MAX)
    k.dep(
        x,
        "jw_num",
        ["w", "x"],
        ["jw_mut", "t_f64"],
        "t_void",
        e.seq(
            e.let("h", k.call("h_num_format", v("x"))),
            e.let("n", k.m(k.call("h_string_len", v("h")), "wrap", k.lo("t_i32"))),
            k.if_(k.gt(v("n"), e.n(NUM_TEXT_MAX)), trap()),
            e.let("buf", k.ptr_of(k.block_addr("jw_numbuf"), "t_pu8")),
            k.call("h_string_copy", v("h"), v("buf"), k.m(v("n"), "wrap", k.lo("t_u32"))),
            w("number", k.str_of(v("buf"), v("n"))),
        ),
    )

    # Digits are produced backwards into a scratch block, then written as a key.
    k.block(x, "jw_digits", 16)
    k.dep(
        x,
        "jw_key_int",
        ["w", "n"],
        ["jw_mut", "t_i32"],
        "t_void",
        e.seq(
            # The magnitude as u32 covers the most negative i32.
            e.let("m", k.m(k.ifelse(k.lt(v("n"), e.n(0)), k.neg(v("n")), v("n")), "wrap", k.lo("t_u32"))),
            e.let("buf", k.block_addr("jw_digits")),
            e.let("i", k.i32(16)),
            k.loop(
                "digits",
                e.mb.set(v("i"), k.sub(v("i"), e.n(1))),
                k.set(
                    k.at(k.add(v("buf"), v("i")), 0, "t_pu8"),
                    k.m(k.add(k.rem(v("m"), e.n(10)), e.n(ord("0"))), "wrap", k.lo("t_u8")),
                ),
                e.mb.set(v("m"), k.div(v("m"), e.n(10))),
                k.if_(k.eq(v("m"), e.n(0)), k.brk("digits")),
            ),
            k.if_(
                k.lt(v("n"), e.n(0)),
                e.mb.set(v("i"), k.sub(v("i"), e.n(1))),
                k.set(k.at(k.add(v("buf"), v("i")), 0, "t_pu8"), e.mb.as_(e.n(ord("-")), k.lo("t_u8"))),
            ),
            w("key", k.str_of(k.ptr_of(k.add(v("buf"), v("i")), "t_pu8"), k.sub(e.n(16), v("i")))),
        ),
    )

    def replay(label):
        """Statements copying the events of the parser `p` into the writer `w` up to the end of the value the next
        event starts (a container to its matching end); `end` or `error` trap (a malformed text)."""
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
                    p("end", trap()),
                    p("error", trap()),
                    p("null", w("null", e.tup())),
                    p("bool", w("bool", v("ev"))),
                    p("number", w("number", v("ev"))),
                    p("string", w("string", v("ev"))),
                    p("key", w("key", v("ev"))),
                    p(
                        "object_begin",
                        e.seq(w("object_begin", e.tup()), e.mb.set(v("depth"), k.add(v("depth"), e.n(1)))),
                    ),
                    p("object_end", e.seq(w("object_end", e.tup()), e.mb.set(v("depth"), k.sub(v("depth"), e.n(1))))),
                    p("array_begin", e.seq(w("array_begin", e.tup()), e.mb.set(v("depth"), k.add(v("depth"), e.n(1))))),
                    p("array_end", e.seq(w("array_end", e.tup()), e.mb.set(v("depth"), k.sub(v("depth"), e.n(1))))),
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
                e.mb.as_(k.dcall("sr_new", e.fld(v("s"), "data"), e.fld(v("s"), "len")), k.lo("rd_own")),
            ),
            # the parser keeps the block's raw pointer; the record made below owns both, the block outliving the parser
            e.let("pr", e.mb.as_(e.call(k.lo("jpar_new"), k.m(v("rd"), "raw", e.tup())), k.lo("jpar_type"))),
            e.ret(
                k.call("jp_make", e.rec(p("p", k.m(v("pr"), "move", e.tup())), p("rd", k.m(v("rd"), "move", e.tup()))))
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
        e.ret(k.call("h_num_parse", e.fld(v("s"), "data"), k.m(e.fld(v("s"), "len"), "wrap", k.lo("t_u32")))),
    )
    # An integer's text (a sign and decimal digits) read here: the editor's ids and counts need no browser.
    k.dep(
        x,
        "jr_int",
        ["s"],
        ["str_t"],
        "t_i32",
        e.seq(
            e.let("n", k.i32(0)),
            e.let("i", k.i32(0)),
            e.let("neg", k.i32(0)),
            k.if_(
                k.and_(
                    k.gt(e.fld(v("s"), "len"), e.n(0)),
                    k.eq(e.mb.as_(k.m(v("s"), "at", e.n(0)), k.lo("t_i32")), e.n(ord("-"))),
                ),
                e.mb.set(v("neg"), e.n(1)),
                e.mb.set(v("i"), e.n(1)),
            ),
            k.loop(
                "digits",
                k.if_(k.ge(v("i"), e.fld(v("s"), "len")), k.brk("digits")),
                e.let("c", e.mb.as_(k.m(v("s"), "at", v("i")), k.lo("t_i32"))),
                k.if_(k.or_(k.lt(v("c"), e.n(ord("0"))), k.gt(v("c"), e.n(ord("9")))), trap()),
                e.mb.set(v("n"), k.add(k.mul(v("n"), e.n(10)), k.sub(v("c"), e.n(ord("0"))))),
                e.mb.set(v("i"), k.add(v("i"), e.n(1))),
            ),
            e.ret(k.ifelse(k.ne(v("neg"), e.n(0)), k.neg(v("n")), v("n"))),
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
                    p("end", trap()),
                    p("error", trap()),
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
        e.seq(k.m(v("out"), "clear", e.tup()), e.let("w", k.dcall("jw_new", v("out"))), *replay("value")),
    )
    # The value's first event decides: `null` is absent; anything else is written after its first piece.
    k.dep(
        x,
        "jp_value_or_null",
        ["p", "out"],
        ["jp_mut", "bytes_mut"],
        "t_i32",
        e.seq(
            k.m(v("out"), "clear", e.tup()),
            e.let("w", k.dcall("jw_new", v("out"))),
            e.let("depth", k.i32(0)),
            e.match_of(
                pnext(),
                "ev",
                None,
                p("end", trap()),
                p("error", trap()),
                p("null", k.ret(k.i32(0))),
                p("bool", w("bool", v("ev"))),
                p("number", w("number", v("ev"))),
                p("string", w("string", v("ev"))),
                p("key", trap()),
                p("object_begin", e.seq(w("object_begin", e.tup()), e.mb.set(v("depth"), e.n(1)))),
                p("object_end", trap()),
                p("array_begin", e.seq(w("array_begin", e.tup()), e.mb.set(v("depth"), e.n(1)))),
                p("array_end", trap()),
            ),
            k.if_(k.gt(v("depth"), e.n(0)), *replay_rest("rest")),
            e.ret(k.i32(1)),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
