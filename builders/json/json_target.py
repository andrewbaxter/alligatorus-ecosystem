"""json-wasm.atz / json-llvm.atz: json parsers and writers as ordinary target functions, one module per target from
this builder. The parsing and serializing logic comes from json.atz; this module gives it a representation.

Memory comes from wasm-alloc.atz (wasm) or libc (llvm); an allocation that fails traps.

`parser({name, read})` yields `{type, raw, new, event}` for a constant reader `read`, a target function
`(ptr(void)) -> i32` (a dependency made in a lowered setup block, a `func_fn` result or an import) returning the
next byte of input or a negative int at its end; the value passed to it is whatever the parser was made with;
`name` is a constant string naming the reader in the dependencies below:
- a parser is a pointer to a 64-byte header: the reader's argument, the byte vecs (vec.atz) of the current token
  and of the container stack, and the state machine's registers;
- `new(ctx)` yields a parser reading through `read(ctx)`; `new(ctx) as type` makes it an owned value
  (destructor.atz) whose drop frees the vecs and the header; `raw` is the unowned handle type;
- on a parser value, `next()` yields the next event: one value or structural token of the document, consumed
  through `read`, as a value of the event union `event.type`, read with `match`. The variants are `end` (the
  document is complete; every later call yields it too), `error` (an int code: 1 unexpected byte, 2 unexpected
  end of input, 4 data after the document, 5 bad escape; every later call yields it too), `null`, `bool` (the
  target's boolean, `i1`), `number`, `string` and `key` (a byte slice, slice.atz, of the token's content, valid until the next
  call or the parser's drop; keys arrive before their values, strings decoded), `object_begin`, `object_end`,
  `array_begin`, `array_end`. `event` also holds the constructors, one per variant, as function values. There is
  no depth limit.
The functions `json_parser_<name>_new`, `_free` and `_next` are dependencies (`func_dep`): a module gets them when
its code first uses them, once per reader however many parsers it makes. Memory comes from wasm-alloc.atz (wasm) or
libc (llvm).

`writer({name, write})` yields `{type, raw, new}` for a constant sink `write`, a target function
`(ptr(void), i32) -> void` taking a byte of output, and a constant string `name` naming it:
- a writer is a pointer to a 16-byte header: the sink's argument and the comma state;
- `new(ctx)` yields a writer writing through `write(ctx, b)`; `new(ctx) as type` makes it owned; `raw` is the
  unowned handle type;
- on a writer value: `null()`, `bool(v)`, `int(v)`, `number(s)` (the raw bytes of a number, a byte slice),
  `string(s)` and `key(s)` (utf-8 bytes, escaped as json needs; a key ends with its colon), `object_begin()`,
  `object_end()`, `array_begin()`, `array_end()` each write one piece of compact json, with the comma a value
  needs before it; `clear()` forgets the comma state so a new document may start.
The functions `json_writer_<name>_<piece>`, `_new` and `_free` are dependencies.

`read_t` and `write_t` are the reader's and the sink's function types, so an app defines them against the
library's contract.

`slice_reader` is a reader over bytes in memory: `{read, new, free}`, where `new((ptr, len))` yields the value
`read` takes (a block holding the pointer, the length and the position) and `free` releases it. `vec_writer` is a
sink appending to a byte vec: `{write}`, taking the vec's pointer. Both are dependencies (`json_slice_reader_*`,
`json_vec_writer_write`).
"""

from ..core import values
from ..eco_mb import p
from .. import target_mb as tm
from ..memory import destructor
from ..target_mb import (
    header_cell,
    lib_func_dep,
    TargetKind,
    func_dep,
    owned_result,
    const_arg,
    lower_wrap,
    fn_type_of,
    up,
    a,
    acc,
    and_b,
    asp_id,
    bind_empty,
    def_empty_binding,
    asp_iface,
    bim,
    body,
    no_cast_from,
    cast_from_panic,
    cast_to_panic,
    cast_value,
    code_none,
    codes,
    const_fn,
    conv,
    cv_of,
    cve_code,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_iface,
    def_obj,
    err_cve,
    graft,
    handle_methods,
    handle_type,
    has,
    has_b,
    ident_of,
    in_,
    is_const,
    is_equal,
    loc,
    lookup,
    lookup_v,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    or_b,
    outer,
    ret_m,
    retag_values,
    self_type,
    self_v,
    staged_in,
    str_,
    t,
    ty,
    type_aspect,
    unwrap_cve_m,
    xx,
)
from . import json

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "json-wasm.atz", LLVM: "json-llvm.atz"}

# The parser header: three pointer slots (the reader's argument, the data vec, the stack vec; 8 bytes each on
# llvm, 4 on wasm) from byte 0, then the registers as i32 cells from byte 24.
PTR_SLOT = {"ctx": 0, "data": 1, "stack": 2}
REGISTER_CELL = {name: 6 + i for i, name in enumerate(json.REGISTERS)}
HEADER = 64

# The writer header: the sink's argument, then the comma state.
PENDING_CELL = 2
WRITER_HEADER = 16

EVENTS = json.EVENTS
SLICE_EVENTS = ["number", "string", "key"]
INT_EVENTS = ["error", "bool"]
# What the event type carries: the target's i32, the byte pointer type, the target's unit (the payload type of the
# bare variants), the tuple type `(i32 tag, ptr(u8) data, i32 len, i32 value)` the event is a view of, and the
# byte slice constructor (the payload of number, string and key is a slice).
EVENT_BASE = ["i32", "bool", "pu8", "unit", "pt", "slice_t", "slice_of"]

