"""json-llvm.atz: json parsers and writers as ordinary llvm target functions. The parsing and serializing logic comes
from json.atz; this module gives it a representation.

Memory comes from libc (record-llvm.atz and vec-llvm.atz); an allocation that fails traps.

`parser({name, read, ctx})` yields `{type, ref, mut, new, next, event}` for a constant reader `read`, a target
function `(ctx) -> i32` (a dependency, a `func_fn` result or an import) returning the next byte of input or a negative
int at its end, `ctx` the type of the value passed to it, and a constant string `name` naming the reader in the
dependencies below:
- a parser is an owned record (record-llvm.atz): the reader's argument (`ctx`), the byte vecs (vec.atz) of the
  current token and of the container stack, and the state machine's registers; dropping it drops them all;
- `new(c)` yields a parser reading through `read`, the value `c` moved into it (`read` gets the record's `ctx`
  field: a `ctx` that drops is passed as its in-place use, a mutable borrow);
- `next(p)` (`p` the parser's mutable borrow) yields the next event: one value or structural token of the document,
  consumed through `read`, as a value of the event union `event.type`, read with `match`. The variants are `end` (the
  document is complete; every later call yields it too), `error` (an int code: 1 unexpected byte, 2 unexpected end of
  input, 4 data after the document, 5 bad escape; every later call yields it too), `null`, `bool` (the target's
  boolean, `i1`), `number`, `string` and `key` (a byte slice, slice.atz, of the token's content, valid until the next
  call or the parser's drop; keys arrive before their values, strings decoded), `object_begin`, `object_end`,
  `array_begin`, `array_end`. `event` also holds the constructors, one per variant, as function values. There is no
  depth limit.
The functions `json_parser_<name>_new` and `_next` are dependencies (`func_dep`): a module gets them when its code
first uses them, once per reader however many parsers it makes.

`writer({name, write, ctx})` yields `{type, ref, mut, new, into, clear, <piece>...}` for a constant sink `write`, a
target function `(ctx, i32) -> void` taking a byte of output, `ctx` the type of its first argument, and a constant
string `name` naming it:
- a writer is an owned record: the sink's argument (`ctx`) and the comma state;
- `new(c)` yields a writer writing through `write(w.ctx, b)`, the value `c` moved into it;
- `into(w)` consumes the writer `w` (moved: a use of its binding after is a compile error) and yields its `ctx`;
- the pieces, each taking the writer's mutable borrow first: `null(w)`, `bool((w, v))`, `int((w, v))`,
  `number((w, s))` (the raw bytes of a number, a byte slice), `string((w, s))` and `key((w, s))` (utf-8 bytes, escaped
  as json needs; a key ends with its colon), `object_begin(w)`, `object_end(w)`, `array_begin(w)`, `array_end(w)` each
  write one piece of compact json, with the comma a value needs before it; `clear(w)` forgets the comma state so a
  new document may start.
The functions `json_writer_<name>_<piece>`, `_new` and `_into` are dependencies.

`read_t` and `write_t` are the function types of a reader and a sink over a plain pointer argument (`ptr(void)`, say
null for stdin and stdout), so an app defines them against the library's contract.

`bytes_parser` is the parser over the bytes of a byte vec: `{type, ref, mut, new, next, event}` as above, where
`new(t)` takes the vec's shared borrow and is a lifetime function (lifetimes.atz's `call_of`): the parser holds a
shared loan on the vec while it lives, so the vec can neither drop, move nor change before the parser drops. Its
reader keeps the vec's data pointer and length (the reader's state is a record of its own, the parser's `ctx`).
`vec_writer` is the writer into a byte vec it owns: `new(b)` takes the vec by move, and the json written is appended
to it; the vec comes back out of the writer by consuming it (`let b = into(w)`). The dependencies are
`json_slice_reader_read`, `json_bytes_parser_of`, `json_vec_writer_write` and the parser's and writer's own
(`json_parser_bytes_*`, `json_writer_vec_*`).
"""

from .. import target_mb as tm

