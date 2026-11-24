"""const_big_library.atz / const_big_test.atz (dynamic): big compile-time constant containers crossing a module
boundary.

The lib computes, as it compiles, a `list(byte)` of `BYTES` bytes (`i % 100` at index `i`) and a `list(list(byte))` of
`ROWS` rows of `COLUMNS` bytes (`(row + column) % 100`), and exports them in a record: each becomes a constant on export
(const-kinds adds a map of boxed ints, which converts and exports packed). The test imports them and casts each to its
dynamic list type twice per round of a two-round loop, checking lengths and sums, then pushes onto what it got; a later
conversion must not see the push (every conversion makes a fresh dynamic value, nested lists included), nor a read of
the constant itself (`len`, `get` and a foreach on the byte list, each round). A difference panics."""

from ..source_builder import entry

BYTES = 600000
ROWS = 1000
COLUMNS = 600

LIB = "const_big_library.atz"


def _byte_of(builder, value):
    return builder.call_method(
        builder.module_builder.operator_mod(value, builder.int_of(100)), "wrap", builder.module_builder.types_byte()
    )


def _count(builder, label, name, limit, body):
    """`name` from 0 while below `limit`, running `body` for each."""
    module_builder = builder.module_builder
    return [
        builder.let(name, module_builder.as_(builder.int_of(0), module_builder.types_int())),
        module_builder.labeled(
            label,
            module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        module_builder.operator_ge(builder.use(name), limit), module_builder.return_label(label)
                    ),
                    *body,
                    builder.increment(builder.use(name)),
                )
            ),
        ),
    ]


def _lib(builder):
    module_builder = builder.module_builder
    byte_type = module_builder.types_byte()
    top = [builder.let("bytes", builder.list_new(byte_type))]
    top += _count(
        builder,
        "fill",
        "i",
        builder.int_of(BYTES),
        [builder.push(builder.use("bytes"), _byte_of(builder, builder.use("i")))],
    )
    top.append(builder.let("rows", builder.list_new(builder.list_type(byte_type))))
    row = [builder.let("row", builder.list_new(byte_type))]
    row += _count(
        builder,
        "columns",
        "column_index",
        builder.int_of(COLUMNS),
        [
            builder.push(
                builder.use("row"),
                _byte_of(builder, module_builder.operator_add(builder.use("row_index"), builder.use("column_index"))),
            )
        ],
    )
    row.append(builder.push(builder.use("rows"), builder.use("row")))
    top += _count(builder, "rows", "row_index", builder.int_of(ROWS), row)
    top.append(
        builder.return_(builder.record(entry("bytes", builder.use("bytes")), entry("rows", builder.use("rows"))))
    )
    return top


def _sum_into(builder, total, list_):
    return builder.foreach(
        list_,
        "__byte",
        builder.module_builder.set(
            builder.use(total),
            builder.module_builder.operator_add(
                builder.use(total),
                builder.call_method(builder.use("__byte"), "wrap", builder.module_builder.types_int()),
            ),
        ),
    )


def _check(builder, condition, message):
    return builder.if_only(condition, builder.module_builder.panic(builder.string(message)))


