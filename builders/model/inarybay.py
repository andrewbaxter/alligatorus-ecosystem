"""inarybay.atz: binary format schemas, a port of the Rust crate inarybay (andrewbaxter/inarybay, the ports rewrite:
924c57b plus its working tree of 2026-11-10): a schema is a graph of reversible processing nodes between the serial
side (bytes read or written in order) and the data side (values of a themodel.atz model); a target generator
(inarybay-<target>.atz) makes the reader and the writer of each top-level scope and procedure from it. This module
is the schema and the analysis every generator shares: pure metadata on the dynamic target.

Every node has ports. An output port is where the node produces its data-side value when reading (and consumes it
when writing); an input port is where it consumes a value when reading (and produces it when writing).
`connect((a, b))` joins an output and an input port; all ports connected together form a net, one value. The
net's type is fixed by the first connection and later ones must agree (a serial range's fixed bytes meet a
`bytes` value, a bit field the unsigned int carrying it); a port of a polymorphic node (custom inputs, lengths,
the root) takes the type of what it is connected to, and a node whose output type follows from an input (`int`,
arrays, options, nested regions, calls) must have that input connected first. Producers: when several ports
produce one net's value in a pass, derived ones win (lengths of dynamic bytes, arrays and sized regions, enum tags,
option presence, procedure parameters, derive outputs, captured bytes, computed inputs), then those of outer scopes
(which always run), then the first created; a losing derived producer checks its value against the winner's when
writing. Values cross enum variant, option, sized, captured and positioned (`at`) boundaries freely; an array
element's scope only reads outer values, through context ports (`context`, `call_param`).

`schema(())` makes a schema. `scope({schema, id, prefix, read, write})` a top-level scope (a reader and/or a writer
is generated for it, named by `prefix`, unique); `procedure({schema, id})` a procedure: a scope generated as its own
reader and writer, invoked from any scope (itself too: recursion) by `call`; values enter it only through
parameters, `param({scope, name, type})` -> port (a themodel ref; it produces the value inside the procedure).

Serial nodes, created in stream order (`scope` a scope; ids are unique in a scope and the scopes sharing values with
it, and hold no double underscore):
- `fixed_range({scope, id, bytes})` -> range: the next `bytes` bytes. `range_port(range)` -> a port over all of it,
  `range_sub({range, bytes, bits})` -> a port over the next `bytes` bytes and `bits` bits of the range (whole
  aligned bytes are a fixed byte array, anything else a bit field of up to 64 bits), `range_sub_at({range,
  start_bytes, start_bits, bytes, bits})` one at an explicit position, `range_msb_first(range)` -> a range numbering
  bits from the most significant bit of each byte (network order), at the same cursor;
- `align({scope, id, shift, alignment})`: padding so the next read or write is at a multiple of `alignment` from
  the scope's start, `shift` added to the offset first;
- `dynamic_bytes({scope, id})` -> {len, output}: bytes counted by the int connected to `len` (derived from the bytes
  when writing); `delimited_bytes({scope, id, delimiter})` -> {output}: bytes up to the delimiter (consumed; the end
  of input before it is an error); `remaining_bytes({scope, id})` -> {output}: everything to the end;
- `varint({scope, id, zigzag})` -> {output}: an LEB128 integer, a u64 (an i64 zigzag-encoded);
- `dynamic_array({scope, id})` -> {node, len, output, element}, `fixed_array({scope, id, count})`,
  `remaining_array({scope, id})` (to the end), `array_until({scope, id})` (until the bool connected to `stop`, in
  the element scope, is true; that element included) -> {node, output, element[, stop]}: lists of the element
  scope's root;
- `enum_({scope, id, type})` -> {node, tag, output}: a union of the model (`type` its handle) chosen by the value
  connected to `tag` (an int, a bool, text or bytes); `variant({enum_, id, variant, tag})` -> scope (the variant's
  payload is the scope's root), `variant_unit({enum_, variant, tag})` (a variant carrying nothing),
  `default({enum_, id, variant})` -> {scope, tag}: the variant for any other tag, `tag` a port of the tag's value
  inside it (connect it so the tag is written back); tags are `tag_int(long)`, `tag_bool(bool)`, `tag_string(text)`,
  `tag_bytes(bytes)`; every variant of the union must be covered;
- `option({scope, id})` -> {present, output, element}: the element read when the bool on `present` is true,
  yielding an option (present derived from the value when writing);
- `sized({scope, id})` -> {len, output, element}: the element read from exactly `len` bytes in isolation (remaining
  bytes and delimiters inside stop at the region's end; reading fails unless the element consumes all of it);
- `captured({scope, id})` -> {bytes, output, element}: the element, its raw bytes also on `bytes` in both passes;
- `at({scope, id})` / `at_end({scope, id})` -> {pos, output, element}: the element at the absolute position (or the
  distance from the end of the stream or enclosing sized region back to its start) connected to `pos`, which is
  only read; the stream position is restored afterwards and the region takes no space at the current position;
  when writing, regions are placed after everything else (end regions after the stream is extended by the largest
  distance); not in procedures;
- `scan_back({scope, id, signature, max_distance})` -> {output, element}: the element after the last occurrence of
  `signature` within `max_distance` bytes of the end that parses (in isolation, up to the end); when writing, the
  signature and region come last; not in procedures;
- `call({scope, id, procedure})` -> {node, output}: the procedure's root; `call_param({call, name})` -> port: the
  value for its parameter (only read, so it may come from outside an enclosing array element);
- `serial_custom({scope, id, type, read, write})` -> {node, output}: a node reading and writing the stream with
  target functions (see the generators).

Transformation nodes:
- `int({scope, id, big, signed})` -> {input, output}: fixed bytes (up to 8) or a bit field to an integer of the
  narrowest of 8, 16, 32 and 64 bits holding it;
- `bool({scope, id, serial})`, `float({scope, id, serial, big})` (4 or 8 bytes, IEEE 754), `string_utf8({scope, id,
  serial})` -> {output}, connected to `serial`;
- `const_({scope, id, serial, value})`: the serial value must be `value` (a tag value) when reading, is `value` when
  writing, and is not part of the data;
- `object({scope, id, type})` -> {node, output}: a struct of the model; `field({obj, field})` -> port: a field
  (a themodel field handle; every field must be connected);
- `custom({scope, id, type, read, write})` -> {node, output}: conversion by target functions to a value of the ref
  `type`; `derive({scope, id, type, code})` -> {node, output}: a value computed from context inputs the same way in
  both passes (a derived producer); `check({scope, id, code})` -> {node}: a read-time check over its inputs;
  `computed({scope, id, check, compute})` -> {node}: values checked when reading, produced when writing (taking
  priority); `assert_eq({scope, id, a, b})` -> {node}: when reading the two values must be equal. Their inputs:
  `input({node, name})` -> port (any type), `input_typed({node, name, type})` (a ref), `context({node, name})`
  (only read, in both passes); a derive's and a check's inputs are context inputs;
- `root({scope, port})`: the scope's data-side root: what its reader yields and its writer takes.

Misuse (a used id, a type mismatch, a scope without a root, a value read where nothing produces it on every
path, a dependency cycle) is a programming error of the schema's author and panics, as the crate's build script
does. The crate's Rust-code options (async methods, simple errors, unbuffered writes, type attributes, imports and
modules, boxing) have no counterpart: types are the model's and every generator states its own I/O.

For generators: `validate_schema(schema)` checks a whole schema; `order((scope, write))` is a scope's nodes in the
order their code runs in a pass (each after its dependencies, serial nodes in stream order, everything as early as
possible); `assign_mode((port, write))` what a producing port does (1 stores, 0 nothing: a higher priority producer
wins, 2 checks against the stored value); `owner(net)` the scope holding a net's value; `nested(node)` a node's
nested scopes; `is_stream_root(scope)`, `stream_root(scope)`, `needs_seek(scope)`, `seeks_from_end(scope)` the
streams; `inputs_of(node)`/`contexts_of(node)` a custom node's inputs; `resolved_type(port)`,
`port_type_ref(port_type)`, `net_type_ref(net)`, `port_type_text(port_type)` types; `schema_text(schema)` a
description, one line per scope and an indented one per node.
"""

