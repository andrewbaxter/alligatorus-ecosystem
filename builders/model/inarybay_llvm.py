"""inarybay_llvm.atz: readers and writers generated from an inarybay.atz schema for the llvm target, over the
model's llvm data structures (themodel_llvm.atz).

`build_host({xx, loc, schema, graph})` (a failing host function; `graph` the themodel_llvm graph of the model the
schema's objects and enums name, `xx` the context the code is made in) validates the schema and yields a codec (a
host object: lowered into the code that uses it). A schema is records, never a constant: a module builds its schema
and calls `build_host` in a constant function's body (themodel_llvm's `build_host` makes the graph there too) and yields
the codec, lowered. Its
functions are dependencies, a module getting each when its code first uses it: for every top-level scope with
`read`, `inarybay_read_<prefix>(__inarybay_input)` reads the scope's root from the start of its input, a byte slice
(slice_llvm.atz's slice of u8: a view of bytes the caller holds, a byte vec's `slice()` or `(ptr, len) as of` over any
buffer, read in place and never copied) and yields `{value, position}` (the value and where it ended in the input, a
usize). The value owns everything it holds: themodel's bytes and strings are owned byte vecs, so a field read from the
input is a copy of its bytes, and the input is free to change or go once the reader returns (no view of it outlives the
call); with `write`, `inarybay_write_<prefix>(value)` writes `value` (lent: the caller's value is untouched) and yields
a new owned byte vec; every procedure gets `inarybay_procedure_read_<id>(data, end, position_start, <parameters>)`
(`end` and `position_start` usizes) -> `{value, position}` and `inarybay_procedure_write_<id>(value, <parameters>)` -> a
new owned byte vec, its value and parameters lent (`lend_of`: bytes, text, lists, options and maps as their borrow
types, a struct or union holding owned values as lifetimes.atz's shared borrow of it, plain values copied). The constant
functions `read((codec, prefix, input))` -> `{value, position}` (`input` a byte slice) and
`write((codec, prefix, written_value))` -> a new owned byte vec call them.

What the schema asks that the target can't serve is a compile error, never a panic: the constant functions composing
a function's body fail (the error of the code using the function) on a procedure's parameter taken into a
structure, on a comparison (`assert_eq`, a derived producer that lost) of values of a type without one, and on a net
read after a structure took its value.

They throw `error.type` (an llvm exception): `{kind, node, offset}`, `node` the id of the failing node (a C
string), `offset` an option_llvm.atz option of a usize: `some` of the byte offset in the input slice where the node
started reading, `none` for a write error (a writer has no input position), `kind` a union (`error.kind`)
of what failed, each variant carrying what that failure knows (inarybay_llvm_rt.ERROR_KINDS): `eof {needed}`,
`unterminated`, `before_start {distance}`, `varint`, `magic`, `tag`, `utf8`, `mismatch`, `unconsumed {consumed,
length}`, `not_found`, `range {value, bits}` (a length or position read that is negative or doesn't fit a usize,
`bits` usize's width) when reading; `range {value, bits}`, `length {length, expected}`, `count {length, expected}`,
`inconsistent`, `region {length, room}` when writing; `custom {detail}` a node function's own failure (`detail` a C
string). `error.make` holds each kind's constructor (`error.make.custom`, ...), `error.payloads` the payload record
types.

A node's function (a function value called by the generated code: an llvm function or a constant function) takes
one record; `node_context` is `node_context.type` `{node, offset}` (`offset` `some` input position reading, `none`
writing), `inputs`/`context` the value of the node's single input (context input), a tuple of them in creation order
when there are several, `()` when there are none (a written value is a borrow); every record also holds `new_bytes`, the
graph's byte vec constructor (`new_bytes(())` is a new owned byte vec: what a function making a string or bytes yields):
- `custom`: read `{node_context, inputs, context, types, ctors, lists}` -> the value, its inputs the function's own (a
  dropping input is moved out of its slot: the raw form the node presents, which nothing reads after it, so the
  function moves its parts into what it yields; a plain one is a copy); write `{node_context, value, context, types,
  ctors, lists}` -> the inputs (one value or a tuple; nothing without inputs); `types`, `constructors` and `lists` are
  records of the model's constructors lowered in, so a function making a value of the model reaches them: `types` the
  llvm type of each named type by name (`types.Header`: what a record literal casts to, what `values.zero` takes for an
  empty struct), `constructors` each union's variant constructors by union then variant name
  (`constructors.HeaderLine.Field(payload)`, `()` for a variant carrying nothing; the value is the union's), `lists` the
  vec constructor of each list-typed port of the node by port name (`lists.output(())` a new owned vec of the value's
  type, `lists.<input>(())` of an input's; a function making a list);
- `serial_custom`: read `{node_context, data, length, inputs, context}` (`data` the input at the node's position, a byte
  pointer, `length` the bytes left in the region, a usize) -> `{value, length}` (`length` the bytes it consumed,
  an integer checked to a usize: a `range` error when negative or past usize); write `{node_context, out,
  value, context}` (`out` the node's bytes, a mutably borrowed byte vec) -> the inputs;
- `derive`: `{node_context, context}` -> the value, in both passes; `check`: `{node_context, inputs}` (its context
  inputs) when reading; `computed`: check `{node_context, inputs, context}` when reading, compute `{node_context,
  context}` -> the inputs when writing. A function fails by throwing `error.type` (`custom` its own kind).

Generation follows the crate as inarybay_dynamic.atz does: each pass is a traversal of each scope's nodes in
`inarybay.order`, each node's code emitted once after its dependencies'. Each scope run keeps its state in a local
record (inarybay_llvm_codec.py); a nested scope's code is a block inside its parent's, reading the input in place
(an isolated region, a sized or scanned one, bounds the input and is a stream root of its own), writing into a
buffer of its own (its block's value), the regions placed at a position written last into the stream root's bytes.
Values read are owned by the structure they end in (bytes copied out of the input); values written are read in
place from the value given (a nested scope's root is its parent's value, a field, an element or a match's payload,
never moved out of it).
"""

