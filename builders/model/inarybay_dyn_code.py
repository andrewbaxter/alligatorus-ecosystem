"""inarybay-dynamic.atz, part three: the code of scopes and nodes (the crate's generate_scope and each node's
generate_read / generate_write / generate_write_stream). See inarybay_dynamic.py for the module's description.

Writing runs in two phases, as in the crate: every node's value code in dependency order (a fixed range's bytes are
filled in place; a dynamic segment, a nested scope's output, is built in memory), then the serial nodes' segments
are streamed in order. The crate streams some nesting nodes straight into the output and patches sized lengths
after; those are its optimizations, and give the same bytes as the buffered form made here."""

from ..eco_mb import entry
from ..target_mb import body, cast_value, code_type, graft, loc, record_target, unwrap_code_value_method, xx
from .inarybay_dyn_gen import dynamic_call, cell_get, cell_set, codec_spec, throw
from .gen import cf_impl
from .iby_snip import (
    constant_call,
    snippet,
    arguments,
    inarybay_call,
    key,
    lower_use,
    lower_key,
    push_code,
    return_code,
    sequence_codes,
    up,
)


def _long(builder, number):
    return builder.module_builder.as_(builder.number(number), builder.module_builder.types_long())


def _wrap_long(builder, value):
    return builder.call_method(value, "wrap", builder.module_builder.types_long())


def _wrap_int(builder, value):
    return builder.call_method(value, "wrap", builder.module_builder.types_int())


def _offset(builder, state):
    return builder.module_builder.field(state, builder.string("offset"))


def _bump(builder, state, amount):
    return builder.module_builder.set(
        _offset(builder, state), builder.module_builder.operator_add(_offset(builder, state), amount)
    )


def _segment_set(builder, library, state, value):
    """In a snippet: the node's segment slot (`segk` bound) set to `value`."""
    return cell_set(builder, state, lower_use(builder, "segk"), value)


def _segment_get(builder, library, state):
    return cell_get(builder, state, lower_use(builder, "segk"))


def _new_writer(builder, library):
    return builder.call(
        up(builder, builder.field(builder.use("writer"), "new")),
        builder.record(entry("out", library.new_list(library.ubyte_type()))),
    )


def _new_reader(builder, bytes_):
    return builder.call(
        up(builder, builder.field(builder.use("reader"), "new")),
        builder.record(entry("bytes", bytes_), entry("pos", builder.int_of(0)), entry("end_tail", builder.int_of(0))),
    )


def _read_bytes(builder, library, io, count, state):
    return builder.match_of(
        builder.call_method(io, "read", count),
        "__rb",
        None,
        entry("some", builder.use("__rb")),
        entry(
            "none",
            throw(builder, library, "eof", [("needed", count)], _offset(builder, state)),
        ),
    )


def _host_port(builder, variable, name):
    """Host let: the node's port `name` as `var`."""
    return builder.let(variable, inarybay_call(builder, "port_named", builder.use("node"), builder.string(name)))


