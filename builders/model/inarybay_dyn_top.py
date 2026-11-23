"""inarybay-dynamic.atz, part five: the generated functions (top level scopes' readers and writers, procedures'),
`build` and the `read`/`write` constant functions. See inarybay_dynamic.py."""

from ..eco_mb import entry
from ..target_mb import body, code_none, code_type, code_value_of, errors_type, graft, loc, object_type
from .inarybay_dyn_code import _new_writer, _offset
from .inarybay_dyn_gen import cell_set, codec_spec
from .gen import cf_impl
from .iby_snip import (
    constant_call,
    snippet,
    arguments,
    inarybay_field,
    inarybay_call,
    key,
    lower_use,
    lower_key,
    push_code,
    return_code,
    sequence_codes,
    up,
)


def _root_lets(builder, library):
    """Host lets: the scope's root port `rp`, its slot key `rk` and value type `rt` (a root held in a serial range
    has no variable: a schema error, as in the crate)."""
    return [
        builder.let("rp", inarybay_call(builder, "root_port", builder.use("scope"))),
        builder.let("rnet", inarybay_call(builder, "net_of", builder.use("rp"))),
        builder.match_of(
            builder.field(builder.use("rnet"), "store"),
            "__rs",
            library.panic(
                builder.string("the root of "),
                builder.field(builder.use("scope"), "id"),
                builder.string(" is connected to a serial range directly and has no variable"),
            ),
            entry("var", builder.sequence()),
        ),
        builder.let("rk", library.call("slot_key", builder.string("n"), builder.field(builder.use("rnet"), "uid"))),
        builder.let("rt", library.call("net_type", builder.use("codec"), builder.use("rnet"))),
        builder.let(
            "init",
            snippet(
                builder, constant_call(builder, "gen_init", lower_use(builder, "codec"), lower_key(builder, "scope"))
            ),
        ),
    ]


