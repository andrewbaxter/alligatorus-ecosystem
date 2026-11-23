"""inarybay-dynamic.atz, part three: the code of scopes and nodes (the crate's generate_scope and each node's
generate_read / generate_write / generate_write_stream). See inarybay_dynamic.py for the module's description.

Writing runs in two phases, as in the crate: every node's value code in dependency order (a fixed range's bytes are
filled in place; a dynamic segment, a nested scope's output, is built in memory), then the serial nodes' segments
are streamed in order. The crate streams some nesting nodes straight into the output and patches sized lengths
after; those are its optimizations, and give the same bytes as the buffered form made here."""

from ..eco_mb import entry
from ..target_mb import body, cast_value, code_type, graft, loc, record_target, unwrap_code_value_method, xx
from .inarybay_dyn_gen import RT, cell_get, cell_set, codec_spec, throw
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


def _l(builder, n):
    return builder.module_builder.as_(builder.number(n), builder.module_builder.types_long())


def _wl(builder, x):
    return builder.call_method(x, "wrap", builder.module_builder.types_long())


def _wi(builder, x):
    return builder.call_method(x, "wrap", builder.module_builder.types_int())


def _offset(builder, st):
    return builder.module_builder.field(st, builder.string("offset"))


def _bump(builder, st, n):
    return builder.module_builder.set(
        _offset(builder, st), builder.module_builder.operator_add(_offset(builder, st), n)
    )


def _seg_slot(builder, library, st, value):
    """In a snippet: the node's segment slot (`segk` bound) set to `value`."""
    return cell_set(builder, st, lower_use(builder, "segk"), value)


def _seg_get(builder, library, st):
    return cell_get(builder, st, lower_use(builder, "segk"))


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


def _read_n(builder, library, io, n, st):
    return builder.match_of(
        builder.call_method(io, "read", n),
        "__rb",
        None,
        entry("some", builder.use("__rb")),
        entry(
            "none",
            throw(builder, library, "eof", [("needed", n)], _offset(builder, st)),
        ),
    )


def _host_port(builder, var, name):
    """Host let: the node's port `name` as `var`."""
    return builder.let(var, inarybay_call(builder, "port_named", builder.use("node"), builder.string(name)))