def _test(builder):
    module_builder = builder.module_builder
    byte_type = module_builder.types_byte()
    bytes_type = builder.list_type(byte_type)
    library = builder.import_local("lib", LIB)
    bytes_sum = sum(i % 100 for i in range(BYTES))
    rows_sum = sum((row + column) % 100 for row in range(ROWS) for column in range(COLUMNS))
    lib_bytes = lambda: builder.field(builder.use("lib"), "bytes")  # noqa: E731
    round_ = [
        _check(
            builder,
            module_builder.operator_ne(builder.field(lib_bytes(), "len"), builder.int_of(BYTES)),
            "const bytes: length",
        ),
        _check(
            builder,
            module_builder.operator_ne(
                builder.call_method(
                    builder.call_method(lib_bytes(), "get", builder.int_of(BYTES - 1)),
                    "wrap",
                    module_builder.types_int(),
                ),
                builder.int_of((BYTES - 1) % 100),
            ),
            "const bytes: last",
        ),
        builder.let("const_total", module_builder.as_(builder.int_of(0), module_builder.types_int())),
        _sum_into(builder, "const_total", lib_bytes()),
        _check(
            builder,
            module_builder.operator_ne(builder.use("const_total"), builder.int_of(bytes_sum)),
            "const bytes: sum",
        ),
        builder.let("bytes", module_builder.as_(lib_bytes(), bytes_type)),
        _check(
            builder,
            module_builder.operator_ne(builder.field(builder.use("bytes"), "len"), builder.int_of(BYTES)),
            "bytes: length",
        ),
        builder.let("total", module_builder.as_(builder.int_of(0), module_builder.types_int())),
        _sum_into(builder, "total", builder.use("bytes")),
        _check(builder, module_builder.operator_ne(builder.use("total"), builder.int_of(bytes_sum)), "bytes: sum"),
        builder.push(builder.use("bytes"), builder.call_method(builder.int_of(7), "wrap", byte_type)),
        builder.let(
            "rows", module_builder.as_(builder.field(builder.use("lib"), "rows"), builder.list_type(bytes_type))
        ),
        _check(
            builder,
            module_builder.operator_ne(builder.field(builder.use("rows"), "len"), builder.int_of(ROWS)),
            "rows: length",
        ),
        builder.let("rows_total", module_builder.as_(builder.int_of(0), module_builder.types_int())),
        builder.foreach(
            builder.use("rows"),
            "__row",
            builder.sequence(
                _check(
                    builder,
                    module_builder.operator_ne(builder.field(builder.use("__row"), "len"), builder.int_of(COLUMNS)),
                    "rows: row length",
                ),
                _sum_into(builder, "rows_total", builder.use("__row")),
            ),
        ),
        _check(builder, module_builder.operator_ne(builder.use("rows_total"), builder.int_of(rows_sum)), "rows: sum"),
        builder.push(
            builder.call_method(builder.use("rows"), "get", builder.int_of(0)),
            builder.call_method(builder.int_of(7), "wrap", byte_type),
        ),
        builder.push(builder.use("rows"), builder.list_new(byte_type)),
    ]
    top = [builder.let("lib", library)]
    top += _count(builder, "rounds", "round", builder.int_of(2), round_)
    return top


KINDS_LIB = "const_kinds_library.atz"
KIND_LENGTH = 3000


def _bytes_of(builder, name, offset):
    """Statements binding `name` to a `list(byte)` of `KIND_LEN` bytes, `(i + offset) % 100` at index `i`."""
    module_builder = builder.module_builder
    return [builder.let(name, builder.list_new(module_builder.types_byte()))] + _count(
        builder,
        name + "_fill",
        name + "_index",
        builder.int_of(KIND_LENGTH),
        [
            builder.push(
                builder.use(name),
                _byte_of(builder, module_builder.operator_add(builder.use(name + "_index"), builder.int_of(offset))),
            )
        ],
    )


def _record_type(builder):
    return builder.call(
        builder.module_builder.builtin("types", "record"),
        builder.record(
            entry("name", builder.module_builder.types_string()),
            entry("data", builder.list_type(builder.module_builder.types_byte())),
        ),
    )


def _kinds_lib(builder):
    module_builder = builder.module_builder
    bytes_type = builder.list_type(module_builder.types_byte())
    top = _bytes_of(builder, "first", 1) + _bytes_of(builder, "second", 2) + _bytes_of(builder, "third", 3)
    top.append(builder.let("string_map", builder.map_new(module_builder.types_string(), bytes_type)))
    for key in ["first", "second"]:
        top.append(
            builder.call_method(builder.use("string_map"), "put", builder.tuple(builder.string(key), builder.use(key)))
        )
    box_type = module_builder.types_int_box()
    top.append(builder.let("primitive_map", builder.map_new(box_type, box_type)))
    top += _count(
        builder,
        "primitive_map_fill",
        "primitive_map_index",
        builder.int_of(KIND_LENGTH),
        [
            builder.call_method(
                builder.use("primitive_map"),
                "put",
                builder.tuple(
                    module_builder.as_(builder.use("primitive_map_index"), box_type),
                    module_builder.as_(
                        module_builder.operator_mul(builder.use("primitive_map_index"), builder.int_of(3)), box_type
                    ),
                ),
            )
        ],
    )
    top.append(builder.let("records", builder.list_new(builder.lower(_record_type(builder)))))
    for key in ["first", "second", "third"]:
        top.append(
            builder.push(
                builder.use("records"),
                module_builder.as_(
                    builder.record(entry("name", builder.string(key)), entry("data", builder.use(key))),
                    builder.lower(_record_type(builder)),
                ),
            )
        )
    top.append(
        builder.return_(
            builder.record(
                entry("string_map", builder.use("string_map")),
                entry("some_bytes", builder.option_some(bytes_type, builder.use("first"))),
                entry("primitive_map", builder.use("primitive_map")),
                entry("result_bytes", builder.eresult_ok(bytes_type, builder.use("second"))),
                entry("records", builder.use("records")),
                entry("bytes_tuple", builder.tuple(builder.use("third"), builder.string("tail"))),
            )
        )
    )
    return top