def tops(builder, library, top):
    def set_root(state, value):
        return cell_set(builder, state, lower_use(builder, "rk"), value)

    state = builder.use("__st")
    cf_impl(
        builder,
        top,
        "gen_read_top",
        body(
            builder,
            *arguments(builder, "gen_read_top", [("codec", codec_spec(builder)), ("scope", "scope"), ("r", None)]),
            *_root_lets(builder, library),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top",
                        builder.sequence(
                            builder.let("__st", graft(builder, builder.use("init"))),
                            constant_call(
                                builder,
                                "gen_scope",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                graft(builder, builder.use("r")),
                                state,
                                builder.boolean(False),
                            ),
                            builder.module_builder.return_to(
                                "__top",
                                constant_call(
                                    builder,
                                    "gen_val",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "rp"),
                                    state,
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    # the message is written into a buffer of its own (regions positioned in it are placed after the rest), then
    # to the writer
    cf_impl(
        builder,
        top,
        "gen_write_top",
        body(
            builder,
            *arguments(
                builder, "gen_write_top", [("codec", codec_spec(builder)), ("scope", "scope"), ("w", None), ("v", None)]
            ),
            *_root_lets(builder, library),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.sequence(
                        builder.let("__st", graft(builder, builder.use("init"))),
                        set_root(state, graft(builder, builder.use("v"))),
                        builder.let("__w2", _new_writer(builder, library)),
                        constant_call(
                            builder,
                            "gen_scope",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.use("__w2"),
                            state,
                            builder.boolean(True),
                        ),
                        builder.call_method(
                            graft(builder, builder.use("w")),
                            "write",
                            builder.call_method_no_argument(builder.use("__w2"), "bytes"),
                        ),
                    ),
                ),
            ),
        ),
    )
    # gen_params((codec, scope, st, a)): the procedure's parameters taken from its argument record
    argument_record = graft(builder, builder.use("a"))
    cf_impl(
        builder,
        top,
        "gen_params",
        body(
            builder,
            *arguments(
                builder, "gen_params", [("codec", codec_spec(builder)), ("scope", "scope"), ("st", None), ("a", None)]
            ),
            builder.let("codes", library.new_list(code_type(builder))),
            builder.foreach(
                builder.field(builder.use("scope"), "params"),
                "pp",
                builder.sequence(
                    builder.let("pnet", inarybay_call(builder, "net_of", builder.field(builder.use("pp"), "port"))),
                    builder.let(
                        "pk", library.call("slot_key", builder.string("n"), builder.field(builder.use("pnet"), "uid"))
                    ),
                    builder.let("pt", library.call("net_type", builder.use("codec"), builder.use("pnet"))),
                    builder.let("pn", key(builder, builder.field(builder.use("pp"), "name"))),
                    push_code(
                        builder,
                        "codes",
                        snippet(
                            builder,
                            cell_set(
                                builder,
                                graft(builder, builder.use("st")),
                                lower_use(builder, "pk"),
                                builder.module_builder.field(argument_record, lower_use(builder, "pn")),
                            ),
                        ),
                    ),
                ),
            ),
            return_code(builder, sequence_codes(builder, builder.use("codes"))),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_proc_read",
        body(
            builder,
            *arguments(builder, "gen_proc_read", [("codec", codec_spec(builder)), ("scope", "scope"), ("a", None)]),
            *_root_lets(builder, library),
            builder.let("ret_t", library.call("proc_ret_type", builder.use("codec"), builder.use("scope"))),
            # the argument record is cast to its type to be bound (an argument record is not a value)
            builder.let(
                "pat", library.call("proc_args_type", builder.use("codec"), builder.use("scope"), library.true())
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top",
                        builder.sequence(
                            builder.let("__a", builder.module_builder.as_(argument_record, lower_use(builder, "pat"))),
                            builder.let("__st", graft(builder, builder.use("init"))),
                            builder.module_builder.set(
                                _offset(builder, state),
                                builder.module_builder.field(builder.use("__a"), builder.string("offset")),
                            ),
                            builder.module_builder.set(
                                builder.module_builder.field(state, builder.string("start")),
                                builder.module_builder.field(builder.use("__a"), builder.string("offset")),
                            ),
                            constant_call(
                                builder,
                                "gen_params",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                state,
                                builder.use("__a"),
                            ),
                            constant_call(
                                builder,
                                "gen_scope",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                builder.module_builder.field(builder.use("__a"), builder.string("reader")),
                                state,
                                builder.boolean(False),
                            ),
                            builder.module_builder.return_to(
                                "__top",
                                builder.module_builder.as_(
                                    builder.record(
                                        entry(
                                            "value",
                                            constant_call(
                                                builder,
                                                "gen_val",
                                                lower_use(builder, "codec"),
                                                lower_key(builder, "scope"),
                                                lower_key(builder, "rp"),
                                                state,
                                            ),
                                        ),
                                        entry("offset", _offset(builder, state)),
                                    ),
                                    lower_use(builder, "ret_t"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_proc_write",
        body(
            builder,
            *arguments(builder, "gen_proc_write", [("codec", codec_spec(builder)), ("scope", "scope"), ("a", None)]),
            *_root_lets(builder, library),
            builder.let(
                "pat", library.call("proc_args_type", builder.use("codec"), builder.use("scope"), library.false())
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.sequence(
                        builder.let("__a", builder.module_builder.as_(argument_record, lower_use(builder, "pat"))),
                        builder.let("__st", graft(builder, builder.use("init"))),
                        constant_call(
                            builder,
                            "gen_params",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            state,
                            builder.use("__a"),
                        ),
                        set_root(state, builder.module_builder.field(builder.use("__a"), builder.string("value"))),
                        constant_call(
                            builder,
                            "gen_scope",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.module_builder.field(builder.use("__a"), builder.string("writer")),
                            state,
                            builder.boolean(True),
                        ),
                    ),
                ),
            ),
        ),
    )


def build(builder, library, top):
    """`collect((codec, scope, order))`: the scope and those nested in it registered (scopes, nodes, ports, nets) in
    `order`, parents first; `proc_ret_type((codec, procedure))` a procedure reader's result type {value, offset};
    `build({schema, graph})` the codec."""

    def inarybay_type(type_name):
        return inarybay_field(builder, "types", type_name)

    constkey_type = builder.module_builder.types_constkey()

    def put(map_, key_, value):
        return builder.call_method(map_, "put", builder.tuple(key(builder, key_), value))

    codec = library.argument_element(0)
    library.define_function(
        top,
        "collect",
        builder.tuple(object_type(builder, "codec"), inarybay_type("scope"), builder.list_type(inarybay_type("scope"))),
        None,
        builder.sequence(
            put(
                builder.call_method_no_argument(codec, "scopes"),
                builder.field(library.argument_element(1), "uid"),
                library.argument_element(1),
            ),
            builder.push(library.argument_element(2), library.argument_element(1)),
            builder.foreach(
                builder.field(library.argument_element(1), "nodes"),
                "__n",
                builder.sequence(
                    put(
                        builder.call_method_no_argument(codec, "nodes"),
                        builder.field(builder.use("__n"), "uid"),
                        builder.use("__n"),
                    ),
                    builder.foreach(
                        builder.field(builder.use("__n"), "ports"),
                        "__p",
                        builder.sequence(
                            put(
                                builder.call_method_no_argument(codec, "ports"),
                                builder.field(builder.use("__p"), "uid"),
                                builder.use("__p"),
                            ),
                            builder.let("__net", inarybay_call(builder, "net_of", builder.use("__p"))),
                            put(
                                builder.call_method_no_argument(codec, "nets"),
                                builder.field(builder.use("__net"), "uid"),
                                builder.use("__net"),
                            ),
                        ),
                    ),
                    builder.foreach(
                        inarybay_call(builder, "nested", builder.use("__n")),
                        "__s",
                        library.call("collect", codec, builder.use("__s"), library.argument_element(2)),
                    ),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "proc_ret_type",
        builder.tuple(object_type(builder, "codec"), inarybay_type("scope")),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.let("__m", builder.map_new(constkey_type, builder.module_builder.eval_type())),
            builder.call_method(
                builder.use("__m"),
                "put",
                builder.tuple(
                    key(builder, builder.string("value")),
                    library.call(
                        "net_type",
                        codec,
                        inarybay_call(
                            builder, "net_of", inarybay_call(builder, "root_port", library.argument_element(1))
                        ),
                    ),
                ),
            ),
            builder.call_method(
                builder.use("__m"),
                "put",
                builder.tuple(
                    key(builder, builder.string("offset")),
                    builder.module_builder.as_(library.int_type(), builder.module_builder.eval_type()),
                ),
            ),
            builder.return_(builder.call(builder.module_builder.builtin("types", "record"), builder.use("__m"))),
        ),
    )
    typeof = builder.lower(builder.field(builder.use("tmd"), "typeof"))
    value_map = builder.call_method(
        builder.map_type(constkey_type, builder.module_builder.eval_value()), "new", builder.record()
    )
    slot_type = builder.lower(builder.field(builder.use("slot_r"), "type"))
    error_type = builder.lower(builder.field(builder.use("err_r"), "type"))

    def generated_body(name, *extra):
        return builder.stage(
            builder.call(
                builder.lower(builder.lower(builder.field(builder.use(name + "_b"), "func"))),
                builder.tuple(builder.lower(builder.use("c")), lower_key(builder, "s"), *extra),
            )
        )

    def slot(key_, type_):
        return builder.module_builder.as_(builder.record(entry("key", key_), entry("type", type_)), slot_type)

    def slots_of(scope):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("c"), "slots"), "get", key(builder, builder.field(scope, "uid"))
        )

    def all_tops(body_):
        return builder.sequence(
            builder.foreach(builder.field(library.argument("schema"), "tops"), "s", body_),
            builder.foreach(builder.field(library.argument("schema"), "procs"), "s", body_),
        )

    def is_custom(node):
        return builder.match_of(
            builder.field(node, "kind"),
            "__ck",
            library.false(),
            entry("custom", library.true()),
            entry("serial_custom", library.true()),
            entry("computed", library.true()),
        )

    def implementation(argument_type, return_type, body_):
        return builder.record(
            entry("arg", argument_type),
            entry("ret", return_type),
            entry("impl_body", body_),
            entry("exception_type", builder.module_builder.option_some_type(error_type)),
            entry("description", builder.option_none(library.string_type())),
        )

    library.define_function(
        top,
        "build",
        builder.record(
            entry("schema", inarybay_type("schema")), entry("graph", builder.field(builder.use("tmd"), "graph", "type"))
        ),
        object_type(builder, "codec"),
        builder.sequence(
            inarybay_call(builder, "validate_schema", library.argument("schema")),
            builder.let("d0", builder.define()),
            builder.let(
                "fb_t",
                builder.call(typeof, builder.call_method(builder.use("d0"), "func", builder.string("inarybay probe"))),
            ),
            builder.let("dc", builder.define()),
            builder.let(
                "c",
                builder.call(
                    builder.lower(builder.field(builder.use("codec"), "new")),
                    builder.record(
                        entry("schema", library.argument("schema")),
                        entry("graph", library.argument("graph")),
                        entry(
                            "states",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.module_builder.eval_type()),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "slots",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.list_type(slot_type)), "new", builder.record()
                            ),
                        ),
                        entry(
                            "nets",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("net"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "scopes",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("scope"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "nodes",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("node"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "ports",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("port"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry("readers", value_map),
                        entry("writers", value_map),
                        entry("preads", value_map),
                        entry("pwrites", value_map),
                    ),
                ),
            ),
            builder.let("order", builder.list_new(builder.lower(inarybay_type("scope")))),
            all_tops(library.call("collect", builder.use("c"), builder.use("s"), builder.use("order"))),
            # the slots: each net held in a variable by the scope owning it, each serial node's segment, each
            # custom-like node's write result when it has several inputs
            builder.foreach(
                builder.use("order"),
                "s",
                put(
                    builder.call_method_no_argument(builder.use("c"), "slots"),
                    builder.field(builder.use("s"), "uid"),
                    builder.list_new(slot_type),
                ),
            ),
            all_tops(
                builder.foreach(
                    inarybay_call(builder, "all_nets", builder.use("s")),
                    "net",
                    builder.match_of(
                        builder.field(builder.use("net"), "store"),
                        "__st",
                        builder.sequence(),
                        entry(
                            "var",
                            builder.if_only(
                                library.nonempty(builder.field(builder.use("net"), "type")),
                                builder.push(
                                    slots_of(inarybay_call(builder, "owner", builder.use("net"))),
                                    slot(
                                        library.call(
                                            "slot_key", builder.string("n"), builder.field(builder.use("net"), "uid")
                                        ),
                                        library.call("net_type", builder.use("c"), builder.use("net")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("order"),
                "s",
                builder.sequence(
                    builder.foreach(
                        builder.field(builder.use("s"), "serial_nodes"),
                        "n",
                        builder.push(
                            slots_of(builder.use("s")),
                            slot(
                                library.call("slot_key", builder.string("s"), builder.field(builder.use("n"), "uid")),
                                builder.module_builder.as_(library.ubytes_type(), builder.module_builder.eval_type()),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("s"), "nodes"),
                        "n",
                        builder.if_only(
                            library.and_(
                                is_custom(builder.use("n")),
                                builder.module_builder.operator_gt(
                                    library.length(inarybay_call(builder, "inputs_of", builder.use("n"))),
                                    builder.int_of(1),
                                ),
                            ),
                            builder.sequence(
                                builder.let("pm", builder.map_new(constkey_type, builder.module_builder.eval_type())),
                                builder.let("pi", builder.record(entry("v", builder.int_of(0)))),
                                builder.foreach(
                                    inarybay_call(builder, "inputs_of", builder.use("n")),
                                    "ip",
                                    builder.sequence(
                                        builder.call_method(
                                            builder.use("pm"),
                                            "put",
                                            builder.tuple(
                                                builder.call(
                                                    builder.eval_builtin("constkey_int"),
                                                    builder.call_method(
                                                        builder.field(builder.use("pi"), "v"),
                                                        "wrap",
                                                        library.long_type(),
                                                    ),
                                                ),
                                                library.call(
                                                    "net_type",
                                                    builder.use("c"),
                                                    inarybay_call(builder, "net_of", builder.use("ip")),
                                                ),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("pi"), "v")),
                                    ),
                                ),
                                builder.push(
                                    slots_of(builder.use("s")),
                                    slot(
                                        library.call(
                                            "slot_key", builder.string("r"), builder.field(builder.use("n"), "uid")
                                        ),
                                        builder.call(
                                            builder.module_builder.builtin("types", "record"), builder.use("pm")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # the state records, parents first
            builder.foreach(
                builder.use("order"),
                "s",
                builder.sequence(
                    builder.let("fm", builder.map_new(constkey_type, builder.module_builder.eval_type())),
                    builder.call_method(
                        builder.use("fm"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("offset")),
                            builder.module_builder.as_(library.int_type(), builder.module_builder.eval_type()),
                        ),
                    ),
                    builder.call_method(
                        builder.use("fm"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("start")),
                            builder.module_builder.as_(library.int_type(), builder.module_builder.eval_type()),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("s"), "parent"),
                        "__pp",
                        builder.call_method(
                            builder.use("fm"),
                            "put",
                            builder.tuple(
                                key(builder, builder.string("parent")),
                                builder.module_builder.as_(
                                    builder.list_type(
                                        builder.call_method(
                                            builder.use("c"), "state", builder.field(builder.use("__pp"), "scope")
                                        )
                                    ),
                                    builder.module_builder.eval_type(),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        library.and_(
                            inarybay_call(builder, "is_stream_root", builder.use("s")),
                            inarybay_call(builder, "needs_seek", builder.use("s")),
                        ),
                        builder.call_method(
                            builder.use("fm"),
                            "put",
                            builder.tuple(
                                key(builder, builder.string("fixups")),
                                builder.module_builder.as_(
                                    builder.list_type(builder.lower(builder.field(builder.use("fixup_r"), "type"))),
                                    builder.module_builder.eval_type(),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        slots_of(builder.use("s")),
                        "sl",
                        builder.call_method(
                            builder.use("fm"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("sl"), "key"),
                                builder.module_builder.as_(
                                    builder.list_type(builder.field(builder.use("sl"), "type")),
                                    builder.module_builder.eval_type(),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "rb",
                        builder.call_method(
                            builder.use("dc"),
                            "record",
                            builder.concatenate(builder.field(builder.use("s"), "id"), builder.string(" state")),
                        ),
                    ),
                    builder.call_method(
                        builder.use("rb"),
                        "impl",
                        builder.call(builder.module_builder.builtin("types", "record"), builder.use("fm")),
                    ),
                    put(
                        builder.call_method_no_argument(builder.use("c"), "states"),
                        builder.field(builder.use("s"), "uid"),
                        builder.field(builder.use("rb"), "type"),
                    ),
                ),
            ),
            # the functions, every one declared before any body (procedures call each other and themselves)
            builder.let("fbs", builder.list_new(builder.use("fb_t"))),
            builder.let("fss", builder.list_new(builder.lower(inarybay_type("scope")))),
            builder.let("fks", builder.list_new(library.int_type())),
            builder.foreach(
                builder.field(library.argument("schema"), "tops"),
                "s",
                builder.sequence(
                    builder.let(
                        "cfg",
                        library.unwrap(
                            builder.field(builder.use("s"), "config"),
                            builder.string("a top level scope without a config"),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("cfg"), "read"),
                        builder.sequence(
                            builder.let(
                                "fb",
                                builder.call_method(
                                    builder.use("dc"),
                                    "func",
                                    builder.concatenate(
                                        builder.string("read_"), builder.field(builder.use("cfg"), "prefix")
                                    ),
                                ),
                            ),
                            put(
                                builder.call_method_no_argument(builder.use("c"), "readers"),
                                builder.field(builder.use("cfg"), "prefix"),
                                builder.field(builder.use("fb"), "func"),
                            ),
                            builder.push(builder.use("fbs"), builder.use("fb")),
                            builder.push(builder.use("fss"), builder.use("s")),
                            builder.push(builder.use("fks"), builder.int_of(0)),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("cfg"), "write"),
                        builder.sequence(
                            builder.let(
                                "fb",
                                builder.call_method(
                                    builder.use("dc"),
                                    "func",
                                    builder.concatenate(
                                        builder.string("write_"), builder.field(builder.use("cfg"), "prefix")
                                    ),
                                ),
                            ),
                            put(
                                builder.call_method_no_argument(builder.use("c"), "writers"),
                                builder.field(builder.use("cfg"), "prefix"),
                                builder.field(builder.use("fb"), "func"),
                            ),
                            builder.push(builder.use("fbs"), builder.use("fb")),
                            builder.push(builder.use("fss"), builder.use("s")),
                            builder.push(builder.use("fks"), builder.int_of(1)),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(library.argument("schema"), "procs"),
                "s",
                builder.sequence(
                    builder.let(
                        "fb",
                        builder.call_method(
                            builder.use("dc"),
                            "func",
                            builder.concatenate(builder.string("proc_read_"), builder.field(builder.use("s"), "id")),
                        ),
                    ),
                    put(
                        builder.call_method_no_argument(builder.use("c"), "preads"),
                        builder.field(builder.use("s"), "uid"),
                        builder.field(builder.use("fb"), "func"),
                    ),
                    builder.push(builder.use("fbs"), builder.use("fb")),
                    builder.push(builder.use("fss"), builder.use("s")),
                    builder.push(builder.use("fks"), builder.int_of(2)),
                    builder.let(
                        "fb2",
                        builder.call_method(
                            builder.use("dc"),
                            "func",
                            builder.concatenate(builder.string("proc_write_"), builder.field(builder.use("s"), "id")),
                        ),
                    ),
                    put(
                        builder.call_method_no_argument(builder.use("c"), "pwrites"),
                        builder.field(builder.use("s"), "uid"),
                        builder.field(builder.use("fb2"), "func"),
                    ),
                    builder.push(builder.use("fbs"), builder.use("fb2")),
                    builder.push(builder.use("fss"), builder.use("s")),
                    builder.push(builder.use("fks"), builder.int_of(3)),
                ),
            ),
            library.for_range(
                "__fl",
                "i",
                library.length(builder.use("fbs")),
                builder.let("fb", library.get(builder.use("fbs"), builder.use("i"))),
                builder.let("s", library.get(builder.use("fss"), builder.use("i"))),
                builder.let("fk", library.get(builder.use("fks"), builder.use("i"))),
                builder.let(
                    "rt",
                    library.call(
                        "net_type",
                        builder.use("c"),
                        inarybay_call(builder, "net_of", inarybay_call(builder, "root_port", builder.use("s"))),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("fk"), builder.int_of(0)),
                    builder.call_method(
                        builder.use("fb"),
                        "impl",
                        implementation(
                            builder.lower(object_type(builder, "reader")),
                            builder.option_type_lowered_some(builder.use("rt")),
                            generated_body("gen_read_top", builder.use("arg")),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("fk"), builder.int_of(1)),
                    builder.call_method(
                        builder.use("fb"),
                        "impl",
                        implementation(
                            builder.tuple(builder.lower(object_type(builder, "writer")), builder.use("rt")),
                            builder.option_type_lowered_none(),
                            generated_body(
                                "gen_write_top",
                                builder.module_builder.field(builder.use("arg"), builder.number(0)),
                                builder.module_builder.field(builder.use("arg"), builder.number(1)),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("fk"), builder.int_of(2)),
                    builder.call_method(
                        builder.use("fb"),
                        "impl",
                        implementation(
                            library.call("proc_args_type", builder.use("c"), builder.use("s"), library.true()),
                            builder.option_type_lowered_some(
                                library.call("proc_ret_type", builder.use("c"), builder.use("s"))
                            ),
                            generated_body("gen_proc_read", builder.use("arg")),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("fk"), builder.int_of(3)),
                    builder.call_method(
                        builder.use("fb"),
                        "impl",
                        implementation(
                            library.call("proc_args_type", builder.use("c"), builder.use("s"), library.false()),
                            builder.option_type_lowered_none(),
                            generated_body("gen_proc_write", builder.use("arg")),
                        ),
                    ),
                ),
            ),
            builder.finish(builder.use("dc")),
            builder.return_(builder.use("c")),
        ),
        # a definition function: module code calls it, and its set's errors are thrown there
        exception=errors_type(builder),
    )


def read_write(builder, library, top):
    """`read((codec, prefix, bytes))` -> the value and `write((codec, prefix, value))` -> the bytes."""
    cf_impl(
        builder,
        top,
        "read",
        body(
            builder,
            *arguments(
                builder, "inarybay_dynamic.read", [("codec", codec_spec(builder)), ("prefix", "str"), ("bytes", None)]
            ),
            builder.let(
                "fn",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    builder.call_method(builder.use("codec"), "reader", builder.use("prefix")),
                ),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.call(
                        graft(builder, builder.use("fn")),
                        builder.call(
                            up(builder, builder.field(builder.use("reader"), "new")),
                            builder.record(
                                entry("bytes", graft(builder, builder.use("bytes"))),
                                entry("pos", builder.int_of(0)),
                                entry("end_tail", builder.int_of(0)),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "write",
        body(
            builder,
            *arguments(
                builder, "inarybay_dynamic.write", [("codec", codec_spec(builder)), ("prefix", "str"), ("v", None)]
            ),
            builder.let(
                "fn",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    builder.call_method(builder.use("codec"), "writer", builder.use("prefix")),
                ),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__w",
                        builder.sequence(
                            builder.let("__wr", _new_writer(builder, library)),
                            builder.call(
                                graft(builder, builder.use("fn")),
                                builder.tuple(builder.use("__wr"), graft(builder, builder.use("v"))),
                            ),
                            builder.module_builder.return_to(
                                "__w", builder.call_method_no_argument(builder.use("__wr"), "bytes")
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