WRITER_PIECES = {
    "null": [],
    "bool": ["v"],
    "int": ["v"],
    "number": ["ptr", "len"],
    "string": ["ptr", "len"],
    "key": ["ptr", "len"],
    "object_begin": [],
    "object_end": [],
    "array_begin": [],
    "array_end": [],
}
WRITER_METHODS = list(WRITER_PIECES) + ["clear"]
WRITER_FIELDS = ["pv", "pi32", "ppv"] + list(WRITER_PIECES)

# Stage depths, as in vec.py: the dependencies are made in the const function's host body and their bodies are
# staged there, so a body sees the host locals one lower up and module-level values two up; the setup staged in the
# caller's context also sits one below the host body.
BODY_MOD = 2
BODY_HOST = 1


class _Target(TargetKind):
    """json's module kinds: the sibling libraries, llvm's null byte pointer bound in host code."""

    def imports(self, e, out):
        super().imports(e, out, heap=True, libs=("slice", "vec"))

    def null_let(self, e, out, depth):
        """In host code `depth` below the module: llvm's null byte pointer (a reference whose type must be a
        constant there) and the pointer conversion that retags it."""
        if self.kind == LLVM:
            out.append(
                e.let(
                    "null_v",
                    e.call(
                        up(e, e.fld(e.v("lib"), "ref_fn"), depth),
                        e.rec(p("ref", e.s("null")), p("ty", up(e, e.v("pu8"), depth))),
                    ),
                )
            )
            out.append(e.let("null_cast", up(e, e.v("ptr_cast"), depth)))

    def null_ptr(self, e, pu8):
        """The null byte pointer in staged code one below host code that ran `null_let`; `pu8` is the lowered
        pointer type."""
        if self.kind == WASM:
            return e.mb.as_(e.n(0), pu8)
        return conv(
            e, up(e, e.v("null_cast"), BODY_HOST), up(e, e.v("null_v"), BODY_HOST), pu8
        )


def _variant(e, key, type_):
    return e.call(
        e.eval_builtin("aspect_union_variant"),
        e.rec(p("key", e.mb.as_(e.s(key), e.mb.types_constkey())), p("type", type_)),
    )


def _pcell(e, h, slot, depth):
    """Pointer slot `slot` of the header `h` (a ptr(void) place)."""
    return header_cell(e, h, slot, "ppv", depth)


def _cell(e, h, index, depth):
    """i32 cell `index` of the header `h`."""
    return header_cell(e, h, index, "pi32", depth)