from ..collections import vec
from ..core import values
from ..source_builder import entry
from ..target_builder import bind_value_aspects
from . import inarybay, inarybay_llvm_codec, inarybay_llvm_nodes, inarybay_llvm_helpers, themodel, themodel_llvm

FILE = "inarybay_llvm.atz"


def module(builder):
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)))
    top.append(builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)))
    top.append(builder.let("lib", builder.import_local("llvm", themodel_llvm.LLVM_FILE)))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("union", builder.import_local("union", "union_llvm.atz")))
    top.append(builder.let("slice", builder.import_local("slice", "slice_llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
    # the sys surface of vec: the codec writes wire bytes into byte vec storage through its runtime's C-contract
    # functions (`inarybay_copy`, the integer and varint puts, the UTF-8 check), reached by the `data_key` place
    top.append(builder.let("vec_system", builder.import_local("vec_system", vec.FILE_SYS)))
    top.append(builder.let("vec_data_key", builder.field(builder.use("vec_system"), "data_key")))
    top.append(builder.let("lifetimes_ref", builder.field(builder.use("lifetimes"), "ref")))
    bind_value_aspects(builder, top)
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    inarybay_llvm_helpers.types(builder, top)
    inarybay_llvm_helpers.errors(builder, top)
    inarybay_llvm_helpers.dynamic_functions(builder, top)
    for name in inarybay_llvm_codec.CONSTANT_FUNCTIONS:
        top.append(
            builder.let(
                name + "_definition",
                builder.call_method(builder.use("definer"), "const_func", builder.string("inarybay_llvm." + name)),
            )
        )
        top.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))
    # the host functions are declared before any body (bodies capture the functions they lower when defined)
    for name in ["collect", "slots_of", "build_host"]:
        top.append(
            builder.let(name + "_definition", builder.define_function(builder.use("definer"), "inarybay_llvm." + name))
        )
        top.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))
    inarybay_llvm_codec.codec_object(builder, top)
    inarybay_llvm_codec.slots_object(builder, top)
    inarybay_llvm_codec.collect(builder, top)
    inarybay_llvm_codec.build(builder, top)
    inarybay_llvm_codec.scopes(builder, top)
    inarybay_llvm_codec.values(builder, top)
    inarybay_llvm_nodes.node_function_eval(builder, top)
    inarybay_llvm_nodes.node(builder, top)
    inarybay_llvm_nodes.function_arguments(builder, top)
    inarybay_llvm_codec.tops(builder, top)
    inarybay_llvm_codec.sugar(builder, top)
    top.append(builder.finish(builder.use("definer")))
    kinds = inarybay_llvm_helpers.ERROR_KINDS
    top.append(
        builder.return_(
            builder.record(
                entry("codec", builder.record(entry("type", builder.field(builder.use("codec"), "type")))),
                entry(
                    "error",
                    builder.record(
                        entry("type", builder.use("type_error")),
                        entry("kind", builder.use("type_error_kind")),
                        entry(
                            "make", builder.record(*[entry(kind, builder.use("error_kind_" + kind)) for kind in kinds])
                        ),
                        entry(
                            "payloads",
                            builder.record(
                                *[
                                    entry(kind, builder.use("error_kind_payload_" + kind))
                                    for kind, payload_fields in kinds.items()
                                    if payload_fields
                                ]
                            ),
                        ),
                    ),
                ),
                entry("node_context", builder.record(entry("type", builder.use("type_context")))),
                entry("build_host", builder.use("build_host")),
                entry("read", builder.field(builder.use("read_definition"), "func")),
                entry("write", builder.field(builder.use("write_definition"), "func")),
            )
        )
    )
    return top