def scopes(builder, library, top):
    """`gen_init((codec, scope))`: a fresh state of the scope: every slot none, the offsets 0, the parent none, the
    fixups empty; `gen_scope((codec, scope, io, st, write))`: the scope's nodes' code in the pass's order (writing:
    the fixed ranges' buffers, the values, then the stream)."""
    constkey_type = builder.module_builder.types_constkey()

    def ok_result(code_value):
        return builder.eresult_ok(builder.module_builder.types_code_value(), code_value)

    def put(key_, code_value):
        return builder.call_method(builder.use("fields"), "put", builder.tuple(key_, ok_result(code_value)))

    cf_impl(
        builder,
        top,
        "gen_init",
        body(
            builder,
            *arguments(builder, "gen_init", [("codec", codec_spec(builder)), ("scope", "scope")]),
            builder.let(
                "fields",
                builder.map_new(
                    constkey_type,
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            put(key(builder, builder.string("offset")), snippet(builder, builder.int_of(0))),
            put(key(builder, builder.string("start")), snippet(builder, builder.int_of(0))),
            builder.foreach(
                builder.field(builder.use("scope"), "parent"),
                "__p",
                builder.sequence(
                    builder.let(
                        "pst",
                        builder.call_method(builder.use("codec"), "state", builder.field(builder.use("__p"), "scope")),
                    ),
                    put(
                        key(builder, builder.string("parent")),
                        snippet(
                            builder,
                            builder.call_method(builder.list_type(lower_use(builder, "pst")), "new", builder.tuple()),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                library.and_(
                    inarybay_call(builder, "is_stream_root", builder.use("scope")),
                    inarybay_call(builder, "needs_seek", builder.use("scope")),
                ),
                put(
                    key(builder, builder.string("fixups")),
                    snippet(builder, library.new_list(up(builder, builder.field(builder.use("fixup_r"), "type")))),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("codec"), "slots_list", builder.use("scope")),
                "__sl",
                builder.sequence(
                    builder.let("__t", builder.field(builder.use("__sl"), "type")),
                    put(
                        builder.field(builder.use("__sl"), "key"),
                        snippet(
                            builder,
                            builder.call_method(builder.list_type(lower_use(builder, "__t")), "new", builder.tuple()),
                        ),
                    ),
                ),
            ),
            # a fixed range's buffer exists from the state's start: when writing, a node of a nested scope (or the
            # nested scope's root, assigned before its nodes run) may write into it before the range's own turn
            builder.foreach(
                builder.field(builder.use("scope"), "nodes"),
                "__n",
                builder.match_of(
                    builder.field(builder.use("__n"), "kind"),
                    "__k",
                    builder.sequence(),
                    entry(
                        "fixed_range",
                        builder.sequence(
                            builder.let("__len", builder.field(builder.use("__k"), "len")),
                            put(
                                library.call("slot_key", builder.string("s"), builder.field(builder.use("__n"), "uid")),
                                snippet(
                                    builder,
                                    library.new_list(
                                        library.ubytes_type(),
                                        dynamic_call(builder, "zeros", lower_use(builder, "__len")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            return_code(
                builder,
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.call_method(builder.use("codec"), "state", builder.use("scope")),
                        record_target(builder, builder.use("fields")),
                    ),
                ),
            ),
        ),
    )
    io = graft(builder, builder.use("io"))
    state = graft(builder, builder.use("st"))

    def node_code(function_name):
        return snippet(
            builder,
            constant_call(
                builder,
                function_name,
                lower_use(builder, "codec"),
                lower_key(builder, "scope"),
                lower_key(builder, "n"),
                io,
                state,
            ),
        )

    cf_impl(
        builder,
        top,
        "gen_scope",
        body(
            builder,
            *arguments(
                builder,
                "gen_scope",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("io", None), ("st", None), ("write", "bool")],
            ),
            builder.let("codes", library.new_list(code_type(builder))),
            builder.if_else(
                builder.use("write"),
                builder.sequence(
                    builder.foreach(
                        inarybay_call(builder, "order", builder.use("scope"), library.true()),
                        "n",
                        push_code(builder, "codes", node_code("gen_write_node")),
                    ),
                    builder.foreach(
                        builder.field(builder.use("scope"), "serial_nodes"),
                        "n",
                        push_code(builder, "codes", node_code("gen_stream_node")),
                    ),
                    builder.if_only(
                        library.and_(
                            inarybay_call(builder, "is_stream_root", builder.use("scope")),
                            inarybay_call(builder, "needs_seek", builder.use("scope")),
                        ),
                        push_code(
                            builder,
                            "codes",
                            snippet(
                                builder,
                                dynamic_call(
                                    builder,
                                    "apply_fixups",
                                    io,
                                    builder.module_builder.field(state, builder.string("fixups")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.foreach(
                    inarybay_call(builder, "order", builder.use("scope"), library.false()),
                    "n",
                    push_code(builder, "codes", node_code("gen_read_node")),
                ),
            ),
            return_code(builder, sequence_codes(builder, builder.use("codes"))),
        ),
    )


# --- shared pieces of the node generators (host side, in a constant function body with `codec`, `scope`, `node`,
# `io`, `st` bound) ---


class NodeGenerator:
    """The node generator's shorthands: `value(port_variable)` and `assign(port_variable, value, write)` are snippet
    calls of gen_val / gen_assign for a host-bound port; `nest_*` compose a nested scope run."""

    def __init__(self, builder, library):
        self.builder = builder
        self.library = library
        self.io = graft(builder, builder.use("io"))
        self.state = graft(builder, builder.use("st"))

    def value(self, port_variable, state=None, scope_variable="scope"):
        builder = self.builder
        return constant_call(
            builder,
            "gen_val",
            lower_use(builder, "codec"),
            lower_key(builder, scope_variable),
            lower_key(builder, port_variable),
            self.state if state is None else state,
        )

    def assign(self, port_variable, value, write, state=None, scope_variable="scope"):
        builder = self.builder
        return constant_call(
            builder,
            "gen_assign",
            lower_use(builder, "codec"),
            lower_key(builder, scope_variable),
            lower_key(builder, port_variable),
            self.state if state is None else state,
            value,
            builder.boolean(bool(write)),
        )

    def nest_state(self, element_variable, init_code_variable, offset=None):
        """Snippet statements binding `__st2`: a fresh state of the element scope, its parent this scope's state,
        its offsets this scope's offset (or `offset`)."""
        builder = self.builder
        start_offset = _offset(builder, self.state) if offset is None else offset
        return [
            builder.let("__st2", graft(builder, builder.use(init_code_variable))),
            builder.push(builder.module_builder.field(builder.use("__st2"), builder.string("parent")), self.state),
            builder.module_builder.set(_offset(builder, builder.use("__st2")), start_offset),
            builder.module_builder.set(
                builder.module_builder.field(builder.use("__st2"), builder.string("start")), start_offset
            ),
        ]

    def nest_write_state(self, init_code_variable):
        """Writing: a fresh state of the element scope with this scope's as its parent (offsets 0: the element
        writes into its own buffer)."""
        builder = self.builder
        return [
            builder.let("__st2", graft(builder, builder.use(init_code_variable))),
            builder.push(builder.module_builder.field(builder.use("__st2"), builder.string("parent")), self.state),
        ]

    def run(self, element_variable, io, write):
        builder = self.builder
        return constant_call(
            builder,
            "gen_scope",
            lower_use(builder, "codec"),
            lower_key(builder, element_variable),
            io,
            builder.use("__st2"),
            builder.boolean(bool(write)),
        )

    def element_value(self, element_variable, port_variable):
        return self.value(port_variable, state=self.builder.use("__st2"), scope_variable=element_variable)


def element_lets(builder, library, element_expression):
    """Host lets for a nested scope: `elem`, its `init` code, its root port `rp`, `pst` (this scope's state type)."""
    return [
        builder.let("elem", element_expression),
        builder.let(
            "init",
            snippet(
                builder, constant_call(builder, "gen_init", lower_use(builder, "codec"), lower_key(builder, "elem"))
            ),
        ),
        builder.let("rp", inarybay_call(builder, "root_port", builder.use("elem"))),
        builder.let("pst", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
    ]


def first_element(builder):
    return builder.call_method(builder.field(builder.use("node"), "element"), "get", builder.int_of(0))


def node_prelude(builder, library, label):
    return [
        *arguments(
            builder,
            label,
            [("codec", codec_spec(builder)), ("scope", "scope"), ("node", "node"), ("io", None), ("st", None)],
        ),
        builder.let("nid", builder.field(builder.use("node"), "id")),
        builder.let("pname", builder.field(builder.use("node"), "id")),
        builder.let("g", builder.call_method_no_argument(builder.use("codec"), "graph")),
        builder.let("segk", library.call("slot_key", builder.string("s"), builder.field(builder.use("node"), "uid"))),
    ]


def context_value(builder, library, state, writing):
    return builder.module_builder.as_(
        builder.record(
            entry("node", lower_use(builder, "nid")),
            entry("offset", _offset(builder, state)),
            entry("writing", library.true() if writing else library.false()),
        ),
        up(builder, builder.field(builder.use("ctx_r"), "type")),
    )


def tuple_code_value(builder, library, ports_expression, state_code_value):
    """Host: the code value of the ports' values: the value itself for one port, a tuple for several, `()` for none."""
    constkey_type = builder.module_builder.types_constkey()
    return builder.module_builder.labeled(
        "__tv",
        builder.sequence(
            builder.let("__ps", ports_expression),
            builder.if_only(
                builder.equal(library.length(builder.use("__ps")), builder.int_of(0)),
                builder.module_builder.return_to("__tv", snippet(builder, builder.tuple())),
            ),
            builder.if_only(
                builder.equal(library.length(builder.use("__ps")), builder.int_of(1)),
                builder.sequence(
                    builder.let("__p0", library.first(builder.use("__ps"))),
                    builder.module_builder.return_to(
                        "__tv",
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "gen_val",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "__p0"),
                                graft(builder, state_code_value),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__parts",
                builder.map_new(
                    constkey_type,
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            builder.let("__i", builder.int_of(0)),
            builder.foreach(
                builder.use("__ps"),
                "__pi",
                builder.sequence(
                    builder.let(
                        "__cv",
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "gen_val",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "__pi"),
                                graft(builder, state_code_value),
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("__parts"),
                        "put",
                        builder.tuple(
                            builder.call(
                                builder.eval_builtin("constkey_int"),
                                builder.call_method(builder.use("__i"), "wrap", builder.module_builder.types_long()),
                            ),
                            builder.eresult_ok(builder.module_builder.types_code_value(), builder.use("__cv")),
                        ),
                    ),
                    builder.increment(builder.use("__i")),
                ),
            ),
            builder.module_builder.return_to("__tv", record_target(builder, builder.use("__parts"))),
        ),
    )


def record_code_value(builder, library, pairs):
    """Host: the code value of a record over named code values (`pairs`: (name, host code value expression))."""
    constkey_type = builder.module_builder.types_constkey()
    statements = [
        builder.let(
            "__rf",
            builder.map_new(
                constkey_type,
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
            ),
        )
    ]
    for name, code_value in pairs:
        statements.append(
            builder.call_method(
                builder.use("__rf"),
                "put",
                builder.tuple(
                    key(builder, builder.string(name)),
                    builder.eresult_ok(builder.module_builder.types_code_value(), code_value),
                ),
            )
        )
    return builder.module_builder.labeled(
        "__rc",
        builder.sequence(
            *statements,
            builder.module_builder.return_to("__rc", record_target(builder, builder.use("__rf"))),
        ),
    )