def _event_objs(e, x, tg):
    """The event union type `evt` over the tuple `pt`, and its constructors `evc` (one callable per variant)."""
    base_fields = [p(f, ty(e)) for f in EVENT_BASE]
    evc_fields = [p("kind", str_(e))] + base_fields
    def_iface(e, x, "evc_m", *evc_fields)
    def_empty_binding(e, x, "jsonebinding", "json event constructor binding")
    def_obj(e, x, "evc", "json event constructor", e.rec(*evc_fields))
    def_iface(e, x, "evt_m", *base_fields)
    def_obj(e, x, "evt", "json event type", e.rec(*base_fields))
    no = no_cast_to(e)

    x.append(
        e.impl_interface(
            e.v("evc"), t(e, "evc_m"), *[p(f, in_(e, f)) for f, _ in evc_fields]
        )
    )
    self_type(
        e,
        x,
        "evc",
        e.cat(e.s("json.event."), in_(e, "kind")),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        no_cast_from(e),
        cast_from_panic(e),
        no,
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "evc_m"),
                    e.eq(in_(e, "kind"), acc(e, xx(e), a(e, "other"), "evc_m", "kind")),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("evc"),
            e.mb.eval_aspect_bind(),
            p("bind", bind_empty(e, "jsonebinding")),
        )
    )

    def result(tuple_cv):
        """Ends a constructor call: the tuple `tuple_cv` viewed as the event type, after the callee's own code."""
        return e.seq(
            e.let("tv", tuple_cv),
            e.let(
                "ev",
                retag_values(
                    e, e.v("tv"), mk(e, "evt", *[p(f, in_(e, f)) for f in EVENT_BASE])
                ),
            ),
            ret_m(
                e,
                ok_cve(
                    e,
                    cv_of(
                        e,
                        codes(e, cve_code(e, a(e, "function")), cve_code(e, e.v("ev"))),
                        cve_value(e, e.v("ev")),
                    ),
                ),
            ),
        )

    def tag(kind):
        return e.n(EVENTS.index(kind))

    def as_pt(tuple_expr):
        return e.mb.as_(tuple_expr, e.lower(in_(e, "pt")))

    def ctor(kind):
        if kind in SLICE_EVENTS:
            # The argument is a slice: a pair of a pointer and a length, read once through a binding.
            return result(
                staged_in(
                    e,
                    e.mb.labeled(
                        "ev",
                        e.seq(
                            e.let("s", graft(e, a(e, "argument"))),
                            e.mb.return_to(
                                "ev",
                                as_pt(
                                    e.tup(
                                        tag(kind),
                                        e.fld(e.v("s"), "data"),
                                        e.fld(e.v("s"), "len"),
                                        e.n(0),
                                    )
                                ),
                            ),
                        ),
                    ),
                )
            )
        if kind == "bool":
            return e.seq(
                e.let(
                    "c",
                    unwrap_cve_m(
                        e,
                        cast_value(e, xx(e), loc(e), in_(e, "bool"), a(e, "argument")),
                    ),
                ),
                result(
                    staged_in(
                        e,
                        as_pt(
                            e.tup(
                                tag(kind),
                                tg.null_ptr(e, e.lower(in_(e, "pu8"))),
                                e.n(0),
                                e.if_else(
                                    graft(e, e.v("c")),
                                    e.mb.as_(e.n(1), e.lower(in_(e, "i32"))),
                                    e.mb.as_(e.n(0), e.lower(in_(e, "i32"))),
                                ),
                            )
                        ),
                    )
                ),
            )
        if kind in INT_EVENTS:
            return e.seq(
                e.let(
                    "c",
                    unwrap_cve_m(
                        e, cast_value(e, xx(e), loc(e), in_(e, "i32"), a(e, "argument"))
                    ),
                ),
                result(
                    staged_in(
                        e,
                        as_pt(
                            e.tup(
                                tag(kind),
                                tg.null_ptr(e, e.lower(in_(e, "pu8"))),
                                e.n(0),
                                graft(e, e.v("c")),
                            )
                        ),
                    )
                ),
            )
        return e.seq(
            e.let(
                "z",
                staged_in(
                    e,
                    as_pt(
                        e.tup(
                            tag(kind),
                            tg.null_ptr(e, e.lower(in_(e, "pu8"))),
                            e.n(0),
                            e.n(0),
                        )
                    ),
                ),
            ),
            result(
                cv_of(
                    e,
                    codes(e, cve_code(e, a(e, "argument")), cve_code(e, e.v("z"))),
                    cve_value(e, e.v("z")),
                )
            ),
        )

    parts = []
    tg.null_let(e, parts, 1)
    for kind in EVENTS:
        parts.append(e.if_only(e.eq(in_(e, "kind"), e.s(kind)), ctor(kind)))
    parts.append(
        e.ret(err_cve(e, loc(e), e.cat(e.s("json: unknown event "), in_(e, "kind"))))
    )
    x.append(
        e.impl_interface(
            e.v("evc"),
            e.eval_builtin("aspect_function"),
            p("call", body(e, *parts)),
            p("exception_type", e.option_type_lowered_none()),
        )
    )

    # The event type: the tuple's aspects, except that it has no components and matches as a union.
    x.append(
        e.impl_interface(
            e.v("evt"), t(e, "evt_m"), *[p(f, in_(e, f)) for f in EVENT_BASE]
        )
    )
    self_type(
        e,
        x,
        "evt",
        e.s("json.event"),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "union")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "evt_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_none(e.mb.types_aspect()),
                ),
            ],
            type_aspect(e, xx(e), in_(e, "pt"), a(e, "key")),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    is_equal(e, xx(e), in_(e, "pt"), a(e, "source_type")),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.if_only(
                e.not_(is_equal(e, xx(e), in_(e, "pt"), cve_type(e, a(e, "cv")))),
                ret_m(
                    e,
                    err_cve(
                        e, loc(e), "json: only the event tuple can become an event"
                    ),
                ),
            ),
            e.ret(ok_cve(e, retag_values(e, a(e, "cv"), outer(e)))),
        ),
        no,
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "evt_m"))),
    )

    def payload_type(kind):
        if kind in SLICE_EVENTS:
            return in_(e, "slice_t")
        if kind == "bool":
            return in_(e, "bool")
        if kind in INT_EVENTS:
            return in_(e, "i32")
        return in_(e, "unit")

    def tuple_of(base_cv):
        return retag_values(e, base_cv, in_(e, "pt"))

    def extract(kind):
        if kind in SLICE_EVENTS:
            payload = e.mb.as_(
                e.tup(
                    e.mb.field(graft(e, e.v("tv")), e.n(1)),
                    e.mb.field(graft(e, e.v("tv")), e.n(2)),
                ),
                e.lower(in_(e, "slice_of")),
            )
            return ret_m(e, e.eresult_ok(cve_t(e), staged_in(e, payload)))
        if kind == "bool":
            return ret_m(
                e,
                e.eresult_ok(
                    cve_t(e),
                    staged_in(
                        e, e.not_(e.eq(e.mb.field(graft(e, e.v("tv")), e.n(3)), e.n(0)))
                    ),
                ),
            )
        if kind in INT_EVENTS:
            return ret_m(
                e,
                e.eresult_ok(
                    cve_t(e), staged_in(e, e.mb.field(graft(e, e.v("tv")), e.n(3)))
                ),
            )
        return ret_m(
            e,
            e.eresult_ok(
                cve_t(e),
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    e.call(e.eval_builtin("value_empty"), in_(e, "unit")),
                ),
            ),
        )

    x.append(
        e.impl_interface(
            e.v("evt"),
            e.eval_builtin("aspect_union"),
            p(
                "variants",
                e.list_new(
                    e.mb.builtin("types", "aspect_union_variant"),
                    *[_variant(e, kind, payload_type(kind)) for kind in EVENTS],
                ),
            ),
            p(
                "test",
                body(
                    e,
                    e.let("tv", tuple_of(a(e, "base"))),
                    e.let("vi", a(e, "variant_index")),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            staged_in(
                                e,
                                e.eq(
                                    e.mb.field(graft(e, e.v("tv")), e.n(0)),
                                    e.lower(e.v("vi")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    e.let("tv", tuple_of(a(e, "base"))),
                    *[
                        e.if_only(
                            e.eq(a(e, "variant_index"), e.int_of(i)), extract(kind)
                        )
                        for i, kind in enumerate(EVENTS)
                    ],
                    e.ret(err_cve(e, loc(e), "json: no such event variant")),
                ),
            ),
        )
    )


def _dep(e, out, name, fn, fn_t, params, fbody):
    """In a const function's host body: the dependency `<name>_<fn>` with the host-level type `fn_t`."""
    out.append(
        e.let(
            fn,
            func_dep(
                e,
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.cat(e.v(name), e.s("_" + fn)),
                params,
                fn_t,
                e.stage(fbody),
            ),
        )
    )


def _fn_t(e, params, ret, depth):
    """A function type over types `depth` below the module: at the module level (0) the const function `lib.fn` over
    constants, below it the host function."""
    if depth == 0:
        return e.call(
            e.fld(e.v("lib"), "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret))
        )
    return fn_type_of(e, up(e, e.v("lib"), depth), params, ret)


# ---- byte buffers and views: what json.atz touches bytes through ----

BUF_FIELDS = ["pv", "pi32", "ppv", "bytes_raw", "i32", "u8"]
BUF_METHODS = ["push", "clear", "pop", "len", "at", "slice"]
BUF_KINDS = {
    "push": ("mut", "value"),
    "clear": ("mut", "value"),
    "pop": ("mut", "value"),
    "len": ("shared", "value"),
    "at": ("inherit", "borrow"),
    "slice": ("shared", "value"),
}
VIEW_FIELDS = ["pu8", "i32", "pt2"]
VIEW_METHODS = ["len", "at"]


def _buffer_types(e, x):
    """`jbuf`, a byte vec's pointer with json.atz's buffer methods (bytes as ints), and `jview`, a (pointer, length)
    tuple with its view methods."""
    fields = [p(f, ty(e)) for f in BUF_FIELDS]
    handle_type(
        e,
        x,
        "jbuf",
        "jbuf_m",
        "json byte buffer",
        fields,
        {},
        BUF_METHODS,
        kinds=BUF_KINDS,
    )

    def vec():
        return e.mb.as_(self_v(e), e.lower(e.v("bytes_raw")))

    def buf_body(kind):
        if kind == "push":
            # The byte is an i32 (json.atz computes bytes as ints): a constant casts (range-checked), a runtime value
            # wraps.
            arg = graft(e, a(e, "argument"))
            u8 = e.lower(e.v("u8"))
            return e.if_else(
                is_const(e, xx(e), cve_type(e, a(e, "argument"))),
                staged_in(e, e.call(e.fld(vec(), "push"), e.mb.as_(arg, u8))),
                staged_in(
                    e, e.call(e.fld(vec(), "push"), e.call(e.fld(arg, "wrap"), u8))
                ),
            )
        if kind == "clear":
            return e.call(e.fld(vec(), "clear"), e.tup())
        if kind == "pop":
            # The vec's `len` is read-only: the last byte comes off through `pop` (its value unused).
            return e.call(e.fld(vec(), "pop"), e.tup())
        if kind == "len":
            return e.fld(vec(), "len")
        if kind == "at":
            return e.mb.as_(
                e.call(e.fld(vec(), "at"), graft(e, a(e, "argument"))),
                e.lower(e.v("i32")),
            )
        if kind == "slice":
            return e.call(e.fld(vec(), "slice"), e.tup())
        raise AssertionError(kind)

    handle_methods(
        e, x, "jbuf", "jbuf_m", fields, BUF_METHODS, buf_body, host=("push",)
    )

    fields = [p(f, ty(e)) for f in VIEW_FIELDS]
    handle_type(
        e,
        x,
        "jview",
        "jview_m",
        "json byte view",
        fields,
        {},
        VIEW_METHODS,
        under="pt2",
        kinds={"len": ("shared", "value"), "at": ("inherit", "borrow")},
    )

    def tv():
        return graft(e, e.v("tv"))

    def view_body(kind):
        if kind == "len":
            return e.mb.field(tv(), e.n(1))
        if kind == "at":
            return e.mb.as_(
                e.mb.field(
                    e.mb.as_(e.mb.field(tv(), e.n(0)), e.lower(e.v("pu8"))),
                    graft(e, a(e, "argument")),
                ),
                e.lower(e.v("i32")),
            )
        raise AssertionError(kind)

    handle_methods(
        e,
        x,
        "jview",
        "jview_m",
        fields,
        VIEW_METHODS,
        view_body,
        prelude=lambda: [e.let("tv", retag_values(e, e.v("recv"), e.v("pt2")))],
    )


# ---- the parser ----

PARSER_FIELDS = ["pv", "pi32", "ppv", "buf", "next"]


def _parser_new_body(e, tg):
    d = BODY_MOD
    stmts = [
        e.let("h", tg.malloc(e, e.n(HEADER), d)),
        e.mb.set(_pcell(e, e.v("h"), PTR_SLOT["ctx"], d), e.v("ctx")),
        # The buffers are the parser's (freed with it): the owned vecs `bytes_new` yields are parked in the header as
        # their under values.
        e.let("__data", e.call(up(e, e.v("bytes_new"), d), e.tup())),
        e.let("__stack", e.call(up(e, e.v("bytes_new"), d), e.tup())),
        e.mb.set(
            _pcell(e, e.v("h"), PTR_SLOT["data"], d),
            e.call(e.fld(e.v("__data"), "forget"), e.tup()),
        ),
        e.mb.set(
            _pcell(e, e.v("h"), PTR_SLOT["stack"], d),
            e.call(e.fld(e.v("__stack"), "forget"), e.tup()),
        ),
    ]
    for name, index in REGISTER_CELL.items():
        stmts.append(
            e.mb.set(
                _cell(e, e.v("h"), index, d), e.n(json.UNREAD if name == "c" else 0)
            )
        )
    stmts.append(e.ret(e.v("h")))
    return e.seq(*stmts)


def _parser_free_body(e, tg):
    d = BODY_MOD

    def owned_vec(slot):
        return e.mb.as_(
            e.mb.as_(_pcell(e, e.v("p"), slot, d), up(e, e.v("bytes_raw"), d)),
            up(e, e.v("bytes_own"), d),
        )

    return e.seq(
        e.seq(
            e.let("data", owned_vec(PTR_SLOT["data"])),
            e.let("stack", owned_vec(PTR_SLOT["stack"])),
        ),
        tg.free(e, e.v("p"), d),
    )


def _parser_next_body(e, tg):
    d = BODY_MOD
    ops = [
        p("int", up(e, e.v("i32"), d)),
        p("read", up(e, e.v("read"), BODY_HOST)),
        p(
            "event",
            e.rec(*[p(kind, up(e, e.v("ev_" + kind), BODY_HOST)) for kind in EVENTS]),
        ),
        p("p", e.mb.as_(e.v("p"), up(e, e.v("places"), BODY_HOST))),
    ]
    return e.seq(e.ret(e.call(up(e, e.fld(e.v("json"), "next"), d), e.rec(*ops))))


def _parser_setup(e, out):
    """In the const function's host body: the parser types over the dependencies, and the events; the result
    constant."""
    out.append(
        e.let(
            "raw",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jpt"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in PARSER_FIELDS]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    out.append(
        e.let(
            "owned_r",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_owning")),
                e.rec(
                    p("under", e.v("raw")),
                    p("destroy", e.stage(e.call(e.lower(e.v("free")), e.v("self")))),
                    p("new", e.v("new")),
                ),
            ),
        )
    )
    out.append(
        tm.const_result(
            e,
            *[(f, e.fld(e.v("owned_r"), f)) for f in ["type", "own", "ref", "mut"]],
            ("raw", e.v("raw")),
            ("new", e.fld(e.v("owned_r"), "new")),
            (
                "event",
                [("type", e.v("event_t"))]
                + [(kind, e.v("ev_" + kind)) for kind in EVENTS],
            ),
        )
    )


def _handle_places(e, slots, cells, vec_slots=()):
    """The places of a handle: pointer slots (ptr(void)), i32 cells, and byte vecs in pointer slots."""
    places = {}
    for name, slot in slots.items():
        places[name] = lambda self_as, slot=slot: e.mb.field(self_as("ppv"), e.n(slot))
    for name, index in cells.items():
        places[name] = lambda self_as, index=index: e.mb.field(
            self_as("pi32"), e.n(index)
        )
    for name, slot in vec_slots:
        places[name] = lambda self_as, slot=slot: e.mb.as_(
            e.mb.field(self_as("ppv"), e.n(slot)), e.lower(in_(e, "buf"))
        )
    return places


def _parser_const_fn(e, x, tg):
    # `next` (the reader dependency) is a lowering wrapper.
    fields = [p(f, e.mb.eval_value() if f == "next" else ty(e)) for f in PARSER_FIELDS]
    places = _handle_places(
        e,
        {"ctx": PTR_SLOT["ctx"]},
        REGISTER_CELL,
        [("data", PTR_SLOT["data"]), ("stack", PTR_SLOT["stack"])],
    )
    handle_type(
        e,
        x,
        "jpt",
        "jpt_m",
        "json parser",
        fields,
        places,
        ["next"],
        ptr_cast=e.lower(e.v("ptr_cast")),
        kinds={"next": ("mut", "value")},
    )

    def method_body(kind):
        return e.call(e.lower(e.v("next")), self_v(e))

    handle_methods(e, x, "jpt", "jpt_m", fields, ["next"], method_body)

    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "json.parser: argument has no value")),
        ),
        e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("rk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), "json.parser: argument must be {name, read}")),
        ),
        e.let(
            "fields",
            bim(
                e,
                asp_iface(e, "record"),
                "take_fields",
                e.fld(e.v("rk"), "value"),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("value", cve_value(e, e.v("argv"))),
                ),
            ),
        ),
        e.let("readcv", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s("read")))),
        e.if_only(
            e.not_(cve_has(e, e.v("readcv"))),
            ret_m(e, err_cve(e, loc(e), "json.parser: read has no value")),
        ),
        e.let("namecv", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s("name")))),
        e.if_only(
            e.not_(
                has_b(
                    e,
                    xx(e),
                    cve_type(e, e.v("namecv")),
                    e.mb.eval_aspect_string_const(),
                )
            ),
            ret_m(e, err_cve(e, loc(e), "json.parser: name must be a constant string")),
        ),
        # The reader is called from the next dependency, so it must be a constant callable (a dependency, a function
        # or an import): a lowering wrapper.
        *const_arg(e, "json.parser", e.v("readcv"), "wrapper", "read"),
        e.let(
            "name",
            e.cat(
                e.s("json_parser_"),
                ident_of(
                    e,
                    bim(
                        e,
                        e.mb.eval_aspect_string_const(),
                        "get",
                        lookup_v(
                            e,
                            xx(e),
                            cve_type(e, e.v("namecv")),
                            e.mb.eval_aspect_string_const(),
                        ),
                        cve_value(e, e.v("namecv")),
                    ),
                ),
            ),
        ),
    ]
    for name in EVENT_BASE + ["pv", "void"]:
        parts.append(e.let(name, e.lower(e.v(name))))
    tg.null_let(e, parts, 1)
    parts.append(
        e.let(
            "event_t",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("evt"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in EVENT_BASE]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    for kind in EVENTS:
        parts.append(
            e.let(
                "ev_" + kind,
                lower_wrap(
                    e,
                    e.call(
                        e.lower(e.fld(e.v("evc"), "new")),
                        e.rec(
                            p("kind", e.s(kind)), *[p(f, e.v(f)) for f in EVENT_BASE]
                        ),
                    ),
                ),
            )
        )
    parts.append(e.let("new_t", _fn_t(e, [e.v("pv")], e.v("pv"), 1)))
    parts.append(e.let("free_t", _fn_t(e, [e.v("pv")], e.v("void"), 1)))
    parts.append(e.let("next_t", _fn_t(e, [e.v("pv")], e.v("event_t"), 1)))
    for name in ["pi32", "ppv", "bytes_raw", "u8", "ptr_cast"]:
        parts.append(e.let(name, e.lower(e.v(name))))
    parts.append(
        e.let(
            "buf",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jbuf"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in BUF_FIELDS]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    # The handle the dependencies use for the state's places: it never calls `next`, so that field is a stand-in.
    parts.append(
        e.let(
            "places",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jpt"), "new")),
                    # `next` is not made yet (its body reads these places): a stand-in wrapper, never called.
                    e.rec(
                        *[p(f, e.v(f)) for f in PARSER_FIELDS if f != "next"],
                        p("next", lower_wrap(e, e.v("pv"))),
                    ),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    _dep(e, parts, "name", "new", e.v("new_t"), ["ctx"], _parser_new_body(e, tg))
    _dep(e, parts, "name", "free", e.v("free_t"), ["p"], _parser_free_body(e, tg))
    _dep(e, parts, "name", "next", e.v("next_t"), ["p"], _parser_next_body(e, tg))
    _parser_setup(e, parts)
    const_fn(
        e,
        x,
        "parser_b",
        "json.parser",
        body(e, *parts),
        result=owned_result(
            ("raw", "type"),
            ("new", "wrapper"),
            (
                "event",
                ("rec", [("type", "type")] + [(kind, "wrapper") for kind in EVENTS]),
            ),
        ),
        arg=("rec", [("name", "str"), ("read", "wrapper")]),
    )


# ---- the writer ----


def _writer_piece_body(e, tg, piece):
    d = BODY_MOD
    ops = [
        p("write", up(e, e.v("write"), BODY_HOST)),
        p("w", e.mb.as_(e.v("w"), up(e, e.v("places"), BODY_HOST))),
    ]
    params = WRITER_PIECES[piece]
    if piece != "bool" and params:
        ops.append(p("int", up(e, e.v("i32"), d)))
    if params == ["v"]:
        ops.append(p("value", e.v("v")))
    if params != ["ptr", "len"]:
        return e.call(up(e, e.fld(e.v("json"), "write_" + piece), d), e.rec(*ops))
    # The view is bound first: json.atz splices `s` wherever it touches the bytes, so it must carry no code.
    ops.append(p("s", e.v("sv")))
    call = e.call(up(e, e.fld(e.v("json"), "write_" + piece), d), e.rec(*ops))
    return e.seq(
        e.let(
            "sv",
            e.mb.as_(
                e.mb.as_(e.tup(e.v("ptr"), e.v("len")), up(e, e.v("pt2"), d)),
                up(e, e.v("view"), BODY_HOST),
            ),
        ),
        call,
    )


def _writer_new_body(e, tg):
    d = BODY_MOD
    return e.seq(
        e.let("h", tg.malloc(e, e.n(WRITER_HEADER), d)),
        e.mb.set(_pcell(e, e.v("h"), 0, d), e.v("ctx")),
        e.mb.set(_cell(e, e.v("h"), PENDING_CELL, d), e.n(0)),
        e.ret(e.v("h")),
    )


def _writer_setup(e, out):
    """In the const function's host body: the writer types over the dependencies; the result constant."""
    out.append(
        e.let(
            "raw",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jwt"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in WRITER_FIELDS]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    out.append(
        e.let(
            "owned_r",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_owning")),
                e.rec(
                    p("under", e.v("raw")),
                    p("destroy", e.stage(e.call(e.lower(e.v("free")), e.v("self")))),
                    p("new", e.v("new")),
                ),
            ),
        )
    )
    out.append(
        tm.const_result(
            e,
            *[(f, e.fld(e.v("owned_r"), f)) for f in ["type", "own", "ref", "mut"]],
            ("raw", e.v("raw")),
            ("new", e.fld(e.v("owned_r"), "new")),
        )
    )


def _writer_const_fn(e, x, tg):
    # The writer pieces are dependencies: lowering wrappers.
    fields = [
        p(f, e.mb.eval_value() if f in WRITER_PIECES else ty(e)) for f in WRITER_FIELDS
    ]
    places = _handle_places(e, {"ctx": 0}, {"pending": PENDING_CELL})
    handle_type(
        e,
        x,
        "jwt",
        "jwt_m",
        "json writer",
        fields,
        places,
        WRITER_METHODS,
        ptr_cast=e.lower(e.v("ptr_cast")),
        kinds={m: ("mut", "value") for m in WRITER_METHODS},
    )

    def method_body(kind):
        if kind == "clear":
            return e.mb.set(
                e.mb.field(
                    conv(e, e.lower(e.v("ptr_cast")), self_v(e), e.lower(e.v("pi32"))),
                    e.n(PENDING_CELL),
                ),
                e.n(0),
            )
        params = WRITER_PIECES[kind]
        dep = e.lower(e.v(kind))
        if not params:
            return e.call(dep, self_v(e))
        if params == ["v"]:
            return e.call(dep, e.tup(self_v(e), graft(e, a(e, "argument"))))
        return e.seq(
            e.let("s", graft(e, a(e, "argument"))),
            e.call(
                dep, e.tup(self_v(e), e.fld(e.v("s"), "data"), e.fld(e.v("s"), "len"))
            ),
        )

    handle_methods(
        e,
        x,
        "jwt",
        "jwt_m",
        fields,
        WRITER_METHODS,
        method_body,
        prelude=lambda: [e.let("ptr_cast", e.lower(e.v("ptr_cast")))],
    )

    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "json.writer: argument has no value")),
        ),
        e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("rk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), "json.writer: argument must be {name, write}")),
        ),
        e.let(
            "fields",
            bim(
                e,
                asp_iface(e, "record"),
                "take_fields",
                e.fld(e.v("rk"), "value"),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("value", cve_value(e, e.v("argv"))),
                ),
            ),
        ),
        e.let("writecv", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s("write")))),
        e.if_only(
            e.not_(cve_has(e, e.v("writecv"))),
            ret_m(e, err_cve(e, loc(e), "json.writer: write has no value")),
        ),
        e.let("namecv", unwrap_cve_m(e, e.call_m(e.v("fields"), "get", e.s("name")))),
        e.if_only(
            e.not_(
                has_b(
                    e,
                    xx(e),
                    cve_type(e, e.v("namecv")),
                    e.mb.eval_aspect_string_const(),
                )
            ),
            ret_m(e, err_cve(e, loc(e), "json.writer: name must be a constant string")),
        ),
        *const_arg(e, "json.writer", e.v("writecv"), "wrapper", "write"),
        e.let(
            "name",
            e.cat(
                e.s("json_writer_"),
                ident_of(
                    e,
                    bim(
                        e,
                        e.mb.eval_aspect_string_const(),
                        "get",
                        lookup_v(
                            e,
                            xx(e),
                            cve_type(e, e.v("namecv")),
                            e.mb.eval_aspect_string_const(),
                        ),
                        cve_value(e, e.v("namecv")),
                    ),
                ),
            ),
        ),
    ]
    for name in ["pv", "pu8", "i32", "bool", "void", "ptr_cast"]:
        parts.append(e.let(name, e.lower(e.v(name))))
    parts.append(e.let("new_t", _fn_t(e, [e.v("pv")], e.v("pv"), 1)))
    parts.append(e.let("w_t", _fn_t(e, [e.v("pv")], e.v("void"), 1)))
    for name in ["pi32", "ppv", "pt2"]:
        parts.append(e.let(name, e.lower(e.v(name))))
    parts.append(
        e.let(
            "view",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jview"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in VIEW_FIELDS]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    # The handle the dependencies use for the state's places: it never calls the pieces, so those are stand-ins.
    parts.append(
        e.let(
            "places",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jwt"), "new")),
                    # The pieces are not made yet (their bodies read these places): stand-in wrappers, never called.
                    e.rec(
                        *[p(f, e.v(f)) for f in ["pv", "pi32", "ppv"]],
                        *[p(k, lower_wrap(e, e.v("pv"))) for k in WRITER_PIECES],
                    ),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    parts.append(e.let("wi_t", _fn_t(e, [e.v("pv"), e.v("i32")], e.v("void"), 1)))
    parts.append(e.let("wb_t", _fn_t(e, [e.v("pv"), e.v("bool")], e.v("void"), 1)))
    parts.append(
        e.let("ws_t", _fn_t(e, [e.v("pv"), e.v("pu8"), e.v("i32")], e.v("void"), 1))
    )
    _dep(e, parts, "name", "new", e.v("new_t"), ["ctx"], _writer_new_body(e, tg))
    _dep(e, parts, "name", "free", e.v("w_t"), ["w"], tg.free(e, e.v("w"), BODY_MOD))
    for piece, params in WRITER_PIECES.items():
        fn_t = (
            "wb_t" if piece == "bool" else {0: "w_t", 1: "wi_t", 2: "ws_t"}[len(params)]
        )
        _dep(
            e,
            parts,
            "name",
            piece,
            e.v(fn_t),
            ["w"] + params,
            _writer_piece_body(e, tg, piece),
        )
    _writer_setup(e, parts)
    const_fn(
        e,
        x,
        "writer_b",
        "json.writer",
        body(e, *parts),
        result=owned_result(("raw", "type"), ("new", "wrapper")),
        arg=("rec", [("name", "str"), ("write", "wrapper")]),
    )


# ---- a reader over memory and a sink into a vec ----

SR_LEN_CELL = 2
SR_POS_CELL = 3
SR_HEADER = 16


def _readers(e, x, tg):
    """The slice reader and vec writer dependencies, module-level values (their bodies see the module one up)."""
    d = 1

    def dep(name, fn_t, params, fbody):
        lib_func_dep(e, x, "lib", name, params, e.v(fn_t), fbody)

    x.append(e.let("sr_new_t", _fn_t(e, [e.v("pu8"), e.v("i32")], e.v("pv"), 0)))
    x.append(e.let("sr_free_t", _fn_t(e, [e.v("pv")], e.v("void"), 0)))
    dep(
        "json_slice_reader_read",
        "read_t",
        ["r"],
        e.seq(
            e.let("b", e.mb.as_(e.n(-1), up(e, e.v("i32"), d))),
            e.if_only(
                e.mb.operator_lt(
                    _cell(e, e.v("r"), SR_POS_CELL, d),
                    _cell(e, e.v("r"), SR_LEN_CELL, d),
                ),
                e.seq(
                    e.mb.set(
                        e.v("b"),
                        e.mb.as_(
                            e.mb.field(
                                conv(
                                    e,
                                    up(e, e.v("ptr_cast"), d),
                                    _pcell(e, e.v("r"), 0, d),
                                    up(e, e.v("pu8"), d),
                                ),
                                _cell(e, e.v("r"), SR_POS_CELL, d),
                            ),
                            up(e, e.v("i32"), d),
                        ),
                    ),
                    e.mb.set(
                        _cell(e, e.v("r"), SR_POS_CELL, d),
                        e.mb.operator_add(_cell(e, e.v("r"), SR_POS_CELL, d), e.n(1)),
                    ),
                ),
            ),
            e.ret(e.v("b")),
        ),
    )
    dep(
        "json_slice_reader_new",
        "sr_new_t",
        ["ptr", "len"],
        e.seq(
            e.let("r", tg.malloc(e, e.n(SR_HEADER), d)),
            e.mb.set(
                _pcell(e, e.v("r"), 0, d),
                conv(e, up(e, e.v("ptr_cast"), d), e.v("ptr"), up(e, e.v("pv"), d)),
            ),
            e.mb.set(_cell(e, e.v("r"), SR_LEN_CELL, d), e.v("len")),
            e.mb.set(_cell(e, e.v("r"), SR_POS_CELL, d), e.n(0)),
            e.ret(e.v("r")),
        ),
    )
    dep("json_slice_reader_free", "sr_free_t", ["r"], tg.free(e, e.v("r"), d))
    dep(
        "json_vec_writer_write",
        "write_t",
        ["v", "b"],
        e.call(
            e.fld(e.mb.as_(e.v("v"), up(e, e.v("bytes_raw"), d)), "push"),
            e.call(e.fld(e.v("b"), "wrap"), up(e, e.v("u8"), d)),
        ),
    )
    x.append(
        e.let(
            "slice_reader",
            e.rec(
                p("read", e.v("json_slice_reader_read")),
                p("new", e.v("json_slice_reader_new")),
                p("free", e.v("json_slice_reader_free")),
            ),
        )
    )
    x.append(e.let("vec_writer", e.rec(p("write", e.v("json_vec_writer_write")))))


def module(e, kind):
    tg = _Target(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("json", e.import_local("json", json.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    for prim in ["i32", "u8", "void", "unit"]:
        x.append(e.let(prim, e.fld(e.v("lib"), prim)))
    x.append(e.let("bool", e.fld(e.v("lib"), "i1")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pi32", e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))))
    x.append(e.let("ppv", e.call(e.fld(e.v("lib"), "ptr"), e.v("pv"))))
    x.append(e.let("pu8", e.call(e.fld(e.v("lib"), "ptr"), e.v("u8"))))
    x.append(e.let("ptr_cast", e.fld(e.v("lib"), "ptr_cast")))
    x.append(e.let("ptr_to_int", e.fld(e.v("lib"), "ptr_to_int")))
    x.append(e.let("i64", e.fld(e.v("lib"), "i64")))
    x.append(
        e.let(
            "pt",
            e.call(
                e.fld(e.v("lib"), "tuple"),
                e.tup(e.v("i32"), e.v("pu8"), e.v("i32"), e.v("i32")),
            ),
        )
    )
    x.append(
        e.let("pt2", e.call(e.fld(e.v("lib"), "tuple"), e.tup(e.v("pu8"), e.v("i32"))))
    )
    x.append(e.let("read_t", _fn_t(e, [e.v("pv")], e.v("i32"), 0)))
    x.append(e.let("write_t", _fn_t(e, [e.v("pv"), e.v("i32")], e.v("void"), 0)))
    x.append(e.let("bytes", e.call(e.fld(e.v("vec"), "type"), e.v("u8"))))
    for f in ["type", "own", "raw", "new"]:
        x.append(e.let("bytes_" + f, e.fld(e.v("bytes"), f)))
    x.append(e.let("slice_r", e.call(e.fld(e.v("slice"), "type"), e.v("u8"))))
    x.append(e.let("slice_t", e.fld(e.v("slice_r"), "type")))
    x.append(e.let("slice_of", e.fld(e.v("slice_r"), "of")))
    _event_objs(e, x, tg)
    _buffer_types(e, x)
    _parser_const_fn(e, x, tg)
    _writer_const_fn(e, x, tg)
    _readers(e, x, tg)
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("parser", e.fld(e.v("parser_b"), "func")),
                p("writer", e.fld(e.v("writer_b"), "func")),
                *[
                    p(n, e.v(n))
                    for n in ["read_t", "write_t", "slice_reader", "vec_writer"]
                ],
            )
        )
    )

    return x
