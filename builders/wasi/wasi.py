"""wasi_0_1.atz: WASI preview1 function types, derived from the upstream witx spec, in the llvm target's types (an llvm
app for wasm32 imports WASI's functions with them, llvm_wasm32.atz's `import_function`).

Exports `module`, the import module name, and one field per function of the spec, `<name>_t`, its function type
in the target's types (a constant: an app passes `wasi.fd_write_t` to `import_function` directly). The spec is parsed
when this module is built, and the export record is built from the parsed names by a const function, with the
compiler's expression constructors.
"""

from ..source_builder import entry
from ..target_builder import (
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

FILE = "wasi_0_1.atz"
# The target module whose types the function types are made of.
TARGET = "llvm_ir_22.atz"


def _function_definition(builder, out, name, argument_type, result_type):
    return function_definition(builder, out, "wasi", name, argument_type, result_type)


def _function_implementation_void(builder, out, name, body_expression):
    signature = builder.function_signatures.pop(name)
    out.append(
        builder.function_implementation(
            builder.use(name + "_definition"),
            signature[0],
            builder.option_type_none(),
            signature[2],
            builder.stage(body_expression),
        )
    )


def _s_expression_type(builder):
    return object_type(builder, "s_expression")


def _type_map_type(builder):
    return builder.map_type(string_type(builder), object_type(builder, "witx_type"))


def _byte_is(builder, byte, character):
    return builder.equal(builder.module_builder.as_(byte, int_type(builder)), number(builder, ord(character)))


def _atom_of(builder, node):
    return builder.call_method(node, "atom", builder.tuple())


def _children_of(builder, node):
    return builder.call_method(node, "children", builder.tuple())


def _child(builder, node, index):
    """`index`: expr or int literal."""
    if isinstance(index, int):
        index = builder.int_of(index)
    return host_call_record(builder, "host_child", entry("node", node), entry("index", index))


def _head(builder, node):
    return host_call(builder, "host_head", node)


def _is_reference(builder, atom):
    return host_call(builder, "host_is_reference", atom)


def _target_field(builder, name):
    return builder.field(builder.lower_use("target"), name)


def _target_type(builder, name):
    return builder.module_builder.as_(_target_field(builder, name), eval_type(builder))


def _pointer_of(builder, pointee):
    return builder.call(_target_field(builder, "host_pointer"), pointee)


def _value_type(builder, node):
    return host_call_record(builder, "host_value_type", entry("types", argument(builder, "types")), entry("node", node))


def _kind_of(builder, witx_type):
    return builder.call_method(witx_type, "kind", builder.tuple())


def _new_node(builder, atom):
    return construct(
        builder,
        "s_expression",
        entry("atom", atom),
        entry("children", builder.list_new(lowered_object_type(builder, "s_expression"))),
    )


def _put_type(builder, types, name, kind, representation, element):
    return builder.call_method(
        types,
        "put",
        builder.tuple(
            name,
            construct(
                builder,
                "witx_type",
                entry("kind", kind),
                entry("representation", representation),
                entry("element", element),
            ),
        ),
    )


def _spec_text(builder, file):
    return _utf8(
        builder,
        builder.module_builder.as_(
            builder.file_bytes(builder.open_git(SPEC_REPO, SPEC_COMMIT, "preview1/witx/" + file)),
            builder.list_type(builder.module_builder.types_byte()),
        ),
    )


def _utf8(builder, bytes_):
    return builder.match_of(
        builder.call(builder.eval_builtin("str_from_utf8"), bytes_),
        "__string",
        None,
        entry("some", builder.use("__string")),
        entry("none", builder.module_builder.panic(builder.string("witx: spec text is not valid UTF-8"))),
    )


def _stack_top(builder):
    return builder.call_method(
        builder.use("stack"), "get", to_string(builder, builder.field(builder.use("state"), "depth"))
    )


def _set_state(builder, field, value):
    return builder.module_builder.set(builder.field(builder.use("state"), field), value)


def _state_is(builder, field, value):
    return builder.equal(builder.field(builder.use("state"), field), number(builder, value))


def _entry(builder, key, value):
    return builder.call(
        builder.eval_builtin("expr_record_entry"), builder.record(entry("key", key), entry("value", value))
    )


def _exports_const_function(builder, statements):
    """`wasi.exports functions`: the module's export record, `module` and `<name>_t` for each function in the parsed map
    `functions` (a constant `map(str, type)`), built as a record expression and evaluated in the caller's context.
    """
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), "wasi.exports: argument has no value")),
        ),
        builder.let(
            "host_value",
            builder.field(
                builder.call(
                    builder.module_builder.must_reinterpret(),
                    builder.tuple(
                        code_value_value(builder, builder.use("argument_value")), value_object_const_type(builder)
                    ),
                ),
                "data",
            ),
        ),
        builder.let(
            "functions",
            builder.call(
                builder.module_builder.must_reinterpret(),
                builder.tuple(builder.use("host_value"), builder.map_type(string_type(builder), eval_type(builder))),
            ),
        ),
        builder.let("entries", builder.list_new(builder.module_builder.builtin("types", "expr_record_entry"))),
        push(
            builder,
            builder.use("entries"),
            _entry(builder, builder.stage(builder.string("module")), builder.stage(builder.string(MODULE))),
        ),
        builder.foreach(
            builder.use("functions"),
            "function",
            push(
                builder,
                builder.use("entries"),
                _entry(
                    builder,
                    builder.stage(
                        builder.lower(
                            builder.concatenate(builder.field(builder.use("function"), "key"), builder.string("_type"))
                        )
                    ),
                    builder.stage(builder.lower(builder.field(builder.use("function"), "value"))),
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
    const_function(builder, statements, "exports_definition", "wasi.exports", body(builder, *parts))


def module(builder):
    inner_statements = []
    inner_statements.append(builder.let("target", builder.import_local("llvm", TARGET)))
    inner_statements.append(builder.let("definer", builder.define()))
    inner_statements.append(builder.option_type_let())
    define_object(
        builder,
        inner_statements,
        "s_expression",
        "witx s-expression",
        builder.record(
            entry("atom", string_type(builder)), entry("children", builder.list_type(_s_expression_type(builder)))
        ),
    )
    accessor(builder, inner_statements, "s_expression", "atom", string_type(builder))
    accessor(builder, inner_statements, "s_expression", "children", builder.list_type(_s_expression_type(builder)))
    define_object(
        builder,
        inner_statements,
        "witx_type",
        "witx type",
        builder.record(
            entry("kind", string_type(builder)),
            entry("representation", string_type(builder)),
            entry("element", string_type(builder)),
        ),
    )
    accessor(builder, inner_statements, "witx_type", "kind", string_type(builder))
    accessor(builder, inner_statements, "witx_type", "representation", string_type(builder))
    accessor(builder, inner_statements, "witx_type", "element", string_type(builder))

    _function_definition(
        builder,
        inner_statements,
        "host_child",
        builder.record(entry("node", _s_expression_type(builder)), entry("index", int_type(builder))),
        _s_expression_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_child",
        body(
            builder,
            builder.let("counter", builder.record(entry("index", builder.int_of(0)))),
            builder.foreach(
                _children_of(builder, argument(builder, "node")),
                "child",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("counter"), "index"), argument(builder, "index")),
                        return_method(builder, builder.use("child")),
                    ),
                    builder.increment(builder.field(builder.use("counter"), "index")),
                ),
            ),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("witx: node "),
                    _atom_of(builder, argument(builder, "node")),
                    builder.string(" has no child "),
                    to_string(builder, argument(builder, "index")),
                )
            ),
        ),
    )
    _function_definition(builder, inner_statements, "host_head", _s_expression_type(builder), string_type(builder))
    function_implementation(
        builder,
        inner_statements,
        "host_head",
        body(
            builder,
            builder.foreach(
                _children_of(builder, builder.use("arg")),
                "child",
                return_method(builder, _atom_of(builder, builder.use("child"))),
            ),
            builder.return_(builder.string_constant("")),
        ),
    )
    _function_definition(builder, inner_statements, "host_is_reference", string_type(builder), bool_type(builder))
    function_implementation(
        builder,
        inner_statements,
        "host_is_reference",
        body(
            builder,
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                return_method(builder, _byte_is(builder, builder.use("byte"), "$")),
            ),
            builder.return_(bool_false(builder)),
        ),
    )

    _function_definition(builder, inner_statements, "host_parse", string_type(builder), _s_expression_type(builder))

    def flush():
        return builder.if_only(
            builder.module_builder.operator_gt(builder.field(builder.use("state"), "count"), number(builder, 0)),
            builder.sequence(
                push(
                    builder,
                    _children_of(builder, _stack_top(builder)),
                    _new_node(builder, _utf8(builder, builder.field(builder.use("state"), "token"))),
                ),
                _set_state(builder, "token", builder.list_new(builder.module_builder.types_byte())),
                _set_state(builder, "count", builder.int_of(0)),
            ),
        )

    def push_byte():
        return builder.sequence(
            push(builder, builder.field(builder.use("state"), "token"), builder.use("byte")),
            builder.increment(builder.field(builder.use("state"), "count")),
        )

    on_open = builder.sequence(
        builder.let("node", _new_node(builder, builder.string_constant(""))),
        push(builder, _children_of(builder, _stack_top(builder)), builder.use("node")),
        builder.increment(builder.field(builder.use("state"), "depth")),
        builder.call_method(
            builder.use("stack"),
            "put",
            builder.tuple(to_string(builder, builder.field(builder.use("state"), "depth")), builder.use("node")),
        ),
    )
    on_close = builder.sequence(
        builder.if_only(
            _state_is(builder, "depth", 0), builder.module_builder.panic(builder.string("witx: unbalanced ')'"))
        ),
        _set_state(
            builder,
            "depth",
            builder.module_builder.operator_sub(builder.field(builder.use("state"), "depth"), builder.int_of(1)),
        ),
    )
    is_space = or_bool(
        builder,
        _byte_is(builder, builder.use("byte"), " "),
        or_bool(
            builder,
            _byte_is(builder, builder.use("byte"), "\n"),
            or_bool(
                builder, _byte_is(builder, builder.use("byte"), "\t"), _byte_is(builder, builder.use("byte"), "\r")
            ),
        ),
    )
    # a byte outside a comment ends the pending token (`flush`) when it is a quote in a quoted token, or, outside one,
    # a comment start, a quote, a parenthesis or a space; then it acts
    ends_token = builder.if_else(
        _state_is(builder, "quoted", 1),
        _byte_is(builder, builder.use("byte"), '"'),
        or_bool(
            builder,
            _byte_is(builder, builder.use("byte"), ";"),
            or_bool(
                builder,
                _byte_is(builder, builder.use("byte"), '"'),
                or_bool(
                    builder,
                    _byte_is(builder, builder.use("byte"), "("),
                    or_bool(builder, _byte_is(builder, builder.use("byte"), ")"), is_space),
                ),
            ),
        ),
    )
    plain = builder.if_else(
        _byte_is(builder, builder.use("byte"), ";"),
        _set_state(builder, "comment", builder.int_of(1)),
        builder.if_else(
            _byte_is(builder, builder.use("byte"), '"'),
            builder.sequence(
                _set_state(builder, "quoted", builder.int_of(1)),
                builder.increment(builder.field(builder.use("state"), "count")),
            ),
            builder.if_else(
                _byte_is(builder, builder.use("byte"), "("),
                on_open,
                builder.if_else(
                    _byte_is(builder, builder.use("byte"), ")"),
                    on_close,
                    builder.if_only(builder.not_(is_space), push_byte()),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_parse",
        body(
            builder,
            builder.let("root", _new_node(builder, builder.string_constant(""))),
            builder.let("stack", builder.map_new(string_type(builder), lowered_object_type(builder, "s_expression"))),
            builder.call_method(builder.use("stack"), "put", builder.tuple(builder.string("0"), builder.use("root"))),
            builder.let(
                "state",
                builder.record(
                    entry("depth", builder.int_of(0)),
                    entry("token", builder.list_new(builder.module_builder.types_byte())),
                    entry("count", builder.int_of(0)),
                    entry("comment", builder.int_of(0)),
                    entry("quoted", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.if_else(
                    _state_is(builder, "comment", 1),
                    builder.if_only(
                        _byte_is(builder, builder.use("byte"), "\n"), _set_state(builder, "comment", builder.int_of(0))
                    ),
                    builder.sequence(
                        builder.if_only(ends_token, flush()),
                        builder.if_else(
                            _state_is(builder, "quoted", 1),
                            builder.if_else(
                                _byte_is(builder, builder.use("byte"), '"'),
                                _set_state(builder, "quoted", builder.int_of(0)),
                                push_byte(),
                            ),
                            plain,
                        ),
                    ),
                ),
            ),
            flush(),
            builder.if_only(
                builder.not_(_state_is(builder, "depth", 0)),
                builder.module_builder.panic(builder.string("witx: unbalanced '('")),
            ),
            builder.return_(builder.use("root")),
        ),
    )

    _function_definition(
        builder,
        inner_statements,
        "host_types",
        builder.record(entry("root", _s_expression_type(builder)), entry("types", _type_map_type(builder))),
        builder.tuple(),
    )

    def name():
        return _atom_of(builder, _child(builder, builder.use("declaration"), 1))

    def definition():
        return builder.use("definition")

    _function_implementation_void(
        builder,
        inner_statements,
        "host_types",
        builder.foreach(
            _children_of(builder, argument(builder, "root")),
            "declaration",
            builder.if_only(
                builder.equal(_head(builder, builder.use("declaration")), builder.string("typename")),
                builder.sequence(
                    builder.let("definition", _child(builder, builder.use("declaration"), 2)),
                    builder.let("definition_head", _head(builder, definition())),
                    builder.if_else(
                        builder.not_(builder.equal(_atom_of(builder, definition()), builder.string(""))),
                        _put_type(
                            builder,
                            argument(builder, "types"),
                            name(),
                            builder.string_constant("scalar"),
                            _atom_of(builder, definition()),
                            builder.string_constant(""),
                        ),
                        builder.if_else(
                            builder.equal(builder.use("definition_head"), builder.string("handle")),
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
                                    builder.equal(builder.use("definition_head"), builder.string("enum")),
                                    builder.equal(builder.use("definition_head"), builder.string("flags")),
                                ),
                                _put_type(
                                    builder,
                                    argument(builder, "types"),
                                    name(),
                                    builder.use("definition_head"),
                                    _atom_of(builder, _child(builder, _child(builder, definition(), 1), 2)),
                                    builder.string_constant(""),
                                ),
                                builder.if_else(
                                    builder.equal(builder.use("definition_head"), builder.string("list")),
                                    _put_type(
                                        builder,
                                        argument(builder, "types"),
                                        name(),
                                        builder.string_constant("list"),
                                        builder.string_constant(""),
                                        _atom_of(builder, _child(builder, definition(), 1)),
                                    ),
                                    builder.if_else(
                                        or_bool(
                                            builder,
                                            builder.equal(builder.use("definition_head"), builder.string("record")),
                                            builder.equal(builder.use("definition_head"), builder.string("union")),
                                        ),
                                        _put_type(
                                            builder,
                                            argument(builder, "types"),
                                            name(),
                                            builder.use("definition_head"),
                                            builder.string_constant(""),
                                            builder.string_constant(""),
                                        ),
                                        builder.module_builder.panic(
                                            builder.concatenate(
                                                builder.string("witx: unsupported type definition "),
                                                builder.use("definition_head"),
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

    _function_definition(builder, inner_statements, "host_scalar", string_type(builder), eval_type(builder))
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
    function_implementation(builder, inner_statements, "host_scalar", body(builder, *cases))
    _function_definition(
        builder,
        inner_statements,
        "host_value_type",
        builder.record(entry("types", _type_map_type(builder)), entry("node", _s_expression_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_value_type",
        body(
            builder,
            builder.let("atom", _atom_of(builder, argument(builder, "node"))),
            builder.if_only(
                builder.equal(builder.use("atom"), builder.string("")),
                builder.sequence(
                    builder.let("form", _atom_of(builder, _child(builder, argument(builder, "node"), 1))),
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
                        builder,
                        _pointer_of(builder, _value_type(builder, _child(builder, argument(builder, "node"), 2))),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(_is_reference(builder, builder.use("atom"))),
                return_method(builder, host_call(builder, "host_scalar", builder.use("atom"))),
            ),
            builder.let("witx_type", builder.call_method(argument(builder, "types"), "get", builder.use("atom"))),
            builder.let("kind", _kind_of(builder, builder.use("witx_type"))),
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
                host_call(
                    builder,
                    "host_scalar",
                    builder.call_method(builder.use("witx_type"), "representation", builder.tuple()),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_parameter",
        builder.record(
            entry("types", _type_map_type(builder)),
            entry("node", _s_expression_type(builder)),
            entry("out", builder.list_type(eval_type(builder))),
        ),
        builder.tuple(),
    )
    _function_implementation_void(
        builder,
        inner_statements,
        "host_parameter",
        builder.sequence(
            builder.let("type_node", _child(builder, argument(builder, "node"), 2)),
            builder.let("atom", _atom_of(builder, builder.use("type_node"))),
            builder.let(
                "is_list",
                and_bool(
                    builder,
                    _is_reference(builder, builder.use("atom")),
                    builder.equal(
                        _kind_of(builder, builder.call_method(argument(builder, "types"), "get", builder.use("atom"))),
                        builder.string("list"),
                    ),
                ),
            ),
            builder.if_else(
                builder.equal(builder.use("atom"), builder.string("string")),
                builder.sequence(
                    push(builder, argument(builder, "out"), _pointer_of(builder, _target_field(builder, "u8"))),
                    push(builder, argument(builder, "out"), _target_field(builder, "u32")),
                ),
                builder.if_else(
                    builder.use("is_list"),
                    builder.sequence(
                        push(builder, argument(builder, "out"), _pointer_of(builder, _target_field(builder, "void"))),
                        push(builder, argument(builder, "out"), _target_field(builder, "u32")),
                    ),
                    push(builder, argument(builder, "out"), _value_type(builder, builder.use("type_node"))),
                ),
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_result",
        builder.record(
            entry("types", _type_map_type(builder)),
            entry("node", _s_expression_type(builder)),
            entry("out", builder.list_type(eval_type(builder))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_result",
        body(
            builder,
            builder.let("expected", _child(builder, argument(builder, "node"), 2)),
            builder.if_only(
                builder.not_(builder.equal(_head(builder, builder.use("expected")), builder.string("expected"))),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("witx: unsupported result form "), _head(builder, builder.use("expected"))
                    )
                ),
            ),
            count_let(builder, "child_count"),
            count_loop(builder, "child_count", _children_of(builder, builder.use("expected"))),
            builder.let("ok_nodes", builder.list_new(lowered_object_type(builder, "s_expression"))),
            builder.if_only(
                builder.equal(builder.field(builder.use("child_count"), "value"), number(builder, 3)),
                builder.sequence(
                    builder.let("ok_node", _child(builder, builder.use("expected"), 1)),
                    builder.if_else(
                        builder.equal(_head(builder, builder.use("ok_node")), builder.string("tuple")),
                        builder.sequence(
                            builder.let("tuple_index", builder.record(entry("index", builder.int_of(0)))),
                            builder.foreach(
                                _children_of(builder, builder.use("ok_node")),
                                "tuple_child",
                                builder.sequence(
                                    builder.if_only(
                                        builder.module_builder.operator_gt(
                                            builder.field(builder.use("tuple_index"), "index"), number(builder, 0)
                                        ),
                                        push(builder, builder.use("ok_nodes"), builder.use("tuple_child")),
                                    ),
                                    builder.increment(builder.field(builder.use("tuple_index"), "index")),
                                ),
                            ),
                        ),
                        push(builder, builder.use("ok_nodes"), builder.use("ok_node")),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("ok_nodes"),
                "ok_type_node",
                push(
                    builder,
                    argument(builder, "out"),
                    _pointer_of(builder, _value_type(builder, builder.use("ok_type_node"))),
                ),
            ),
            builder.let(
                "error_node",
                _child(
                    builder,
                    _child(
                        builder,
                        builder.use("expected"),
                        builder.module_builder.operator_sub(
                            builder.field(builder.use("child_count"), "value"), builder.int_of(1)
                        ),
                    ),
                    1,
                ),
            ),
            builder.return_(_value_type(builder, builder.use("error_node"))),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_function_types",
        builder.record(
            entry("root", _s_expression_type(builder)),
            entry("types", _type_map_type(builder)),
            entry("functions", builder.map_type(string_type(builder), eval_type(builder))),
        ),
        builder.tuple(),
    )
    _function_implementation_void(
        builder,
        inner_statements,
        "host_function_types",
        builder.foreach(
            _children_of(builder, argument(builder, "root")),
            "module_node",
            builder.if_only(
                builder.equal(_head(builder, builder.use("module_node")), builder.string("module")),
                builder.foreach(
                    _children_of(builder, builder.use("module_node")),
                    "function_node",
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(_head(builder, builder.use("function_node")), builder.string("@interface")),
                            builder.equal(
                                _atom_of(builder, _child(builder, builder.use("function_node"), 1)),
                                builder.string("func"),
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "name",
                                _atom_of(builder, _child(builder, _child(builder, builder.use("function_node"), 2), 1)),
                            ),
                            builder.let("parameters", builder.list_new(eval_type(builder))),
                            builder.let("result", builder.record(entry("value", builder.option_type_lowered_none()))),
                            builder.foreach(
                                _children_of(builder, builder.use("function_node")),
                                "p",
                                builder.sequence(
                                    builder.if_only(
                                        builder.equal(_head(builder, builder.use("p")), builder.string("param")),
                                        host_call_record(
                                            builder,
                                            "host_parameter",
                                            entry("types", argument(builder, "types")),
                                            entry("node", builder.use("p")),
                                            entry("out", builder.use("parameters")),
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.equal(_head(builder, builder.use("p")), builder.string("result")),
                                        builder.module_builder.set(
                                            builder.field(builder.use("result"), "value"),
                                            builder.option_type_lowered_some(
                                                host_call_record(
                                                    builder,
                                                    "host_result",
                                                    entry("types", argument(builder, "types")),
                                                    entry("node", builder.use("p")),
                                                    entry("out", builder.use("parameters")),
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                argument(builder, "functions"),
                                "put",
                                builder.tuple(
                                    builder.use("name"),
                                    builder.call(
                                        _target_field(builder, "host_function"),
                                        builder.record(
                                            entry("parameters", builder.use("parameters")),
                                            entry(
                                                "return_type",
                                                builder.if_else(
                                                    builder.field(builder.use("result"), "value", "is_some"),
                                                    builder.field(builder.use("result"), "value", "value"),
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
    _exports_const_function(builder, inner_statements)
    inner_statements.append(builder.finish(builder.use("definer")))
    inner_statements.append(
        builder.return_(
            builder.record(
                entry("parse", builder.use("host_parse")),
                entry("types", builder.use("host_types")),
                entry("function_types", builder.use("host_function_types")),
                entry("exports", builder.field(builder.use("exports_definition"), "func")),
                entry("witx_type", object_type(builder, "witx_type")),
            )
        )
    )

    # The witx parser runs at the stage above: `exports` is a const function and takes the parsed function types as
    # constants, so the parse (the next level) and the parsed types (this one) are constants to it.
    middle_statements = []
    middle_statements.append(builder.let("stage", builder.lower(builder.module_builder.sequence(inner_statements))))
    middle_statements.append(
        builder.let(
            "typenames",
            builder.call(builder.field(builder.use("stage"), "parse"), _spec_text(builder, "typenames.witx")),
        )
    )
    middle_statements.append(
        builder.let(
            "preview1",
            builder.call(
                builder.field(builder.use("stage"), "parse"), _spec_text(builder, "wasi_snapshot_preview1.witx")
            ),
        )
    )
    middle_statements.append(
        builder.let("types", builder.map_new(string_type(builder), builder.field(builder.use("stage"), "witx_type")))
    )
    middle_statements.append(
        builder.call(
            builder.field(builder.use("stage"), "types"),
            builder.record(entry("root", builder.use("typenames")), entry("types", builder.use("types"))),
        )
    )
    middle_statements.append(builder.let("functions", builder.map_new(string_type(builder), eval_type(builder))))
    middle_statements.append(
        builder.call(
            builder.field(builder.use("stage"), "function_types"),
            builder.record(
                entry("root", builder.use("preview1")),
                entry("types", builder.use("types")),
                entry("functions", builder.use("functions")),
            ),
        )
    )
    middle_statements.append(
        builder.return_(
            builder.record(
                entry("functions", builder.use("functions")),
                entry("exports", builder.field(builder.use("stage"), "exports")),
            )
        )
    )

    top_statements = []
    top_statements.append(builder.let("stage", builder.lower(builder.module_builder.sequence(middle_statements))))
    top_statements.append(
        builder.return_(
            builder.call(
                builder.field(builder.use("stage"), "exports"), builder.field(builder.use("stage"), "functions")
            )
        )
    )
    return top_statements