def _length_check(builder, list_, offset, what):
    """Checks that `list_` is a `list(byte)` as `_bytes_of` made it with `offset`."""
    module_builder = builder.module_builder
    want = sum((i + offset) % 100 for i in range(KIND_LENGTH))
    return builder.sequence(
        _check(
            builder,
            module_builder.operator_ne(builder.field(list_, "len"), builder.int_of(KIND_LENGTH)),
            what + ": length",
        ),
        builder.let("__sum", module_builder.as_(builder.int_of(0), module_builder.types_int())),
        _sum_into(builder, "__sum", list_),
        _check(builder, module_builder.operator_ne(builder.use("__sum"), builder.int_of(want)), what + ": sum"),
        builder.push(list_, builder.call_method(builder.int_of(7), "wrap", module_builder.types_byte())),
    )


def _kinds_test(builder):
    module_builder = builder.module_builder
    bytes_type = builder.list_type(module_builder.types_byte())
    box_type = module_builder.types_int_box()
    library = lambda name: builder.field(builder.use("lib"), name)  # noqa: E731
    round_ = [
        builder.let(
            "string_map",
            module_builder.as_(library("string_map"), builder.map_type(module_builder.types_string(), bytes_type)),
        ),
        _length_check(
            builder, builder.call_method(builder.use("string_map"), "get", builder.string("first")), 1, "map first"
        ),
        _length_check(
            builder, builder.call_method(builder.use("string_map"), "get", builder.string("second")), 2, "map second"
        ),
        _check(
            builder,
            builder.call_method(builder.use("string_map"), "has", builder.string("z")),
            "map: an earlier put shows",
        ),
        builder.call_method(
            builder.use("string_map"),
            "put",
            builder.tuple(builder.string("z"), builder.list_new(module_builder.types_byte())),
        ),
        builder.let(
            "primitive_map", module_builder.as_(library("primitive_map"), builder.map_type(box_type, box_type))
        ),
        _check(
            builder,
            module_builder.operator_ne(
                module_builder.as_(
                    builder.call_method(
                        builder.use("primitive_map"), "get", module_builder.as_(builder.int_of(17), box_type)
                    ),
                    module_builder.types_int(),
                ),
                builder.int_of(51),
            ),
            "primitive map: value",
        ),
        _check(
            builder,
            builder.call_method(
                builder.use("primitive_map"), "has", module_builder.as_(builder.int_of(KIND_LENGTH), box_type)
            ),
            "primitive map: an earlier put shows",
        ),
        builder.call_method(
            builder.use("primitive_map"),
            "put",
            builder.tuple(
                module_builder.as_(builder.int_of(KIND_LENGTH), box_type),
                module_builder.as_(builder.int_of(1), box_type),
            ),
        ),
        builder.let(
            "some_bytes",
            module_builder.as_(library("some_bytes"), module_builder.call(module_builder.types_option(), bytes_type)),
        ),
        builder.match_of(
            builder.use("some_bytes"),
            "value",
            None,
            ("some", _length_check(builder, builder.use("value"), 1, "option")),
            ("none", module_builder.panic(builder.string("none"))),
        ),
        builder.let(
            "result_bytes",
            module_builder.as_(
                library("result_bytes"), module_builder.call(module_builder.types_eresult(), bytes_type)
            ),
        ),
        builder.match_eresult(
            builder.use("result_bytes"),
            "value",
            _length_check(builder, builder.use("value"), 2, "eresult"),
            module_builder.panic(builder.string("errs")),
        ),
        builder.let(
            "records", module_builder.as_(library("records"), builder.list_type(builder.lower(_record_type(builder))))
        ),
        _check(
            builder,
            module_builder.operator_ne(builder.field(builder.use("records"), "len"), builder.int_of(3)),
            "records: length",
        ),
        _length_check(
            builder,
            builder.field(builder.call_method(builder.use("records"), "get", builder.int_of(2)), "data"),
            3,
            "records third",
        ),
        builder.let(
            "bytes_tuple",
            module_builder.as_(
                library("bytes_tuple"),
                builder.lower(
                    module_builder.call(
                        module_builder.builtin("types", "tuple"),
                        builder.tuple(bytes_type, module_builder.types_string()),
                    )
                ),
            ),
        ),
        _length_check(builder, module_builder.field(builder.use("bytes_tuple"), builder.number(0)), 3, "tuple"),
    ]
    top = [builder.let("lib", builder.import_local("lib", KINDS_LIB))]
    top += _count(builder, "rounds", "round", builder.int_of(2), round_)
    return top


def module(builder, kind):
    return {"library": _lib, "test": _test, "kinds_library": _kinds_lib, "kinds_test": _kinds_test}[kind](builder)
