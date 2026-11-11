"""inarybay-dynamic.atz: readers and writers generated from an inarybay.atz schema for the dynamic target, over the
model's dynamic data structures (themodel-dynamic.atz).

`build({schema, graph})` (a host function; `graph` the dynamic graph of the model the schema's objects and enums
name) validates the schema and yields a codec: a definition set of generated functions, finished before `build`
returns. For every top-level scope with `read`, `read_<prefix>(reader)` reads the scope's root from a `reader`
(below) and yields its value; with `write`, `write_<prefix>((writer, value))` writes it; every procedure gets
`proc_read_<id>({reader, offset, <params>})` -> {value, offset} and `proc_write_<id>({writer, value, <params>})`.
They throw `error.type`: `{kind, node, offset}`, `node` the id of the failing node, `offset` the byte offset
where it started reading (none for a write error), `kind` a union (`error.kind_type`) of what failed, each variant
carrying what that failure knows (inarybay_dyn_rt.ERROR_KINDS): `eof {needed}`, `unterminated`, `before_start
{distance}`, `varint`, `magic`, `tag`, `utf8`, `mismatch`, `unconsumed {consumed, len}`, `not_found` when reading;
`range {value, bits}`, `length {len, expected}`, `count {len, expected}`, `inconsistent`, `region {len, room}` when
writing; `custom {detail}` a custom node's function's own failure (`error.custom({node, offset, detail})` makes
one). Errors hold no text: `error.text(err)` describes one, `error.kind_name(kind)` names its kind.

`reader.new({bytes, pos, end_tail})` reads a `list(ubyte)` from `pos` (`end_tail` 0): `r.read(n)` -> option of the
bytes (none at the end, nothing consumed), `r.read_all(())`, `r.read_delimited(delim)` -> option, `r.at_eof(())`,
`r.pos(())`, `r.seek(pos)`, `r.len(())`, `r.data(())`; `writer.new({out})` collects one (`w.write(bytes)`,
`w.bytes(())`, `w.len(())`). The constant functions `read((codec, prefix, bytes))` -> value and `write((codec,
prefix, value))` -> bytes run the reader or writer of the top-level scope with the prefix `prefix` over a byte list
(`codec` a constant: lowered into the caller's code; the prefix a constant string); both throw `error.type`.

Custom nodes' functions (target functions, called by the generated code) take one record; `ctx` is `ctx.type`
`{node, offset, writing}` (for errors), `inputs`/`context` the value of the node's single input (context input),
a tuple of them in creation order when there are several, `()` when there are none:
- `custom`: read `{ctx, inputs, context}` -> the value; write `{ctx, value, context}` -> the inputs (one value or a
  tuple; nothing without inputs);
- `serial_custom`: read `{ctx, reader, inputs, context}` -> the value (reading from the reader); write `{ctx,
  writer, value, context}` -> the inputs (writing the node's bytes to the writer);
- `derive`: `{ctx, context}` -> the value, in both passes; `check`: `{ctx, inputs}` (its context inputs) when
  reading; `computed`: check `{ctx, inputs, context}` when reading, compute `{ctx, context}` -> the inputs when
  writing.

Generation follows the crate (see inarybay_dyn_code.py for the two write phases): each pass is a traversal of each
scope's nodes in `inarybay.order`, each node's code emitted once after its dependencies'. Values live in per-scope
states (inarybay_dyn_gen.py); a fixed range's sub-ports read and write its buffer in place; ints are assembled from
their bytes by endianness and width (a bit field from its bits, either order) and sign-extended when signed; floats
are the IEEE 754 bits of their bytes; alignment pads to the next multiple from the scope's start; a value written
to a fixed byte range of another length is a range error (the crate's `[u8; N]` makes it impossible there).
Equality (`assert_eq`, derived values that must agree) compares ints, floats, bools, text and bytes; other values
cannot be compared, a schema error.
"""

from ..eco_mb import p
from ..target_mb import t
from . import inarybay, inarybay_dyn_code, inarybay_dyn_gen, inarybay_dyn_nodes, inarybay_dyn_rt, inarybay_dyn_top
from . import themodel, themodel_dynamic
from .iby import Lib

FILE = "inarybay-dynamic.atz"


def module(e):
    L = Lib(e, "inarybay_dynamic", "inarybay-dynamic")
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)))
    top.append(e.let("ib", e.import_local("ib", inarybay.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    inarybay_dyn_rt.records(e, L, top)
    L.record(top, "slot")
    L.impl(top, "slot", p("key", e.mb.types_constkey()), p("type", e.mb.eval_type()))
    # every function is declared before any body (bodies capture the functions they lower when defined)
    names = inarybay_dyn_rt.FUNCTIONS + inarybay_dyn_gen.HOST_FUNCTIONS
    assert len(names) == len(set(names))
    for name in names:
        L.declare(top, name)
    for name in inarybay_dyn_gen.CONST_FNS:
        top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s("inarybay_dynamic." + name))))
    inarybay_dyn_rt.objects(e, L, top)
    inarybay_dyn_gen.codec_object(e, L, top)
    inarybay_dyn_rt.functions(e, L, top)
    inarybay_dyn_gen.host(e, L, top)
    inarybay_dyn_gen.values(e, L, top)
    inarybay_dyn_code.scopes(e, L, top)
    inarybay_dyn_nodes.read_node(e, L, top)
    inarybay_dyn_nodes.write_node(e, L, top)
    inarybay_dyn_nodes.stream_node(e, L, top)
    inarybay_dyn_nodes.fn_args(e, L, top)
    inarybay_dyn_top.tops(e, L, top)
    inarybay_dyn_top.build(e, L, top)
    inarybay_dyn_top.read_write(e, L, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("codec", e.rec(p("type", t(e, "codec")))),
                p(
                    "error",
                    e.rec(
                        p("type", L.T("err")),
                        p("kind_type", L.UT("ekind")),
                        p("kind_name", e.v("kind_name")),
                        p("text", e.v("error_text")),
                        p("custom", e.v("custom_error")),
                    ),
                ),
                p("ctx", e.rec(p("type", L.T("ctx")))),
                p("reader", e.rec(p("type", t(e, "reader")), p("new", e.fld(e.v("reader"), "new")))),
                p("writer", e.rec(p("type", t(e, "writer")), p("new", e.fld(e.v("writer"), "new")))),
                p("build", e.v("build")),
                p("read", e.fld(e.v("read_b"), "func")),
                p("write", e.fld(e.v("write_b"), "func")),
            )
        )
    )
    return top