from ..source_builder import entry
from . import inarybay_graph, inarybay_nodes, inarybay_plan, themodel
from .inarybay_shorthands import Library

FILE = "inarybay.atz"

ANALYSIS = [
    "validate_schema",
    "validate",
    "order",
    "assign_mode",
    "owner",
    "nested",
    "is_stream_root",
    "stream_root",
    "is_isolated",
    "needs_seek",
    "seeks_from_end",
    "inputs_of",
    "contexts_of",
    "resolved_type",
    "port_type",
    "root_port",
    "port_type_ref",
    "net_type_ref",
    "port_type_text",
    "net_of",
    "port_named",
    "port_full_name",
    "writers",
    "readers",
    "overriding",
    "ancestry",
    "all_nodes",
    "all_nets",
    "net_describe",
    "schema_text",
]

TYPES = [
    "schema",
    "scope",
    "node",
    "port",
    "net",
    "range",
    "variant",
    "default",
    "sub_range",
    "object_field",
    "param",
    "parent",
]


def module(builder):
    library = Library(builder, "inarybay", "inarybay")
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    inarybay_graph.records(builder, library, top)
    inarybay_plan.plan_record(builder, library, top)
    # every function is declared before any body (bodies capture the functions they lower when defined)
    names = inarybay_graph.FUNCTIONS + inarybay_nodes.FUNCTIONS + inarybay_plan.FUNCTIONS
    assert len(names) == len(set(names)), [duplicate for duplicate in names if names.count(duplicate) > 1]
    for name in names:
        library.declare(top, name)
    inarybay_graph.functions(builder, library, top)
    inarybay_nodes.functions(builder, library, top)
    inarybay_plan.functions(builder, library, top)
    top.append(builder.finish(builder.use("definer")))
    exports = [entry(name, builder.use(name)) for name in inarybay_nodes.EXPORTED + ANALYSIS]
    exports.append(entry("types", builder.record(*[entry(name, library.record_type(name)) for name in TYPES])))
    top.append(builder.return_(builder.record(*exports)))
    return top
