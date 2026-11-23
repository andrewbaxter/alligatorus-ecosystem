"""const-big-lib.atz / const-big-test.atz (dynamic): big compile-time constant containers crossing a module boundary.

The lib computes, as it compiles, a `list(byte)` of `BYTES` bytes (`i % 100` at index `i`) and a
`list(list(byte))` of `ROWS` rows of `COLS` bytes (`(r + c) % 100`), and exports them in a record: each becomes a
constant on export (const-kinds adds a map of boxed ints, which converts and exports packed). The test imports them
and casts each to its dynamic list type twice per round of a two-round loop, checking lengths and sums, then pushes
onto what it got; a later conversion must not see the push (every conversion makes a fresh dynamic value, nested
lists included), nor a read of the constant itself (`len`, `get` and a foreach on the byte list, each round). A
difference panics."""

from ..eco_mb import entry

BYTES = 600000
ROWS = 1000
COLS = 600

LIB = "const-big-lib.atz"


def _byte_of(builder, value):
    return builder.call_method(
        builder.module_builder.operator_mod(value, builder.int_of(100)), "wrap", builder.module_builder.types_byte()
    )


def _count(builder, label, name, limit, body):
    """`name` from 0 while below `limit`, running `body` for each."""
    mb = builder.module_builder
    return [
        builder.let(name, mb.as_(builder.int_of(0), mb.types_int())),
        mb.labeled(
            label,
            mb.loop(
                builder.sequence(
                    builder.if_only(mb.operator_ge(builder.use(name), limit), mb.return_label(label)),
                    *body,
                    builder.increment(builder.use(name)),
                )
            ),
        ),
    ]


def _lib(builder):
    mb = builder.module_builder
    byte_t = mb.types_byte()
    top = [builder.let("bytes", builder.list_new(byte_t))]
    top += _count(
        builder,
        "fill",
        "i",
        builder.int_of(BYTES),
        [builder.push(builder.use("bytes"), _byte_of(builder, builder.use("i")))],
    )
    top.append(builder.let("rows", builder.list_new(builder.list_type(byte_t))))
    row = [builder.let("row", builder.list_new(byte_t))]
    row += _count(
        builder,
        "cols",
        "c",
        builder.int_of(COLS),
        [builder.push(builder.use("row"), _byte_of(builder, mb.operator_add(builder.use("r"), builder.use("c"))))],
    )
    row.append(builder.push(builder.use("rows"), builder.use("row")))
    top += _count(builder, "rows", "r", builder.int_of(ROWS), row)
    top.append(
        builder.return_(builder.record(entry("bytes", builder.use("bytes")), entry("rows", builder.use("rows"))))
    )
    return top


def _sum_into(builder, total, list_):
    return builder.foreach(
        list_,
        "__b",
        builder.module_builder.set(
            builder.use(total),
            builder.module_builder.operator_add(
                builder.use(total), builder.call_method(builder.use("__b"), "wrap", builder.module_builder.types_int())
            ),
        ),
    )


def _check(builder, cond, message):
    return builder.if_only(cond, builder.module_builder.panic(builder.string(message)))


