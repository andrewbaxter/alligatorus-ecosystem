"""wasi-0.1.atz: WASI preview1 function types, derived from the upstream witx spec, in the llvm target's types (an llvm
app for wasm32 imports WASI's functions with them, llvm-wasm32.atz's `import_fn`).

Exports `module`, the import module name, and one field per function of the spec, `<name>_t`, its function type
in the target's types (a constant: an app passes `wasi.fd_write_t` to `import_fn` directly). The spec is parsed
when this module is built, and the export record is built from the parsed names by a const function, with the
compiler's expression constructors.
"""

from ..eco_mb import entry
from ..target_mb import (
    argument,
    accessor,
    and_bool,
    body,
    bool_type,
    const_function,
    count_let,
    count_loop,
    code_value_has_value,
    code_value_value,
    define_object,
    bool_false,
    error_code_value,
    function_definition,
    function_implementation,
    host_call,
    host_call_record,
    int_type,
    loc,
    lowered_object_type,
    construct,
    number,
    or_bool,
    push,
    return_method,
    string_type,
    object_type,
    to_string,
    eval_type,
    value_object_const_type,
    xx,
)

MODULE = "wasi_snapshot_preview1"

SPEC_REPO = "https://github.com/WebAssembly/WASI"

SPEC_COMMIT = "fae981bae14809d91f9bc2d63852d461f331d161"

FILE = "wasi-0.1.atz"
# The target module whose types the function types are made of.
TARGET = "llvm-ir-22.atz"


def _fn_def(builder, out, name, arg_type, ret):
    return function_definition(builder, out, "wasi", name, arg_type, ret)


def _fn_impl_void(builder, out, name, body_expr):
    sig = builder.function_signatures.pop(name)
    out.append(
        builder.function_implementation(
            builder.use(name + "_b"), sig[0], builder.option_type_none(), sig[2], builder.stage(body_expr)
        )
    )


def _sx_t(builder):
    return object_type(builder, "sx")


def _types_t(builder):
    return builder.map_type(string_type(builder), object_type(builder, "wt"))


def _byte_is(builder, b, c):
    return builder.equal(builder.module_builder.as_(b, int_type(builder)), number(builder, ord(c)))


def _atom_of(builder, node):
    return builder.call_method(node, "atom", builder.tuple())


def _kids_of(builder, node):
    return builder.call_method(node, "kids", builder.tuple())


def _kid(builder, node, i):
    """`i`: expr or int literal."""
    if isinstance(i, int):
        i = builder.int_of(i)
    return host_call_record(builder, "h_kid", entry("node", node), entry("i", i))


def _head(builder, node):
    return host_call(builder, "h_head", node)


def _is_ref(builder, atom):
    return host_call(builder, "h_is_ref", atom)


def _target_field(builder, name):
    return builder.field(builder.lower_use("target"), name)


def _target_type(builder, name):
    return builder.module_builder.as_(_target_field(builder, name), eval_type(builder))


def _ptr_of(builder, pointee):
    return builder.call(_target_field(builder, "h_ptr"), pointee)


def _value_type(builder, node):
    return host_call_record(builder, "h_value_type", entry("types", argument(builder, "types")), entry("node", node))


def _kind_of(builder, wt):
    return builder.call_method(wt, "kind", builder.tuple())


def _new_node(builder, atom):
    return construct(
        builder, "sx", entry("atom", atom), entry("kids", builder.list_new(lowered_object_type(builder, "sx")))
    )


def _put_type(builder, types, name, kind, repr_, elem):
    return builder.call_method(
        types,
        "put",
        builder.tuple(name, construct(builder, "wt", entry("kind", kind), entry("repr", repr_), entry("elem", elem))),
    )


