"""const-big-lib.atz / const-big-test.atz (dynamic): big compile-time constant containers crossing a module boundary.

The lib computes, as it compiles, a `list(byte)` of `BYTES` bytes (`i % 100` at index `i`) and a
`list(list(byte))` of `ROWS` rows of `COLS` bytes (`(r + c) % 100`), and exports them in a record: each becomes a
constant on export (const-kinds adds a map of boxed ints, which converts and exports packed). The test imports them and casts each to its dynamic list type twice per round of a two-round
loop, checking lengths and sums, then pushes onto what it got; a later conversion must not see the push (every
conversion makes a fresh dynamic value, nested lists included), nor a read of the constant itself (`len`, `get` and
a foreach on the byte list, each round). A difference panics."""

from ..eco_mb import p

BYTES = 600000
ROWS = 1000
COLS = 600

LIB = "const-big-lib.atz"


def _byte_of(e, value):
    return e.call_m(e.mb.operator_mod(value, e.int_of(100)), "wrap", e.mb.types_byte())


def _count(e, label, name, limit, body):
    """`name` from 0 while below `limit`, running `body` for each."""
    mb = e.mb
    return [
        e.let(name, mb.as_(e.int_of(0), mb.types_int())),
        mb.labeled(
            label,
            mb.loop(
                e.seq(
                    e.if_only(mb.operator_ge(e.v(name), limit), mb.return_label(label)),
                    *body,
                    e.incr(e.v(name)),
                )
            ),
        ),
    ]


def _lib(e):
    mb = e.mb
    byte_t = mb.types_byte()
    top = [e.let("bytes", e.list_new(byte_t))]
    top += _count(e, "fill", "i", e.int_of(BYTES), [e.push(e.v("bytes"), _byte_of(e, e.v("i")))])
    top.append(e.let("rows", e.list_new(e.list_type(byte_t))))
    row = [e.let("row", e.list_new(byte_t))]
    row += _count(
        e, "cols", "c", e.int_of(COLS), [e.push(e.v("row"), _byte_of(e, mb.operator_add(e.v("r"), e.v("c"))))]
    )
    row.append(e.push(e.v("rows"), e.v("row")))
    top += _count(e, "rows", "r", e.int_of(ROWS), row)
    top.append(e.ret(e.rec(p("bytes", e.v("bytes")), p("rows", e.v("rows")))))
    return top


def _sum_into(e, total, list_):
    return e.foreach(
        list_,
        "__b",
        e.mb.set(e.v(total), e.mb.operator_add(e.v(total), e.call_m(e.v("__b"), "wrap", e.mb.types_int()))),
    )


def _check(e, cond, message):
    return e.if_only(cond, e.mb.panic(e.s(message)))


def _test(e):
    mb = e.mb
    byte_t = mb.types_byte()
    bytes_t = e.list_type(byte_t)
    lib = e.import_local("lib", LIB)
    bytes_sum = sum(i % 100 for i in range(BYTES))
    rows_sum = sum((r + c) % 100 for r in range(ROWS) for c in range(COLS))
    lib_bytes = lambda: e.fld(e.v("lib"), "bytes")  # noqa: E731
    round_ = [
        _check(e, mb.operator_ne(e.fld(lib_bytes(), "len"), e.int_of(BYTES)), "const bytes: length"),
        _check(
            e,
            mb.operator_ne(
                e.call_m(e.call_m(lib_bytes(), "get", e.int_of(BYTES - 1)), "wrap", mb.types_int()),
                e.int_of((BYTES - 1) % 100),
            ),
            "const bytes: last",
        ),
        e.let("const_total", mb.as_(e.int_of(0), mb.types_int())),
        _sum_into(e, "const_total", lib_bytes()),
        _check(e, mb.operator_ne(e.v("const_total"), e.int_of(bytes_sum)), "const bytes: sum"),
        e.let("bytes", mb.as_(lib_bytes(), bytes_t)),
        _check(e, mb.operator_ne(e.fld(e.v("bytes"), "len"), e.int_of(BYTES)), "bytes: length"),
        e.let("total", mb.as_(e.int_of(0), mb.types_int())),
        _sum_into(e, "total", e.v("bytes")),
        _check(e, mb.operator_ne(e.v("total"), e.int_of(bytes_sum)), "bytes: sum"),
        e.push(e.v("bytes"), e.call_m(e.int_of(7), "wrap", byte_t)),
        e.let("rows", mb.as_(e.fld(e.v("lib"), "rows"), e.list_type(bytes_t))),
        _check(e, mb.operator_ne(e.fld(e.v("rows"), "len"), e.int_of(ROWS)), "rows: length"),
        e.let("rows_total", mb.as_(e.int_of(0), mb.types_int())),
        e.foreach(
            e.v("rows"),
            "__row",
            e.seq(
                _check(e, mb.operator_ne(e.fld(e.v("__row"), "len"), e.int_of(COLS)), "rows: row length"),
                _sum_into(e, "rows_total", e.v("__row")),
            ),
        ),
        _check(e, mb.operator_ne(e.v("rows_total"), e.int_of(rows_sum)), "rows: sum"),
        e.push(e.call_m(e.v("rows"), "get", e.int_of(0)), e.call_m(e.int_of(7), "wrap", byte_t)),
        e.push(e.v("rows"), e.list_new(byte_t)),
    ]
    top = [e.let("lib", lib)]
    top += _count(e, "rounds", "round", e.int_of(2), round_)
    return top


KINDS_LIB = "const-kinds-lib.atz"
KIND_LEN = 3000