def _test(builder):
    mb = builder.module_builder
    byte_t = mb.types_byte()
    bytes_t = builder.list_type(byte_t)
    lib = builder.import_local("lib", LIB)
    bytes_sum = sum(i % 100 for i in range(BYTES))
    rows_sum = sum((r + c) % 100 for r in range(ROWS) for c in range(COLS))
    lib_bytes = lambda: builder.field(builder.use("lib"), "bytes")  # noqa: E731
    round_ = [
        _check(
            builder, mb.operator_ne(builder.field(lib_bytes(), "len"), builder.int_of(BYTES)), "const bytes: length"
        ),
        _check(
            builder,
            mb.operator_ne(
                builder.call_method(
                    builder.call_method(lib_bytes(), "get", builder.int_of(BYTES - 1)), "wrap", mb.types_int()
                ),
                builder.int_of((BYTES - 1) % 100),
            ),
            "const bytes: last",
        ),
        builder.let("const_total", mb.as_(builder.int_of(0), mb.types_int())),
        _sum_into(builder, "const_total", lib_bytes()),
        _check(builder, mb.operator_ne(builder.use("const_total"), builder.int_of(bytes_sum)), "const bytes: sum"),
        builder.let("bytes", mb.as_(lib_bytes(), bytes_t)),
        _check(
            builder, mb.operator_ne(builder.field(builder.use("bytes"), "len"), builder.int_of(BYTES)), "bytes: length"
        ),
        builder.let("total", mb.as_(builder.int_of(0), mb.types_int())),
        _sum_into(builder, "total", builder.use("bytes")),
        _check(builder, mb.operator_ne(builder.use("total"), builder.int_of(bytes_sum)), "bytes: sum"),
        builder.push(builder.use("bytes"), builder.call_method(builder.int_of(7), "wrap", byte_t)),
        builder.let("rows", mb.as_(builder.field(builder.use("lib"), "rows"), builder.list_type(bytes_t))),
        _check(
            builder, mb.operator_ne(builder.field(builder.use("rows"), "len"), builder.int_of(ROWS)), "rows: length"
        ),
        builder.let("rows_total", mb.as_(builder.int_of(0), mb.types_int())),
        builder.foreach(
            builder.use("rows"),
            "__row",
            builder.sequence(
                _check(
                    builder,
                    mb.operator_ne(builder.field(builder.use("__row"), "len"), builder.int_of(COLS)),
                    "rows: row length",
                ),
                _sum_into(builder, "rows_total", builder.use("__row")),
            ),
        ),
        _check(builder, mb.operator_ne(builder.use("rows_total"), builder.int_of(rows_sum)), "rows: sum"),
        builder.push(
            builder.call_method(builder.use("rows"), "get", builder.int_of(0)),
            builder.call_method(builder.int_of(7), "wrap", byte_t),
        ),
        builder.push(builder.use("rows"), builder.list_new(byte_t)),
    ]
    top = [builder.let("lib", lib)]
    top += _count(builder, "rounds", "round", builder.int_of(2), round_)
    return top


KINDS_LIB = "const-kinds-lib.atz"
KIND_LEN = 3000


def _bytes_of(builder, name, offset):
    """Statements binding `name` to a `list(byte)` of `KIND_LEN` bytes, `(i + offset) % 100` at index `i`."""
    mb = builder.module_builder
    return [builder.let(name, builder.list_new(mb.types_byte()))] + _count(
        builder,
        name + "_fill",
        name + "_i",
        builder.int_of(KIND_LEN),
        [
            builder.push(
                builder.use(name), _byte_of(builder, mb.operator_add(builder.use(name + "_i"), builder.int_of(offset)))
            )
        ],
    )


def _rec_t(builder):
    return builder.call(
        builder.module_builder.builtin("types", "record"),
        builder.record(
            entry("name", builder.module_builder.types_string()),
            entry("data", builder.list_type(builder.module_builder.types_byte())),
        ),
    )


def _kinds_lib(builder):
    mb = builder.module_builder
    bytes_t = builder.list_type(mb.types_byte())
    top = _bytes_of(builder, "a", 1) + _bytes_of(builder, "b", 2) + _bytes_of(builder, "c", 3)
    top.append(builder.let("m", builder.map_new(mb.types_string(), bytes_t)))
    for key in ["a", "b"]:
        top.append(builder.call_method(builder.use("m"), "put", builder.tuple(builder.string(key), builder.use(key))))
    box_t = mb.types_int_box()
    top.append(builder.let("pm", builder.map_new(box_t, box_t)))
    top += _count(
        builder,
        "pm_fill",
        "pm_i",
        builder.int_of(KIND_LEN),
        [
            builder.call_method(
                builder.use("pm"),
                "put",
                builder.tuple(
                    mb.as_(builder.use("pm_i"), box_t),
                    mb.as_(mb.operator_mul(builder.use("pm_i"), builder.int_of(3)), box_t),
                ),
            )
        ],
    )
    top.append(builder.let("recs", builder.list_new(builder.lower(_rec_t(builder)))))
    for key in ["a", "b", "c"]:
        top.append(
            builder.push(
                builder.use("recs"),
                mb.as_(
                    builder.record(entry("name", builder.string(key)), entry("data", builder.use(key))),
                    builder.lower(_rec_t(builder)),
                ),
            )
        )
    top.append(
        builder.return_(
            builder.record(
                entry("m", builder.use("m")),
                entry("o", builder.option_some(bytes_t, builder.use("a"))),
                entry("pm", builder.use("pm")),
                entry("r", builder.eresult_ok(bytes_t, builder.use("b"))),
                entry("recs", builder.use("recs")),
                entry("tup", builder.tuple(builder.use("c"), builder.string("tail"))),
            )
        )
    )
    return top