def _spec_text(builder, file):
    return builder.sequence(
        builder.let(
            "f",
            builder.field(builder.import_git("w", SPEC_REPO, SPEC_COMMIT), "preview1", "witx", file),
        ),
        builder.return_(
            _utf8(
                builder,
                builder.module_builder.as_(
                    builder.call_method(
                        builder.use("f"),
                        "read",
                        builder.record(
                            entry("offset", builder.int_of(0)), entry("len", builder.field(builder.use("f"), "len"))
                        ),
                    ),
                    builder.list_type(builder.module_builder.types_byte()),
                ),
            )
        ),
    )


def _utf8(builder, bytes_):
    return builder.match_of(
        builder.call(builder.eval_builtin("str_from_utf8"), bytes_),
        "__s",
        None,
        entry("some", builder.use("__s")),
        entry("none", builder.module_builder.panic(builder.string("witx: spec text is not valid UTF-8"))),
    )


def _stack_top(builder):
    return builder.call_method(
        builder.use("stack"), "get", to_string(builder, builder.field(builder.use("st"), "depth"))
    )


def _set_st(builder, field, value):
    return builder.module_builder.set(builder.field(builder.use("st"), field), value)


def _st_is(builder, field, value):
    return builder.equal(builder.field(builder.use("st"), field), number(builder, value))


def _entry(builder, key, value):
    return builder.call(
        builder.eval_builtin("expr_record_entry"), builder.record(entry("key", key), entry("value", value))
    )


def _exports_const_fn(builder, x):
    """`wasi.exports fns`: the module's export record, `module` and `<name>_t` for each function in the parsed map
    `fns` (a constant `map(str, type)`), built as a record expression and evaluated in the caller's context.
    """
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), "wasi.exports: argument has no value")),
        ),
        builder.let(
            "host",
            builder.field(
                builder.call(
                    builder.module_builder.must_reinterpret(),
                    builder.tuple(code_value_value(builder, builder.use("argv")), value_object_const_type(builder)),
                ),
                "data",
            ),
        ),
        builder.let(
            "fns",
            builder.call(
                builder.module_builder.must_reinterpret(),
                builder.tuple(builder.use("host"), builder.map_type(string_type(builder), eval_type(builder))),
            ),
        ),
        builder.let("entries", builder.list_new(builder.module_builder.builtin("types", "expr_record_entry"))),
        push(
            builder,
            builder.use("entries"),
            _entry(builder, builder.stage(builder.string("module")), builder.stage(builder.string(MODULE))),
        ),
        builder.foreach(
            builder.use("fns"),
            "fn",
            push(
                builder,
                builder.use("entries"),
                _entry(
                    builder,
                    builder.stage(
                        builder.lower(
                            builder.concatenate(builder.field(builder.use("fn"), "key"), builder.string("_t"))
                        )
                    ),
                    builder.stage(builder.lower(builder.field(builder.use("fn"), "value"))),
                ),
            ),
        ),
        builder.return_(
            builder.call(
                builder.eval_builtin("const_eval"),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry(
                        "staged",
                        builder.call(
                            builder.eval_builtin("expr_record"),
                            builder.record(entry("loc", loc(builder)), entry("entries", builder.use("entries"))),
                        ),
                    ),
                ),
            )
        ),
    ]
    const_function(builder, x, "exports_b", "wasi.exports", body(builder, *parts))