def _bytes_of(e, name, offset):
    """Statements binding `name` to a `list(byte)` of `KIND_LEN` bytes, `(i + offset) % 100` at index `i`."""
    mb = e.mb
    return [e.let(name, e.list_new(mb.types_byte()))] + _count(
        e,
        name + "_fill",
        name + "_i",
        e.int_of(KIND_LEN),
        [e.push(e.v(name), _byte_of(e, mb.operator_add(e.v(name + "_i"), e.int_of(offset))))],
    )


def _rec_t(e):
    return e.call(
        e.mb.builtin("types", "record"),
        e.rec(p("name", e.mb.types_string()), p("data", e.list_type(e.mb.types_byte()))),
    )


def _kinds_lib(e):
    mb = e.mb
    bytes_t = e.list_type(mb.types_byte())
    top = _bytes_of(e, "a", 1) + _bytes_of(e, "b", 2) + _bytes_of(e, "c", 3)
    top.append(e.let("m", e.map_new(mb.types_string(), bytes_t)))
    for key in ["a", "b"]:
        top.append(e.call_m(e.v("m"), "put", e.tup(e.s(key), e.v(key))))
    box_t = mb.types_int_box()
    top.append(e.let("pm", e.map_new(box_t, box_t)))
    top += _count(
        e,
        "pm_fill",
        "pm_i",
        e.int_of(KIND_LEN),
        [
            e.call_m(
                e.v("pm"),
                "put",
                e.tup(mb.as_(e.v("pm_i"), box_t), mb.as_(mb.operator_mul(e.v("pm_i"), e.int_of(3)), box_t)),
            )
        ],
    )
    top.append(e.let("recs", e.list_new(e.lower(_rec_t(e)))))
    for key in ["a", "b", "c"]:
        top.append(e.push(e.v("recs"), mb.as_(e.rec(p("name", e.s(key)), p("data", e.v(key))), e.lower(_rec_t(e)))))
    top.append(
        e.ret(
            e.rec(
                p("m", e.v("m")),
                p("o", e.opt_some(bytes_t, e.v("a"))),
                p("pm", e.v("pm")),
                p("r", e.eresult_ok(bytes_t, e.v("b"))),
                p("recs", e.v("recs")),
                p("tup", e.tup(e.v("c"), e.s("tail"))),
            )
        )
    )
    return top


def _len_check(e, list_, offset, what):
    """Checks that `list_` is a `list(byte)` as `_bytes_of` made it with `offset`."""
    mb = e.mb
    want = sum((i + offset) % 100 for i in range(KIND_LEN))
    return e.seq(
        _check(e, mb.operator_ne(e.fld(list_, "len"), e.int_of(KIND_LEN)), what + ": length"),
        e.let("__sum", mb.as_(e.int_of(0), mb.types_int())),
        _sum_into(e, "__sum", list_),
        _check(e, mb.operator_ne(e.v("__sum"), e.int_of(want)), what + ": sum"),
        e.push(list_, e.call_m(e.int_of(7), "wrap", mb.types_byte())),
    )


def _kinds_test(e):
    mb = e.mb
    bytes_t = e.list_type(mb.types_byte())
    box_t = mb.types_int_box()
    lib = lambda name: e.fld(e.v("lib"), name)  # noqa: E731
    round_ = [
        e.let("m", mb.as_(lib("m"), e.map_type(mb.types_string(), bytes_t))),
        _len_check(e, e.call_m(e.v("m"), "get", e.s("a")), 1, "map a"),
        _len_check(e, e.call_m(e.v("m"), "get", e.s("b")), 2, "map b"),
        _check(e, e.call_m(e.v("m"), "has", e.s("z")), "map: an earlier put shows"),
        e.call_m(e.v("m"), "put", e.tup(e.s("z"), e.list_new(mb.types_byte()))),
        e.let("pm", mb.as_(lib("pm"), e.map_type(box_t, box_t))),
        _check(
            e,
            mb.operator_ne(
                mb.as_(e.call_m(e.v("pm"), "get", mb.as_(e.int_of(17), box_t)), mb.types_int()), e.int_of(51)
            ),
            "primitive map: value",
        ),
        _check(e, e.call_m(e.v("pm"), "has", mb.as_(e.int_of(KIND_LEN), box_t)), "primitive map: an earlier put shows"),
        e.call_m(e.v("pm"), "put", e.tup(mb.as_(e.int_of(KIND_LEN), box_t), mb.as_(e.int_of(1), box_t))),
        e.let("o", mb.as_(lib("o"), mb.call(mb.types_option(), bytes_t))),
        e.match_of(
            e.v("o"), "x", None, ("some", _len_check(e, e.v("x"), 1, "option")), ("none", mb.panic(e.s("none")))
        ),
        e.let("r", mb.as_(lib("r"), mb.call(mb.types_eresult(), bytes_t))),
        e.match_er(e.v("r"), "x", _len_check(e, e.v("x"), 2, "eresult"), mb.panic(e.s("errs"))),
        e.let("recs", mb.as_(lib("recs"), e.list_type(e.lower(_rec_t(e))))),
        _check(e, mb.operator_ne(e.fld(e.v("recs"), "len"), e.int_of(3)), "recs: length"),
        _len_check(e, e.fld(e.call_m(e.v("recs"), "get", e.int_of(2)), "data"), 3, "recs c"),
        e.let(
            "tup",
            mb.as_(
                lib("tup"),
                e.lower(mb.call(mb.builtin("types", "tuple"), e.tup(bytes_t, mb.types_string()))),
            ),
        ),
        _len_check(e, mb.field(e.v("tup"), e.n(0)), 3, "tuple"),
    ]
    top = [e.let("lib", e.import_local("lib", KINDS_LIB))]
    top += _count(e, "rounds", "round", e.int_of(2), round_)
    return top


def module(e, kind):
    return {"lib": _lib, "test": _test, "kinds_lib": _kinds_lib, "kinds_test": _kinds_test}[kind](e)