def _len_check(builder, list_, offset, what):
    """Checks that `list_` is a `list(byte)` as `_bytes_of` made it with `offset`."""
    mb = builder.module_builder
    want = sum((i + offset) % 100 for i in range(KIND_LEN))
    return builder.sequence(
        _check(builder, mb.operator_ne(builder.field(list_, "len"), builder.int_of(KIND_LEN)), what + ": length"),
        builder.let("__sum", mb.as_(builder.int_of(0), mb.types_int())),
        _sum_into(builder, "__sum", list_),
        _check(builder, mb.operator_ne(builder.use("__sum"), builder.int_of(want)), what + ": sum"),
        builder.push(list_, builder.call_method(builder.int_of(7), "wrap", mb.types_byte())),
    )


def _kinds_test(builder):
    mb = builder.module_builder
    bytes_t = builder.list_type(mb.types_byte())
    box_t = mb.types_int_box()
    lib = lambda name: builder.field(builder.use("lib"), name)  # noqa: E731
    round_ = [
        builder.let("m", mb.as_(lib("m"), builder.map_type(mb.types_string(), bytes_t))),
        _len_check(builder, builder.call_method(builder.use("m"), "get", builder.string("a")), 1, "map a"),
        _len_check(builder, builder.call_method(builder.use("m"), "get", builder.string("b")), 2, "map b"),
        _check(builder, builder.call_method(builder.use("m"), "has", builder.string("z")), "map: an earlier put shows"),
        builder.call_method(
            builder.use("m"), "put", builder.tuple(builder.string("z"), builder.list_new(mb.types_byte()))
        ),
        builder.let("pm", mb.as_(lib("pm"), builder.map_type(box_t, box_t))),
        _check(
            builder,
            mb.operator_ne(
                mb.as_(
                    builder.call_method(builder.use("pm"), "get", mb.as_(builder.int_of(17), box_t)), mb.types_int()
                ),
                builder.int_of(51),
            ),
            "primitive map: value",
        ),
        _check(
            builder,
            builder.call_method(builder.use("pm"), "has", mb.as_(builder.int_of(KIND_LEN), box_t)),
            "primitive map: an earlier put shows",
        ),
        builder.call_method(
            builder.use("pm"),
            "put",
            builder.tuple(mb.as_(builder.int_of(KIND_LEN), box_t), mb.as_(builder.int_of(1), box_t)),
        ),
        builder.let("o", mb.as_(lib("o"), mb.call(mb.types_option(), bytes_t))),
        builder.match_of(
            builder.use("o"),
            "x",
            None,
            ("some", _len_check(builder, builder.use("x"), 1, "option")),
            ("none", mb.panic(builder.string("none"))),
        ),
        builder.let("r", mb.as_(lib("r"), mb.call(mb.types_eresult(), bytes_t))),
        builder.match_eresult(
            builder.use("r"), "x", _len_check(builder, builder.use("x"), 2, "eresult"), mb.panic(builder.string("errs"))
        ),
        builder.let("recs", mb.as_(lib("recs"), builder.list_type(builder.lower(_rec_t(builder))))),
        _check(builder, mb.operator_ne(builder.field(builder.use("recs"), "len"), builder.int_of(3)), "recs: length"),
        _len_check(
            builder,
            builder.field(builder.call_method(builder.use("recs"), "get", builder.int_of(2)), "data"),
            3,
            "recs c",
        ),
        builder.let(
            "tup",
            mb.as_(
                lib("tup"),
                builder.lower(mb.call(mb.builtin("types", "tuple"), builder.tuple(bytes_t, mb.types_string()))),
            ),
        ),
        _len_check(builder, mb.field(builder.use("tup"), builder.number(0)), 3, "tuple"),
    ]
    top = [builder.let("lib", builder.import_local("lib", KINDS_LIB))]
    top += _count(builder, "rounds", "round", builder.int_of(2), round_)
    return top


def module(builder, kind):
    return {"lib": _lib, "test": _test, "kinds_lib": _kinds_lib, "kinds_test": _kinds_test}[kind](builder)