def module(builder):
    x = []
    x.append(builder.let("target", builder.import_local("llvm", TARGET)))
    x.append(builder.let("d", builder.define()))
    x.append(builder.option_type_let())
    define_object(
        builder,
        x,
        "sx",
        "witx s-expression",
        builder.record(entry("atom", string_type(builder)), entry("kids", builder.list_type(_sx_t(builder)))),
    )
    accessor(builder, x, "sx", "atom", string_type(builder))
    accessor(builder, x, "sx", "kids", builder.list_type(_sx_t(builder)))
    define_object(
        builder,
        x,
        "wt",
        "witx type",
        builder.record(
            entry("kind", string_type(builder)),
            entry("repr", string_type(builder)),
            entry("elem", string_type(builder)),
        ),
    )
    accessor(builder, x, "wt", "kind", string_type(builder))
    accessor(builder, x, "wt", "repr", string_type(builder))
    accessor(builder, x, "wt", "elem", string_type(builder))

    _fn_def(
        builder,
        x,
        "h_kid",
        builder.record(entry("node", _sx_t(builder)), entry("i", int_type(builder))),
        _sx_t(builder),
    )
    function_implementation(
        builder,
        x,
        "h_kid",
        body(
            builder,
            builder.let("k", builder.record(entry("i", builder.int_of(0)))),
            builder.foreach(
                _kids_of(builder, argument(builder, "node")),
                "c",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("k"), "i"), argument(builder, "i")),
                        return_method(builder, builder.use("c")),
                    ),
                    builder.increment(builder.field(builder.use("k"), "i")),
                ),
            ),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("witx: node "),
                    _atom_of(builder, argument(builder, "node")),
                    builder.string(" has no child "),
                    to_string(builder, argument(builder, "i")),
                )
            ),
        ),
    )
    _fn_def(builder, x, "h_head", _sx_t(builder), string_type(builder))
    function_implementation(
        builder,
        x,
        "h_head",
        body(
            builder,
            builder.foreach(
                _kids_of(builder, builder.use("arg")), "c", return_method(builder, _atom_of(builder, builder.use("c")))
            ),
            builder.return_(builder.string_constant("")),
        ),
    )
    _fn_def(builder, x, "h_is_ref", string_type(builder), bool_type(builder))
    function_implementation(
        builder,
        x,
        "h_is_ref",
        body(
            builder,
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                return_method(builder, _byte_is(builder, builder.use("b"), "$")),
            ),
            builder.return_(bool_false(builder)),
        ),
    )

    _fn_def(builder, x, "h_parse", string_type(builder), _sx_t(builder))

    def flush():
        return builder.if_only(
            builder.module_builder.operator_gt(builder.field(builder.use("st"), "n"), number(builder, 0)),
            builder.sequence(
                push(
                    builder,
                    _kids_of(builder, _stack_top(builder)),
                    _new_node(builder, _utf8(builder, builder.field(builder.use("st"), "tok"))),
                ),
                _set_st(builder, "tok", builder.list_new(builder.module_builder.types_byte())),
                _set_st(builder, "n", builder.int_of(0)),
            ),
        )

    def push_byte():
        return builder.sequence(
            push(builder, builder.field(builder.use("st"), "tok"), builder.use("b")),
            builder.increment(builder.field(builder.use("st"), "n")),
        )

    on_open = builder.sequence(
        flush(),
        builder.let("node", _new_node(builder, builder.string_constant(""))),
        push(builder, _kids_of(builder, _stack_top(builder)), builder.use("node")),
        builder.increment(builder.field(builder.use("st"), "depth")),
        builder.call_method(
            builder.use("stack"),
            "put",
            builder.tuple(to_string(builder, builder.field(builder.use("st"), "depth")), builder.use("node")),
        ),
    )
    on_close = builder.sequence(
        flush(),
        builder.if_only(
            _st_is(builder, "depth", 0), builder.module_builder.panic(builder.string("witx: unbalanced ')'"))
        ),
        _set_st(
            builder,
            "depth",
            builder.module_builder.operator_sub(builder.field(builder.use("st"), "depth"), builder.int_of(1)),
        ),
    )
    is_space = or_bool(
        builder,
        _byte_is(builder, builder.use("b"), " "),
        or_bool(
            builder,
            _byte_is(builder, builder.use("b"), "\n"),
            or_bool(builder, _byte_is(builder, builder.use("b"), "\t"), _byte_is(builder, builder.use("b"), "\r")),
        ),
    )
    plain = builder.if_else(
        _byte_is(builder, builder.use("b"), ";"),
        builder.sequence(flush(), _set_st(builder, "comment", builder.int_of(1))),
        builder.if_else(
            _byte_is(builder, builder.use("b"), '"'),
            builder.sequence(
                flush(),
                _set_st(builder, "quoted", builder.int_of(1)),
                builder.increment(builder.field(builder.use("st"), "n")),
            ),
            builder.if_else(
                _byte_is(builder, builder.use("b"), "("),
                on_open,
                builder.if_else(
                    _byte_is(builder, builder.use("b"), ")"),
                    on_close,
                    builder.if_else(is_space, flush(), push_byte()),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_parse",
        body(
            builder,
            builder.let("root", _new_node(builder, builder.string_constant(""))),
            builder.let("stack", builder.map_new(string_type(builder), lowered_object_type(builder, "sx"))),
            builder.call_method(builder.use("stack"), "put", builder.tuple(builder.string("0"), builder.use("root"))),
            builder.let(
                "st",
                builder.record(
                    entry("depth", builder.int_of(0)),
                    entry("tok", builder.list_new(builder.module_builder.types_byte())),
                    entry("n", builder.int_of(0)),
                    entry("comment", builder.int_of(0)),
                    entry("quoted", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.if_else(
                    _st_is(builder, "comment", 1),
                    builder.if_only(
                        _byte_is(builder, builder.use("b"), "\n"), _set_st(builder, "comment", builder.int_of(0))
                    ),
                    builder.if_else(
                        _st_is(builder, "quoted", 1),
                        builder.if_else(
                            _byte_is(builder, builder.use("b"), '"'),
                            builder.sequence(_set_st(builder, "quoted", builder.int_of(0)), flush()),
                            push_byte(),
                        ),
                        plain,
                    ),
                ),
            ),
            flush(),
            builder.if_only(
                builder.not_(_st_is(builder, "depth", 0)),
                builder.module_builder.panic(builder.string("witx: unbalanced '('")),
            ),
            builder.return_(builder.use("root")),
        ),
    )

    _fn_def(
        builder,
        x,
        "h_types",
        builder.record(entry("root", _sx_t(builder)), entry("types", _types_t(builder))),
        builder.tuple(),
    )

    def name():
        return _atom_of(builder, _kid(builder, builder.use("n"), 1))

    def def_():
        return builder.use("def")

    _fn_impl_void(
        builder,
        x,
        "h_types",
        builder.foreach(
            _kids_of(builder, argument(builder, "root")),
            "n",
            builder.if_only(
                builder.equal(_head(builder, builder.use("n")), builder.string("typename")),
                builder.sequence(
                    builder.let("def", _kid(builder, builder.use("n"), 2)),
                    builder.let("dh", _head(builder, def_())),
                    builder.if_else(
                        builder.not_(builder.equal(_atom_of(builder, def_()), builder.string(""))),
                        _put_type(
                            builder,
                            argument(builder, "types"),
                            name(),
                            builder.string_constant("scalar"),
                            _atom_of(builder, def_()),
                            builder.string_constant(""),
                        ),
                        builder.if_else(
                            builder.equal(builder.use("dh"), builder.string("handle")),
                            _put_type(
                                builder,
                                argument(builder, "types"),
                                name(),
                                builder.string_constant("handle"),
                                builder.string_constant("i32"),
                                builder.string_constant(""),
                            ),
                            builder.if_else(
                                or_bool(
                                    builder,
                                    builder.equal(builder.use("dh"), builder.string("enum")),
                                    builder.equal(builder.use("dh"), builder.string("flags")),
                                ),
                                _put_type(
                                    builder,
                                    argument(builder, "types"),
                                    name(),
                                    builder.use("dh"),
                                    _atom_of(builder, _kid(builder, _kid(builder, def_(), 1), 2)),
                                    builder.string_constant(""),
                                ),
                                builder.if_else(
                                    builder.equal(builder.use("dh"), builder.string("list")),
                                    _put_type(
                                        builder,
                                        argument(builder, "types"),
                                        name(),
                                        builder.string_constant("list"),
                                        builder.string_constant(""),
                                        _atom_of(builder, _kid(builder, def_(), 1)),
                                    ),
                                    builder.if_else(
                                        or_bool(
                                            builder,
                                            builder.equal(builder.use("dh"), builder.string("record")),
                                            builder.equal(builder.use("dh"), builder.string("union")),
                                        ),
                                        _put_type(
                                            builder,
                                            argument(builder, "types"),
                                            name(),
                                            builder.use("dh"),
                                            builder.string_constant(""),
                                            builder.string_constant(""),
                                        ),
                                        builder.module_builder.panic(
                                            builder.concatenate(
                                                builder.string("witx: unsupported type definition "),
                                                builder.use("dh"),
                                                builder.string(" for "),
                                                name(),
                                            )
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    _fn_def(builder, x, "h_scalar", string_type(builder), eval_type(builder))
    cases = []
    for witx_name, target_name in [
        ("u8", "u8"),
        ("u16", "u16"),
        ("u32", "u32"),
        ("u64", "u64"),
        ("s8", "i8"),
        ("s16", "i16"),
        ("s32", "i32"),
        ("s64", "i64"),
        ("char", "u32"),
        ("f32", "f32"),
        ("f64", "f64"),
    ]:
        cases.append(
            builder.if_only(
                builder.equal(builder.use("arg"), builder.string(witx_name)),
                return_method(builder, _target_type(builder, target_name)),
            )
        )
    cases.append(
        builder.module_builder.panic(
            builder.concatenate(builder.string("witx: not a scalar type: "), builder.use("arg"))
        )
    )
    function_implementation(builder, x, "h_scalar", body(builder, *cases))
    _fn_def(
        builder,
        x,
        "h_value_type",
        builder.record(entry("types", _types_t(builder)), entry("node", _sx_t(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "h_value_type",
        body(
            builder,
            builder.let("atom", _atom_of(builder, argument(builder, "node"))),
            builder.if_only(
                builder.equal(builder.use("atom"), builder.string("")),
                builder.sequence(
                    builder.let("form", _atom_of(builder, _kid(builder, argument(builder, "node"), 1))),
                    builder.if_only(
                        builder.not_(
                            and_bool(
                                builder,
                                builder.equal(_head(builder, argument(builder, "node")), builder.string("@witx")),
                                or_bool(
                                    builder,
                                    builder.equal(builder.use("form"), builder.string("pointer")),
                                    builder.equal(builder.use("form"), builder.string("const_pointer")),
                                ),
                            )
                        ),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("witx: unsupported type form "),
                                _head(builder, argument(builder, "node")),
                            )
                        ),
                    ),
                    return_method(
                        builder, _ptr_of(builder, _value_type(builder, _kid(builder, argument(builder, "node"), 2)))
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(_is_ref(builder, builder.use("atom"))),
                return_method(builder, host_call(builder, "h_scalar", builder.use("atom"))),
            ),
            builder.let("wt", builder.call_method(argument(builder, "types"), "get", builder.use("atom"))),
            builder.let("kind", _kind_of(builder, builder.use("wt"))),
            builder.if_only(
                builder.equal(builder.use("kind"), builder.string("handle")),
                return_method(builder, _target_type(builder, "i32")),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.equal(builder.use("kind"), builder.string("record")),
                    builder.equal(builder.use("kind"), builder.string("union")),
                ),
                return_method(builder, _target_type(builder, "void")),
            ),
            builder.if_only(
                builder.equal(builder.use("kind"), builder.string("list")),
                builder.module_builder.panic(
                    builder.concatenate(builder.string("witx: list type used by value: "), builder.use("atom"))
                ),
            ),
            builder.return_(
                host_call(builder, "h_scalar", builder.call_method(builder.use("wt"), "repr", builder.tuple()))
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_param",
        builder.record(
            entry("types", _types_t(builder)),
            entry("node", _sx_t(builder)),
            entry("out", builder.list_type(eval_type(builder))),
        ),
        builder.tuple(),
    )
    _fn_impl_void(
        builder,
        x,
        "h_param",
        builder.sequence(
            builder.let("tn", _kid(builder, argument(builder, "node"), 2)),
            builder.let("atom", _atom_of(builder, builder.use("tn"))),
            builder.let(
                "is_list",
                and_bool(
                    builder,
                    _is_ref(builder, builder.use("atom")),
                    builder.equal(
                        _kind_of(builder, builder.call_method(argument(builder, "types"), "get", builder.use("atom"))),
                        builder.string("list"),
                    ),
                ),
            ),
            builder.if_else(
                builder.equal(builder.use("atom"), builder.string("string")),
                builder.sequence(
                    push(builder, argument(builder, "out"), _ptr_of(builder, _target_field(builder, "u8"))),
                    push(builder, argument(builder, "out"), _target_field(builder, "u32")),
                ),
                builder.if_else(
                    builder.use("is_list"),
                    builder.sequence(
                        push(builder, argument(builder, "out"), _ptr_of(builder, _target_field(builder, "void"))),
                        push(builder, argument(builder, "out"), _target_field(builder, "u32")),
                    ),
                    push(builder, argument(builder, "out"), _value_type(builder, builder.use("tn"))),
                ),
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_result",
        builder.record(
            entry("types", _types_t(builder)),
            entry("node", _sx_t(builder)),
            entry("out", builder.list_type(eval_type(builder))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "h_result",
        body(
            builder,
            builder.let("ex", _kid(builder, argument(builder, "node"), 2)),
            builder.if_only(
                builder.not_(builder.equal(_head(builder, builder.use("ex")), builder.string("expected"))),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("witx: unsupported result form "), _head(builder, builder.use("ex"))
                    )
                ),
            ),
            count_let(builder, "nk"),
            count_loop(builder, "nk", _kids_of(builder, builder.use("ex"))),
            builder.let("oks", builder.list_new(lowered_object_type(builder, "sx"))),
            builder.if_only(
                builder.equal(builder.field(builder.use("nk"), "v"), number(builder, 3)),
                builder.sequence(
                    builder.let("okn", _kid(builder, builder.use("ex"), 1)),
                    builder.if_else(
                        builder.equal(_head(builder, builder.use("okn")), builder.string("tuple")),
                        builder.sequence(
                            builder.let("ti", builder.record(entry("i", builder.int_of(0)))),
                            builder.foreach(
                                _kids_of(builder, builder.use("okn")),
                                "tk",
                                builder.sequence(
                                    builder.if_only(
                                        builder.module_builder.operator_gt(
                                            builder.field(builder.use("ti"), "i"), number(builder, 0)
                                        ),
                                        push(builder, builder.use("oks"), builder.use("tk")),
                                    ),
                                    builder.increment(builder.field(builder.use("ti"), "i")),
                                ),
                            ),
                        ),
                        push(builder, builder.use("oks"), builder.use("okn")),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("oks"),
                "ok",
                push(builder, argument(builder, "out"), _ptr_of(builder, _value_type(builder, builder.use("ok")))),
            ),
            builder.let(
                "errn",
                _kid(
                    builder,
                    _kid(
                        builder,
                        builder.use("ex"),
                        builder.module_builder.operator_sub(builder.field(builder.use("nk"), "v"), builder.int_of(1)),
                    ),
                    1,
                ),
            ),
            builder.return_(_value_type(builder, builder.use("errn"))),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_fn_types",
        builder.record(
            entry("root", _sx_t(builder)),
            entry("types", _types_t(builder)),
            entry("fns", builder.map_type(string_type(builder), eval_type(builder))),
        ),
        builder.tuple(),
    )
    _fn_impl_void(
        builder,
        x,
        "h_fn_types",
        builder.foreach(
            _kids_of(builder, argument(builder, "root")),
            "m",
            builder.if_only(
                builder.equal(_head(builder, builder.use("m")), builder.string("module")),
                builder.foreach(
                    _kids_of(builder, builder.use("m")),
                    "f",
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(_head(builder, builder.use("f")), builder.string("@interface")),
                            builder.equal(
                                _atom_of(builder, _kid(builder, builder.use("f"), 1)), builder.string("func")
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "name", _atom_of(builder, _kid(builder, _kid(builder, builder.use("f"), 2), 1))
                            ),
                            builder.let("params", builder.list_new(eval_type(builder))),
                            builder.let("ret", builder.record(entry("v", builder.option_type_lowered_none()))),
                            builder.foreach(
                                _kids_of(builder, builder.use("f")),
                                "p",
                                builder.sequence(
                                    builder.if_only(
                                        builder.equal(_head(builder, builder.use("p")), builder.string("param")),
                                        host_call_record(
                                            builder,
                                            "h_param",
                                            entry("types", argument(builder, "types")),
                                            entry("node", builder.use("p")),
                                            entry("out", builder.use("params")),
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.equal(_head(builder, builder.use("p")), builder.string("result")),
                                        builder.module_builder.set(
                                            builder.field(builder.use("ret"), "v"),
                                            builder.option_type_lowered_some(
                                                host_call_record(
                                                    builder,
                                                    "h_result",
                                                    entry("types", argument(builder, "types")),
                                                    entry("node", builder.use("p")),
                                                    entry("out", builder.use("params")),
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                argument(builder, "fns"),
                                "put",
                                builder.tuple(
                                    builder.use("name"),
                                    builder.call(
                                        _target_field(builder, "h_fn"),
                                        builder.record(
                                            entry("params", builder.use("params")),
                                            entry(
                                                "ret",
                                                builder.if_else(
                                                    builder.field(builder.use("ret"), "v", "is_some"),
                                                    builder.field(builder.use("ret"), "v", "value"),
                                                    _target_type(builder, "void"),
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
    )
    _exports_const_fn(builder, x)
    x.append(builder.finish(builder.use("d")))
    x.append(
        builder.return_(
            builder.record(
                entry("parse", builder.use("h_parse")),
                entry("types", builder.use("h_types")),
                entry("fn_types", builder.use("h_fn_types")),
                entry("exports", builder.field(builder.use("exports_b"), "func")),
                entry("wt_t", object_type(builder, "wt")),
            )
        )
    )

    # The witx parser runs at the stage above: `exports` is a const function and takes the parsed function types as
    # constants, so the parse (the next level) and the parsed types (this one) are constants to it.
    y = []
    y.append(builder.let("k", builder.lower(builder.module_builder.sequence(x))))
    y.append(
        builder.let(
            "typenames",
            builder.call(builder.field(builder.use("k"), "parse"), _spec_text(builder, "typenames.witx")),
        )
    )
    y.append(
        builder.let(
            "preview1",
            builder.call(builder.field(builder.use("k"), "parse"), _spec_text(builder, "wasi_snapshot_preview1.witx")),
        )
    )
    y.append(builder.let("types", builder.map_new(string_type(builder), builder.field(builder.use("k"), "wt_t"))))
    y.append(
        builder.call(
            builder.field(builder.use("k"), "types"),
            builder.record(entry("root", builder.use("typenames")), entry("types", builder.use("types"))),
        )
    )
    y.append(builder.let("fns", builder.map_new(string_type(builder), eval_type(builder))))
    y.append(
        builder.call(
            builder.field(builder.use("k"), "fn_types"),
            builder.record(
                entry("root", builder.use("preview1")),
                entry("types", builder.use("types")),
                entry("fns", builder.use("fns")),
            ),
        )
    )
    y.append(
        builder.return_(
            builder.record(
                entry("fns", builder.use("fns")), entry("exports", builder.field(builder.use("k"), "exports"))
            )
        )
    )

    top = []
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(y))))
    top.append(
        builder.return_(
            builder.call(builder.field(builder.use("k"), "exports"), builder.field(builder.use("k"), "fns"))
        )
    )
    return top