from ..core import values
from ..eco_mb import p
from ..memory import lifetimes
from ..llvm.app import lifetime_func_deps
from ..target_mb import (
    lib_func_dep,
    TargetLlvm,
    func_dep,
    owner_result,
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

FILE = "json-llvm.atz"

EVENTS = json.EVENTS
SLICE_EVENTS = ["number", "string", "key"]
INT_EVENTS = ["error", "bool"]
# What the event type carries: the target's i32, the byte pointer type, the target's unit (the payload type of the
# bare variants), the tuple type `(i32 tag, ptr(u8) data, usize len, i32 value)` the event is a view of, and the
# byte slice constructor (the payload of number, string and key is a slice).
EVENT_BASE = ["i32", "bool", "pu8", "unit", "pt", "slice_t", "slice_of"]

WRITER_PIECES = {
    "null": [],
    "bool": ["v"],
    "int": ["v"],
    "number": ["s"],
    "string": ["s"],
    "key": ["s"],
    "object_begin": [],
    "object_end": [],
    "array_begin": [],
    "array_end": [],
}
WRITER_METHODS = list(WRITER_PIECES) + ["clear"]

# Stage depths, as in vec.py: the dependencies are made in the const function's host body and their bodies are
# staged there, so a body sees the host locals one lower up and module-level values two up; the setup staged in the
# caller's context also sits one below the host body.
BODY_MOD = 2
BODY_HOST = 1


class _Target(TargetLlvm):
    """json's target: the sibling libraries, the null byte pointer bound in host code."""

    def imports(self, e, out):
        super().imports(e, out, heap=True, libs=("slice", "vec", "record"))

    def null_let(self, e, out, depth):
        """In host code `depth` below the module: the null byte pointer (a reference whose type must be a constant
        there) and the pointer conversion that retags it."""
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
        return conv(e, up(e, e.v("null_cast"), BODY_HOST), up(e, e.v("null_v"), BODY_HOST), pu8)


def _variant(e, key, type_):
    return e.call(
        e.eval_builtin("aspect_union_variant"),
        e.rec(p("key", e.mb.as_(e.s(key), e.mb.types_constkey())), p("type", type_)),
    )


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

    x.append(e.impl_interface(e.v("evc"), t(e, "evc_m"), *[p(f, in_(e, f)) for f, _ in evc_fields]))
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
                retag_values(e, e.v("tv"), mk(e, "evt", *[p(f, in_(e, f)) for f in EVENT_BASE])),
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
                    unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "i32"), a(e, "argument"))),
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
    parts.append(e.ret(err_cve(e, loc(e), e.cat(e.s("json: unknown event "), in_(e, "kind")))))
    x.append(
        e.impl_interface(
            e.v("evc"),
            e.eval_builtin("aspect_function"),
            p("call", body(e, *parts)),
            p("exception_type", e.option_type_lowered_none()),
        )
    )

    # The event type: the tuple's aspects, except that it has no components and matches as a union.
    x.append(e.impl_interface(e.v("evt"), t(e, "evt_m"), *[p(f, in_(e, f)) for f in EVENT_BASE]))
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
                    err_cve(e, loc(e), "json: only the event tuple can become an event"),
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
                    staged_in(e, e.not_(e.eq(e.mb.field(graft(e, e.v("tv")), e.n(3)), e.n(0)))),
                ),
            )
        if kind in INT_EVENTS:
            return ret_m(
                e,
                e.eresult_ok(cve_t(e), staged_in(e, e.mb.field(graft(e, e.v("tv")), e.n(3)))),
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
                        e.if_only(e.eq(a(e, "variant_index"), e.int_of(i)), extract(kind))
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
        return e.call(e.fld(e.v("lib"), "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))
    return fn_type_of(e, up(e, e.v("lib"), depth), params, ret)


# ---- byte buffers and views: what json.atz touches bytes through ----

BUF_FIELDS = ["bm", "i32", "u8"]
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
    """`jbuf`, a byte vec's mutable borrow with json.atz's buffer methods (bytes as ints, lengths and indices
    usize), and `jview`, a (pointer, usize length) tuple with its view methods."""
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
        under="bm",
        kinds=BUF_KINDS,
    )

    def vec():
        return self_v(e, "bm")

    def buf_body(kind):
        if kind == "push":
            # The byte is an i32 (json.atz computes bytes as ints): a constant casts (range-checked), a runtime value
            # wraps.
            arg = graft(e, a(e, "argument"))
            u8 = e.lower(e.v("u8"))
            return e.if_else(
                is_const(e, xx(e), cve_type(e, a(e, "argument"))),
                staged_in(e, e.call(e.fld(vec(), "push"), e.mb.as_(arg, u8))),
                staged_in(e, e.call(e.fld(vec(), "push"), e.call(e.fld(arg, "wrap"), u8))),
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

    handle_methods(e, x, "jbuf", "jbuf_m", fields, BUF_METHODS, buf_body, host=("push",))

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
                tm.ptr_at(
                    e,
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

# The state handle's fields: the parser record's mutable borrow, the byte vec's mutable borrow and the buffer view
# over it.
PLACES_FIELDS = ["rm", "bm", "buf"]


def _places_type(e, x):
    """`jpt`, the parser state json.atz's `next` touches: a handle over the parser record's mutable borrow whose
    places are the record's fields, the byte vecs viewed as buffers (`jbuf`)."""
    places = {}
    for name in ["ctx"] + json.REGISTERS:
        places[name] = lambda self_as, name=name: e.fld(self_as("rm"), name)
    for name in ["data", "stack"]:
        places[name] = lambda self_as, name=name: e.mb.as_(
            e.mb.as_(e.fld(self_as("rm"), name), e.lower(in_(e, "bm"))), e.lower(in_(e, "buf"))
        )
    handle_type(
        e,
        x,
        "jpt",
        "jpt_m",
        "json parser state",
        [p(f, ty(e)) for f in PLACES_FIELDS],
        places,
        [],
        under="rm",
    )


def _parser_new_body(e):
    """The parser record over the reader's argument `ctx` (moved in), empty buffers and the start registers."""
    d = BODY_MOD
    fields = [
        p("ctx", e.v("ctx")),
        p("data", e.call(up(e, e.v("bytes_new"), d), e.tup())),
        p("stack", e.call(up(e, e.v("bytes_new"), d), e.tup())),
    ]
    for name in json.REGISTERS:
        fields.append(p(name, e.mb.as_(e.n(json.UNREAD if name == "c" else 0), up(e, e.v("i32"), d))))
    return e.seq(e.ret(e.call(up(e, e.v("prec_new"), BODY_HOST), e.rec(*fields))))


def _parser_next_body(e):
    d = BODY_MOD
    ops = [
        p("int", up(e, e.v("i32"), d)),
        p("size", up(e, e.v("usize"), d)),
        p("read", up(e, e.v("read"), BODY_HOST)),
        p(
            "event",
            e.rec(*[p(kind, up(e, e.v("ev_" + kind), BODY_HOST)) for kind in EVENTS]),
        ),
        p("p", e.mb.as_(e.v("p"), up(e, e.v("places"), BODY_HOST))),
    ]
    return e.seq(e.ret(e.call(up(e, e.fld(e.v("json"), "next"), d), e.rec(*ops))))


def _callback_fields(e, label, callback):
    """Statements of a json const function reading its argument's `fields`: `callback` (a lowering wrapper: the reader
    or the sink), `namecv` (a constant string) and `ctx_t` (the type of the callback's argument), all read before any
    failure leaves, so the errors of all are the call's."""
    c = "__jec"

    def callback_stmts(fail):
        return [
            e.let(callback + "cv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s(callback)), fail)),
            *const_arg(e, label, e.v(callback + "cv"), "wrapper", callback, fail=fail),
        ]

    def name_stmts(fail):
        return [
            e.let("namecv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("name")), fail)),
            e.if_only(
                e.not_(
                    has_b(
                        e,
                        xx(e),
                        cve_type(e, e.v("namecv")),
                        e.mb.eval_aspect_string_const(),
                    )
                ),
                fail(label + ": name must be a constant string"),
            ),
        ]

    def ctx_stmts(fail):
        return [
            e.let("ctxcv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("ctx")), fail)),
            *const_arg(e, label, e.v("ctxcv"), "type", "ctx_t", fail=fail),
        ]

    return [
        tm.gather_let(e, c),
        tm.part_opt(e, c, callback, tm.bound_type(e, "wrapper"), callback_stmts),
        tm.part_opt(e, c, "namecv", cve_t(e), name_stmts),
        tm.part_opt(e, c, "ctx_t", ty(e), ctx_stmts),
        tm.fail_gathered(e, c, tm.fail_ret(e)),
        tm.part_value(e, callback),
        tm.part_value(e, "namecv"),
        tm.part_value(e, "ctx_t"),
    ]


def _record_of(e, label, bind, fields):
    """Host statements binding `bind_<type|ref|mut|new|take>` to record-llvm.atz's owned record over `fields` (pairs
    of a field name and a host expression of its type), made in the caller's context."""
    return tm.macro_types(
        e,
        label,
        e.fld(e.v("record"), "type"),
        e.rec(p("fields", e.rec(*[p(f, e.lower(t_)) for f, t_ in fields]))),
        bind,
        ["type", "ref", "mut"],
        ["new", "take"],
    )


def _arg_fields(e, label, shape):
    """Host statements binding `fields` to the const function's argument record's fields (`shape` names them in the
    errors)."""
    return [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), label + ": argument has no value")),
        ),
        e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("rk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), label + ": argument must be " + shape)),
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
    ]


def _name_of(e, prefix):
    """Host statement binding `name` to `prefix` and the identifier of the constant string `namecv`."""
    return e.let(
        "name",
        e.cat(
            e.s(prefix),
            ident_of(
                e,
                bim(
                    e,
                    e.mb.eval_aspect_string_const(),
                    "get",
                    lookup_v(e, xx(e), cve_type(e, e.v("namecv")), e.mb.eval_aspect_string_const()),
                    cve_value(e, e.v("namecv")),
                ),
            ),
        ),
    )


def _parser_const_fn(e, x, tg):
    _places_type(e, x)
    label = "json.parser"
    parts = [
        *_arg_fields(e, label, "{name, read, ctx}"),
        # The reader is called from the next dependency, so it must be a constant callable (a dependency, a function
        # or an import): a lowering wrapper.
        *_callback_fields(e, label, "read"),
        _name_of(e, "json_parser_"),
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
                        e.rec(p("kind", e.s(kind)), *[p(f, e.v(f)) for f in EVENT_BASE]),
                    ),
                ),
            )
        )
    # The parser: a record owning the reader's argument and the two byte vecs, with the registers.
    parts.append(e.let("bytes_type", e.lower(e.v("bytes_type"))))
    parts += _record_of(
        e,
        label,
        "prec",
        [("ctx", e.v("ctx_t")), ("data", e.v("bytes_type")), ("stack", e.v("bytes_type"))]
        + [(name, e.v("i32")) for name in json.REGISTERS],
    )
    for name in ["bytes_mut", "u8"]:
        parts.append(e.let(name, e.lower(e.v(name))))
    parts.append(
        e.let(
            "buf",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jbuf"), "new")),
                    e.rec(p("bm", e.v("bytes_mut")), p("i32", e.v("i32")), p("u8", e.v("u8"))),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    parts.append(
        e.let(
            "places",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("jpt"), "new")),
                    e.rec(p("rm", e.v("prec_mut")), p("bm", e.v("bytes_mut")), p("buf", e.v("buf"))),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    parts.append(e.let("new_t", _fn_t(e, [e.v("ctx_t")], e.v("prec_type"), 1)))
    parts.append(e.let("next_t", _fn_t(e, [e.v("prec_mut")], e.v("event_t"), 1)))
    _dep(e, parts, "name", "new", e.v("new_t"), ["ctx"], _parser_new_body(e))
    _dep(e, parts, "name", "next", e.v("next_t"), ["p"], _parser_next_body(e))
    parts.append(
        tm.const_result(
            e,
            *[(f, e.v("prec_" + f)) for f in ["type", "ref", "mut"]],
            ("new", e.v("new")),
            ("next", e.v("next")),
            (
                "event",
                [("type", e.v("event_t"))] + [(kind, e.v("ev_" + kind)) for kind in EVENTS],
            ),
        )
    )
    const_fn(
        e,
        x,
        "parser_b",
        label,
        body(e, *parts),
        result=owner_result(
            ("new", "wrapper"),
            ("next", "wrapper"),
            (
                "event",
                ("rec", [("type", "type")] + [(kind, "wrapper") for kind in EVENTS]),
            ),
        ),
        arg=("rec", [("name", "str"), ("read", "wrapper"), ("ctx", "type")]),
    )


# ---- the writer ----


def _writer_piece_body(e, piece):
    d = BODY_MOD
    if piece == "clear":
        return e.mb.set(e.fld(e.v("w"), "pending"), e.mb.as_(e.n(0), up(e, e.v("i32"), d)))
    ops = [
        p("write", up(e, e.v("write"), BODY_HOST)),
        p("w", e.v("w")),
    ]
    params = WRITER_PIECES[piece]
    if piece != "bool" and params:
        ops.append(p("int", up(e, e.v("i32"), d)))
    if params == ["s"]:
        ops.append(p("size", up(e, e.v("usize"), d)))
    if params == ["v"]:
        ops.append(p("value", e.v("v")))
    if params != ["s"]:
        return e.call(up(e, e.fld(e.v("json"), "write_" + piece), d), e.rec(*ops))
    # The view is bound first: json.atz splices `s` wherever it touches the bytes, so it must carry no code.
    ops.append(p("s", e.v("sv")))
    call = e.call(up(e, e.fld(e.v("json"), "write_" + piece), d), e.rec(*ops))
    return e.seq(
        e.let(
            "sv",
            e.mb.as_(
                e.mb.as_(e.tup(e.fld(e.v("s"), "data"), e.fld(e.v("s"), "len")), up(e, e.v("pt2"), d)),
                up(e, e.v("view"), BODY_HOST),
            ),
        ),
        call,
    )


def _writer_new_body(e):
    """The writer record over the sink's argument `ctx` (moved in), no comma due."""
    return e.seq(
        e.ret(
            e.call(
                up(e, e.v("wrec_new"), BODY_HOST),
                e.rec(p("ctx", e.v("ctx")), p("pending", e.mb.as_(e.n(0), up(e, e.v("i32"), BODY_MOD)))),
            )
        )
    )


def _writer_const_fn(e, x, tg):
    label = "json.writer"
    parts = [
        *_arg_fields(e, label, "{name, write, ctx}"),
        *_callback_fields(e, label, "write"),
        _name_of(e, "json_writer_"),
    ]
    for name in ["pv", "pu8", "i32", "bool", "void", "pt2", "slice_t"]:
        parts.append(e.let(name, e.lower(e.v(name))))
    # The writer: a record owning the sink's argument, with the comma state.
    parts += _record_of(e, label, "wrec", [("ctx", e.v("ctx_t")), ("pending", e.v("i32"))])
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
    piece_t = {
        0: [],
        "v": [e.v("i32")],
        "b": [e.v("bool")],
        "s": [e.v("slice_t")],
    }
    _dep(e, parts, "name", "new", _fn_t(e, [e.v("ctx_t")], e.v("wrec_type"), 1), ["ctx"], _writer_new_body(e))
    # the sink's argument back out of the writer, consuming it (record-llvm.atz's `take`)
    _dep(
        e,
        parts,
        "name",
        "into",
        _fn_t(e, [e.v("wrec_type")], e.v("ctx_t"), 1),
        ["w"],
        e.seq(e.ret(e.call(up(e, e.v("wrec_take"), BODY_HOST), e.tup(e.v("w"), e.s("ctx"))))),
    )
    for piece in WRITER_METHODS:
        params = WRITER_PIECES.get(piece, [])
        kind = "b" if piece == "bool" else (params[0] if params else 0)
        _dep(
            e,
            parts,
            "name",
            piece,
            _fn_t(e, [e.v("wrec_mut")] + piece_t[kind], e.v("void"), 1),
            ["w"] + params,
            _writer_piece_body(e, piece),
        )
    parts.append(
        tm.const_result(
            e,
            *[(f, e.v("wrec_" + f)) for f in ["type", "ref", "mut"]],
            ("new", e.v("new")),
            ("into", e.v("into")),
            *[(m, e.v(m)) for m in WRITER_METHODS],
        )
    )
    const_fn(
        e,
        x,
        "writer_b",
        label,
        body(e, *parts),
        result=owner_result(("new", "wrapper"), ("into", "wrapper"), *[(m, "wrapper") for m in WRITER_METHODS]),
        arg=("rec", [("name", "str"), ("write", "wrapper"), ("ctx", "type")]),
    )


# ---- a parser over a byte vec and a writer into one ----


# What the inner module (the definitions) yields to the outer one.
INNER_EXPORTS = [
    "lib",
    "lifetimes",
    "parser",
    "writer",
    "read_t",
    "write_t",
    "usize",
    "bytes_type",
    "bytes_ref",
    "src_type",
    "src_new",
    "json_slice_reader_read",
    "json_vec_writer_write",
]


def _readers(e, x):
    """The slice reader's state (a record) and the slice reader and vec sink dependencies (their bodies see the
    module one up)."""
    d = 1

    def dep(name, fn_t, params, fbody):
        lib_func_dep(e, x, "lib", name, params, e.v(fn_t), fbody)

    # the slice reader's state: the bytes' pointer, their length and the position read up to
    x.append(
        e.let(
            "src",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(p("fields", e.rec(p("data", e.v("pu8")), p("len", e.v("usize")), p("pos", e.v("usize"))))),
            ),
        )
    )
    for f in ["type", "mut", "new"]:
        x.append(e.let("src_" + f, e.fld(e.v("src"), f)))
    x.append(e.let("sr_read_t", _fn_t(e, [e.v("src_mut")], e.v("i32"), 0)))
    x.append(e.let("vw_write_t", _fn_t(e, [e.v("bytes_mut"), e.v("i32")], e.v("void"), 0)))
    dep(
        "json_slice_reader_read",
        "sr_read_t",
        ["r"],
        e.seq(
            e.let("b", e.mb.as_(e.n(-1), up(e, e.v("i32"), d))),
            e.if_only(
                e.mb.operator_lt(e.fld(e.v("r"), "pos"), e.fld(e.v("r"), "len")),
                e.seq(
                    e.mb.set(
                        e.v("b"),
                        e.mb.as_(
                            tm.ptr_at(e, e.fld(e.v("r"), "data"), e.fld(e.v("r"), "pos")),
                            up(e, e.v("i32"), d),
                        ),
                    ),
                    e.mb.set(e.fld(e.v("r"), "pos"), e.mb.operator_add(e.fld(e.v("r"), "pos"), e.n(1))),
                ),
            ),
            e.ret(e.v("b")),
        ),
    )
    dep(
        "json_vec_writer_write",
        "vw_write_t",
        ["v", "b"],
        e.call(e.fld(e.v("v"), "push"), e.call(e.fld(e.v("b"), "wrap"), up(e, e.v("u8"), d))),
    )


def _over_bytes(e, x):
    """In the outer module (the inner one's exports bound): the parser over the slice reader with its lifetime function
    over a byte vec's shared borrow, and the writer into a byte vec."""
    x.append(
        e.let(
            "bp",
            e.call(
                e.v("parser"),
                e.rec(p("name", e.s("bytes")), p("read", e.v("json_slice_reader_read")), p("ctx", e.v("src_type"))),
            ),
        )
    )
    for f in ["type", "new"]:
        x.append(e.let("bp_" + f, e.fld(e.v("bp"), f)))
    # the parser over a byte vec's shared borrow: the result holds the loan, so the vec outlives the parser and stays
    # unchanged while it reads
    x.extend(
        lifetime_func_deps(
            e,
            e.v("lib"),
            e.v("lifetimes"),
            "json_bytes_parser_of",
            ["text"],
            ["bytes_ref"],
            "bp_type",
            e.seq(
                e.ret(
                    e.call(
                        e.lower(e.v("bp_new")),
                        e.call(
                            e.lower(e.v("src_new")),
                            e.rec(
                                p("data", e.fld(e.call(e.fld(e.v("text"), "slice"), e.tup()), "data")),
                                p("len", e.fld(e.v("text"), "len")),
                                p("pos", e.mb.as_(e.n(0), e.lower(e.v("usize")))),
                            ),
                        ),
                    )
                )
            ),
        )
    )
    x.append(
        e.let(
            "bytes_parser",
            e.rec(
                *[p(f, e.fld(e.v("bp"), f)) for f in ["type", "ref", "mut", "next", "event"]],
                p("new", e.v("json_bytes_parser_of")),
            ),
        )
    )
    x.append(
        e.let(
            "vec_writer",
            e.call(
                e.v("writer"),
                e.rec(p("name", e.s("vec")), p("write", e.v("json_vec_writer_write")), p("ctx", e.v("bytes_type"))),
            ),
        )
    )


def module(e):
    tg = _Target()
    x = []
    tg.imports(e, x)
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("json", e.import_local("json", json.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    for prim in ["i32", "usize", "u8", "void", "unit"]:
        x.append(e.let(prim, e.fld(e.v("lib"), prim)))
    x.append(e.let("bool", e.fld(e.v("lib"), "i1")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pu8", e.call(e.fld(e.v("lib"), "ptr"), e.v("u8"))))
    x.append(e.let("ptr_cast", e.fld(e.v("lib"), "ptr_cast")))
    x.append(
        e.let(
            "pt",
            e.call(
                e.fld(e.v("lib"), "tuple"),
                e.tup(e.v("i32"), e.v("pu8"), e.v("usize"), e.v("i32")),
            ),
        )
    )
    x.append(e.let("pt2", e.call(e.fld(e.v("lib"), "tuple"), e.tup(e.v("pu8"), e.v("usize")))))
    x.append(e.let("read_t", _fn_t(e, [e.v("pv")], e.v("i32"), 0)))
    x.append(e.let("write_t", _fn_t(e, [e.v("pv"), e.v("i32")], e.v("void"), 0)))
    x.append(e.let("bytes", e.call(e.fld(e.v("vec"), "type"), e.v("u8"))))
    for f in ["type", "ref", "mut", "new"]:
        x.append(e.let("bytes_" + f, e.fld(e.v("bytes"), f)))
    x.append(e.let("slice_r", e.call(e.fld(e.v("slice"), "type"), e.v("u8"))))
    x.append(e.let("slice_t", e.fld(e.v("slice_r"), "type")))
    x.append(e.let("slice_of", e.fld(e.v("slice_r"), "of")))
    _event_objs(e, x, tg)
    _buffer_types(e, x)
    _parser_const_fn(e, x, tg)
    _writer_const_fn(e, x, tg)
    x.append(e.finish(e.v("d")))
    _readers(e, x)
    x.append(e.let("parser", e.fld(e.v("parser_b"), "func")))
    x.append(e.let("writer", e.fld(e.v("writer_b"), "func")))
    x.append(e.ret(e.rec(*[p(n, e.v(n)) for n in INNER_EXPORTS])))
    # The const functions are called on the module's own readers and sinks one stage later, as an importer would.
    x2 = [e.let("k1", e.lower(e.mb.seq(x)))]
    for n in INNER_EXPORTS:
        x2.append(e.let(n, e.fld(e.v("k1"), n)))
    _over_bytes(e, x2)
    # every dependency the module's own parsers and writers made compiles (llvm.atz's `deps_check`)
    x2.append(e.call(e.fld(e.v("lib"), "deps_check"), e.tup()))
    x2.append(
        e.ret(e.rec(*[p(n, e.v(n)) for n in ["parser", "writer", "read_t", "write_t", "bytes_parser", "vec_writer"]]))
    )
    return x2