def scopes(builder, library, top):
    """`gen_init((codec, scope))`: a fresh state of the scope: every slot none, the offsets 0, the parent none, the
    fixups empty; `gen_scope((codec, scope, io, st, write))`: the scope's nodes' code in the pass's order (writing:
    the fixed ranges' buffers, the values, then the stream)."""
    ck = builder.module_builder.types_constkey()
    er = lambda cv: builder.eresult_ok(builder.module_builder.types_code_value(), cv)  # noqa: E731
    put = lambda k, cv: builder.call_method(builder.use("fields"), "put", builder.tuple(k, er(cv)))  # noqa: E731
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
                    ck, builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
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
                                        library.ubytes_type(), RT(builder, "zeros", lower_use(builder, "__len"))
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
    st = graft(builder, builder.use("st"))
    node_code = lambda fn: snippet(
        builder,
        constant_call(
            builder, fn, lower_use(builder, "codec"), lower_key(builder, "scope"), lower_key(builder, "n"), io, st
        ),
    )  # noqa: E731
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
                                RT(
                                    builder,
                                    "apply_fixups",
                                    io,
                                    builder.module_builder.field(st, builder.string("fixups")),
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


class N:
    """The node generator's shorthands: `val(port_var)` and `assign(port_var, value, write)` are snippet calls of
    gen_val / gen_assign for a host-bound port; `nest_*` compose a nested scope run."""

    def __init__(self, builder, library):
        self.builder = builder
        self.library = library
        self.io = graft(builder, builder.use("io"))
        self.st = graft(builder, builder.use("st"))

    def val(self, port_var, st=None, scope_var="scope"):
        builder = self.builder
        return constant_call(
            builder,
            "gen_val",
            lower_use(builder, "codec"),
            lower_key(builder, scope_var),
            lower_key(builder, port_var),
            self.st if st is None else st,
        )

    def assign(self, port_var, value, write, st=None, scope_var="scope"):
        builder = self.builder
        return constant_call(
            builder,
            "gen_assign",
            lower_use(builder, "codec"),
            lower_key(builder, scope_var),
            lower_key(builder, port_var),
            self.st if st is None else st,
            value,
            builder.boolean(bool(write)),
        )

    def nest_state(self, elem_var, init_var, offset=None):
        """Snippet statements binding `__st2`: a fresh state of the element scope, its parent this scope's state,
        its offsets this scope's offset (or `offset`)."""
        builder = self.builder
        off = _offset(builder, self.st) if offset is None else offset
        return [
            builder.let("__st2", graft(builder, builder.use(init_var))),
            builder.push(builder.module_builder.field(builder.use("__st2"), builder.string("parent")), self.st),
            builder.module_builder.set(_offset(builder, builder.use("__st2")), off),
            builder.module_builder.set(
                builder.module_builder.field(builder.use("__st2"), builder.string("start")), off
            ),
        ]

    def nest_write_state(self, init_var):
        """Writing: a fresh state of the element scope with this scope's as its parent (offsets 0: the element
        writes into its own buffer)."""
        builder = self.builder
        return [
            builder.let("__st2", graft(builder, builder.use(init_var))),
            builder.push(builder.module_builder.field(builder.use("__st2"), builder.string("parent")), self.st),
        ]

    def run(self, elem_var, io, write):
        builder = self.builder
        return constant_call(
            builder,
            "gen_scope",
            lower_use(builder, "codec"),
            lower_key(builder, elem_var),
            io,
            builder.use("__st2"),
            builder.boolean(bool(write)),
        )

    def elem_val(self, elem_var, port_var):
        return self.val(port_var, st=self.builder.use("__st2"), scope_var=elem_var)


def elem_lets(builder, library, elem_expr):
    """Host lets for a nested scope: `elem`, its `init` code, its root port `rp`, `pst` (this scope's state type)."""
    return [
        builder.let("elem", elem_expr),
        builder.let(
            "init",
            snippet(
                builder, constant_call(builder, "gen_init", lower_use(builder, "codec"), lower_key(builder, "elem"))
            ),
        ),
        builder.let("rp", inarybay_call(builder, "root_port", builder.use("elem"))),
        builder.let("pst", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
    ]


def first_elem(builder):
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


def ctx_value(builder, library, st, writing):
    return builder.module_builder.as_(
        builder.record(
            entry("node", lower_use(builder, "nid")),
            entry("offset", _offset(builder, st)),
            entry("writing", library.true() if writing else library.false()),
        ),
        up(builder, builder.field(builder.use("ctx_r"), "type")),
    )


def tuple_cv(builder, library, ports_expr, st_cv):
    """Host: the cve of the ports' values: the value itself for one port, a tuple for several, `()` for none."""
    ck = builder.module_builder.types_constkey()
    return builder.module_builder.labeled(
        "__tv",
        builder.sequence(
            builder.let("__ps", ports_expr),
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
                                graft(builder, st_cv),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__parts",
                builder.map_new(
                    ck, builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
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
                                graft(builder, st_cv),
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


def record_cv(builder, library, pairs):
    """Host: the cve of a record over named cves (`pairs`: (name, host cve expression))."""
    ck = builder.module_builder.types_constkey()
    stmts = [
        builder.let(
            "__rf",
            builder.map_new(
                ck, builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
            ),
        )
    ]
    for name, cv in pairs:
        stmts.append(
            builder.call_method(
                builder.use("__rf"),
                "put",
                builder.tuple(
                    key(builder, builder.string(name)),
                    builder.eresult_ok(builder.module_builder.types_code_value(), cv),
                ),
            )
        )
    return builder.module_builder.labeled(
        "__rc",
        builder.sequence(
            *stmts,
            builder.module_builder.return_to("__rc", record_target(builder, builder.use("__rf"))),
        ),
    )
