"""inarybay_dynamic.atz: readers and writers generated from an inarybay.atz schema for the dynamic target, over the
model's dynamic data structures (themodel_dynamic.atz).

`build({schema, graph})` (a host function; `graph` the dynamic graph of the model the schema's objects and enums
name) validates the schema and yields a codec: a definition set of generated functions, finished before `build`
returns. For every top-level scope with `read`, `read_<prefix>(reader)` reads the scope's root from a `reader`
(below) and yields its value; with `write`, `write_<prefix>((writer, value))` writes it; every procedure gets
`procedure_read_<id>({reader, offset, <parameters>})` -> {value, offset} and `procedure_write_<id>({writer, value,
<parameters>})`. They throw `error.type`: `{kind, node, offset}`, `node` the id of the failing node, `offset` the
byte offset where it started reading (none for a write error), `kind` a union (`error.kind_type`) of what failed,
each variant carrying what that failure knows (inarybay_dynamic_helpers.ERROR_KINDS): `eof {needed}`, `unterminated`,
`before_start {distance}`, `varint`, `magic`, `tag`, `utf8`, `mismatch`, `unconsumed {consumed, length}`,
`not_found` when reading; `range {value, bits}`, `length {length, expected}`, `count {length, expected}`,
`inconsistent`, `region {length, room}` when writing; `custom {detail}` a custom node's function's own failure
(`error.custom({node, offset, detail})` makes one). Errors hold no text: `error.text(err)` describes one,
`error.kind_name(kind)` names its kind.

`reader.new({bytes, position, end_tail})` reads a `list(ubyte)` from `position` (`end_tail` 0): `r.read(n)` ->
option of the bytes (none at the end, nothing consumed), `r.read_all(())`, `r.read_delimited(delim)` -> option,
`r.at_eof(())`, `r.position(())`, `r.seek(position)`, `r.length(())`, `r.data(())`; `writer.new({out})` collects one
(`w.write(bytes)`, `w.bytes(())`, `w.length(())`). The constant functions `read((codec, prefix, bytes))` -> value
and `write((codec, prefix, value))` -> bytes run the reader or writer of the top-level scope with the prefix
`prefix` over a byte list (`codec` a constant: lowered into the caller's code; the prefix a constant string); both
throw `error.type`.

Custom nodes' functions (target functions, called by the generated code) take one record; `node_context` is
`node_context.type` `{node, offset, writing}` (for errors), `inputs`/`context` the value of the node's single input
(context input), a tuple of them in creation order when there are several, `()` when there are none:
- `custom`: read `{node_context, inputs, context}` -> the value; write `{node_context, value, context}` -> the inputs
  (one value or a tuple; nothing without inputs);
- `serial_custom`: read `{node_context, reader, inputs, context}` -> the value (reading from the reader); write
  `{node_context, writer, value, context}` -> the inputs (writing the node's bytes to the writer);
- `derive`: `{node_context, context}` -> the value, in both passes; `check`: `{node_context, inputs}` (its context
  inputs) when reading; `computed`: check `{node_context, inputs, context}` when reading, compute `{node_context,
  context}` -> the inputs when writing.

Generation follows the crate (see inarybay_dynamic_code.py for the two write phases): each pass is a traversal of each
scope's nodes in `inarybay.order`, each node's code emitted once after its dependencies'. Values live in per-scope
states (inarybay_dynamic_codec.py); a fixed range's sub-ports read and write its buffer in place; ints are assembled
from their bytes by endianness and width (a bit field from its bits, either order) and sign-extended when signed; floats
are the IEEE 754 bits of their bytes; alignment pads to the next multiple from the scope's start; a value written to a
fixed byte range of another length is a range error (the crate's `[u8; N]` makes it impossible there). Equality
(`assert_eq`, derived values that must agree) compares ints, floats, bools, text and bytes; other values cannot be
compared, a schema error.
"""

from ..source_builder import entry
from ..target_builder import object_type
from . import (
    inarybay,
    inarybay_dynamic_code,
    inarybay_dynamic_codec,
    inarybay_dynamic_nodes,
    inarybay_dynamic_helpers,
    inarybay_dynamic_top,
)
from . import themodel, themodel_dynamic
from .inarybay_shorthands import Library

FILE = "inarybay_dynamic.atz"


def module(builder):
    library = Library(builder, "inarybay_dynamic", "inarybay_dynamic")
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)))
    top.append(builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    inarybay_dynamic_helpers.records(builder, library, top)
    library.record(top, "slot")
    library.implement(
        top,
        "slot",
        entry("key", builder.module_builder.types_constkey()),
        entry("type", builder.module_builder.eval_type()),
    )
    # every function is declared before any body (bodies capture the functions they lower when defined)
    names = inarybay_dynamic_helpers.FUNCTIONS + inarybay_dynamic_codec.HOST_FUNCTIONS
    assert len(names) == len(set(names))
    for name in names:
        library.declare(top, name)
    for name in inarybay_dynamic_codec.CONSTANT_FUNCTIONS:
        top.append(
            builder.let(
                name + "_definition",
                builder.call_method(builder.use("definer"), "const_func", builder.string("inarybay_dynamic." + name)),
            )
        )
        top.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))
    inarybay_dynamic_helpers.objects(builder, library, top)
    inarybay_dynamic_codec.codec_object(builder, library, top)
    inarybay_dynamic_helpers.functions(builder, library, top)
    inarybay_dynamic_codec.host(builder, library, top)
    inarybay_dynamic_codec.values(builder, library, top)
    inarybay_dynamic_code.scopes(builder, library, top)
    inarybay_dynamic_nodes.read_node(builder, library, top)
    inarybay_dynamic_nodes.scan_loop_function(builder, library, top)
    inarybay_dynamic_nodes.write_node(builder, library, top)
    inarybay_dynamic_nodes.stream_node(builder, library, top)
    inarybay_dynamic_nodes.function_arguments(builder, library, top)
    inarybay_dynamic_top.tops(builder, library, top)
    inarybay_dynamic_top.build(builder, library, top)
    inarybay_dynamic_top.read_write(builder, library, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("codec", builder.record(entry("type", object_type(builder, "codec")))),
                entry(
                    "error",
                    builder.record(
                        entry("type", library.record_type("error")),
                        entry("kind_type", library.union_type("error_kind")),
                        entry("kind_name", builder.use("kind_name")),
                        entry("text", builder.use("error_text")),
                        entry("custom", builder.use("custom_error")),
                    ),
                ),
                entry("node_context", builder.record(entry("type", library.record_type("context")))),
                entry(
                    "reader",
                    builder.record(
                        entry("type", object_type(builder, "reader")),
                        entry("new", builder.field(builder.use("reader"), "new")),
                    ),
                ),
                entry(
                    "writer",
                    builder.record(
                        entry("type", object_type(builder, "writer")),
                        entry("new", builder.field(builder.use("writer"), "new")),
                    ),
                ),
                entry("build", builder.use("build")),
                entry("read", builder.field(builder.use("read_definition"), "func")),
                entry("write", builder.field(builder.use("write_definition"), "func")),
            )
        )
    )
    return top
