"""aargvark-wasm.atz / aargvark-llvm.atz: aargvark.atz's layers for the native targets (wat-2.0.atz with WASI, and
llvm-ir-22.atz with libc), one module per target from this builder: the spec's types laid out as the target's owned
values, and target functions parsing a command line, splitting a typed line (aargvark-line.atz), rendering results
as text (aargvark-text.atz), and the program's entry point.

`build({spec})` (a host function over a finished spec) yields `{layout, parser, parse, line, help, error, complete,
debug, debug_line, main}`, as aargvark-js.atz's does:
- `layout`: the spec's types (types.py) as the target's: a string is an owned byte vec (vec-<target>.atz's `vec(u8)`,
  UTF-8), a list an owned vec of its elements, a map an owned vec of `{key, value}` records (keys compared by value,
  in insertion order), an option option-<target>.atz's, a struct the target's record (`lib.record`, its fields by
  name), a union union-<target>.atz's (a variant without a payload carries the unit), an enum enum-<target>.atz's, a
  bool `i1`, ints of 8, 32 and 64 bits the target's ints by signedness (16 bits are stored as 32: the parse checks
  the range), floats `f32`/`f64`; `layout.type(decl)`, `layout.type_of(vt)` and `layout.ctor(member)` (a variant's
  constructor, a function value) give them;
- `parser`: aargvark.atz's parser over this layer (the parse state is a target record);
- `parse`: `(tokens, mode) -> aargvark_result`, the tokens an owned list of strings (moved in);
- `line`: `(text, cursor) -> aargvark_line_result` over a string;
- `help`, `error`, `complete`, `debug`, `debug_line`: aargvark-text.atz's renderings, each yielding a string;
- `main`: `() -> <root struct>`, the program's entry point, the Rust crate's `vark()` (WASI: `args_get`, `environ_get`,
  `fd_write`, `proc_exit`, a terminal by `fd_fdstat_get`; libc: `main`'s arguments, `getenv`, `write`, `exit`,
  `isatty`).

The ops: a string's bytes are read through its `slice()` (slice-<target>.atz), compared, searched and split byte by
byte, and every string an op yields is a new owned vec (literals are copied out of a constant, `cstr_dep`); list and
map elements are read in place as shared borrows (lifetimes.atz's `ref`); integers are parsed digit by digit in 64
bits and range-checked by the declared width, and written the same way; floats are parsed and written by text-wasm
(wasm, a JSON number's grammar: leading zeros dropped first) or libc's `strtod` and `snprintf` (llvm); `take` moves
a string, list or map out of its binding (`.move()`); options, unions and records move by default.
"""

from ..eco_mb import p
from ..model.gen import int_width_chain, map_lookup
from ..target_mb import (
    Fail,
    a,
    as_object,
    or_b,
    body,
    conv,
    cve_type,
    cve_value,
    has_b,
    const_arg,
    const_eval_in,
    const_fn,
    const_result,
    errs_t,
    graft,
    loc,
    loc_t,
    macro_fields,
    macro_result,
    ret_m,
    set_func,
    t,
    ty,
    unwrap_cve_m,
    unwrap_m,
    unwrap_or,
    up,
    xx,
    xx_t,
)
from ..model import model_json
from . import aargvark, aargvark_line, aargvark_text, parser
from .syntax import panic

WASM = "wasm"
LLVM = "llvm"
FILES = {WASM: "aargvark-wasm.atz", LLVM: "aargvark-llvm.atz"}
LIBS = {
    WASM: {"lib": "wat-2.0.atz", "suffix": "wasm"},
    LLVM: {"lib": "llvm-ir-22.atz", "suffix": "llvm"},
}
PRIMS = ["i1", "i8", "i32", "i64", "u8", "u32", "u64", "f32", "f64", "void"]
# The stored int prim by (signed, bits): 16-bit ints are stored as 32 (no 16-bit ints on wat).
INT_PRIMS = {
    (True, 8): "i8",
    (True, 16): "i32",
    (True, 32): "i32",
    (True, 64): "i64",
    (False, 8): "u8",
    (False, 16): "u32",
    (False, 32): "u32",
    (False, 64): "u64",
}

# A snippet in an op's body sits this deep below the module.
SNIPPET = 2


def _up(e, expr):
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def _m(e, name):
    """A module binding from an op's snippet."""
    return _up(e, e.v(name))


def _ml(e, name):
    """A module binding from an op's (or a host function's) body."""
    return e.lower(e.v(name))


def _lo(e, name):
    """A host binding of an op's body, lowered into its snippet."""
    return e.lower(e.v(name))


def _code(e, expr):
    return parser._ret_code(e, parser.staged_in(e, expr))


def _i32(e, n):
    return e.mb.as_(e.n(n), _m(e, "t_i32"))


def _call(e, f, *args):
    return e.call(f, args[0] if len(args) == 1 else e.tup(*args))


def _meth(e, v, name, *args):
    return e.call(e.fld(v, name), e.tup() if not args else (args[0] if len(args) == 1 else e.tup(*args)))


def _stmt(e, expr):
    return e.seq(expr, e.seq())


# --- module-level bindings ---


def _imports(e, top, kind):
    suffix = LIBS[kind]["suffix"]
    top.append(e.let("lib", e.import_local("lib", LIBS[kind]["lib"])))
    for name, file in [
        ("vec", "vec-" + suffix + ".atz"),
        ("option", "option-" + suffix + ".atz"),
        ("union", "union-" + suffix + ".atz"),
        ("enum", "enum-" + suffix + ".atz"),
        ("slice", "slice-" + suffix + ".atz"),
        ("lifetimes", "lifetimes.atz"),
        ("destructor", "destructor.atz"),
    ]:
        top.append(e.let(name, e.import_local(name, file)))
    top.append(e.let("owned_m", e.fld(e.v("destructor"), "owned_m")))
    top.append(e.let("ag", e.import_local("ag", aargvark.FILE)))
    top.append(e.let("al", e.import_local("al", aargvark_line.FILE)))
    top.append(e.let("atx", e.import_local("atx", aargvark_text.FILE)))
    for prim in PRIMS:
        top.append(e.let("t_" + prim, e.fld(e.v("lib"), prim)))
    top.append(e.let("t_unit", e.fld(e.v("lib"), "unit")))
    top.append(e.let("t_pu8", e.call(e.fld(e.v("lib"), "ptr"), e.v("t_u8"))))
    top.append(e.let("t_ppu8", e.call(e.fld(e.v("lib"), "ptr"), e.v("t_pu8"))))
    top.append(e.let("t_pi32", e.call(e.fld(e.v("lib"), "ptr"), e.v("t_i32"))))
    top.append(e.let("t_pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("t_void"))))
    for name in ["trap", "ptr_to_int", "int_to_ptr"] + ([] if kind == WASM else ["ptr_cast", "num_cast"]):
        top.append(e.let(name, e.fld(e.v("lib"), name)))
    if kind == WASM:
        # text-wasm's buffer and slice types are the strings' (its number texts write into them)
        top.append(e.let("text", e.import_local("text", "text-wasm.atz")))
        for bind, name in [
            ("bytes_type", "bytes_t"),
            *[(n, n) for n in ["bytes_own", "bytes_new", "bytes_mut", "str_t", "str_of", "f64_parse", "f64_text"]],
        ]:
            top.append(e.let(bind, e.fld(e.v("text"), name)))
    else:
        top.append(e.let("bytes_r", e.call(e.fld(e.v("vec"), "type"), e.v("t_u8"))))
        for f in ["type", "own", "new", "mut"]:
            top.append(e.let("bytes_" + f, e.fld(e.v("bytes_r"), f)))
        top.append(e.let("str_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
        top.append(e.let("str_t", e.fld(e.v("str_r"), "type")))
        top.append(e.let("str_of", e.fld(e.v("str_r"), "of")))
        top.append(e.let("c", e.import_local("c", "libc-2.42.atz")))
        for name in ["strtod", "snprintf", "write", "isatty", "getenv", "exit"]:
            top.append(e.let("c_" + name, e.fld(e.v("c"), name)))


# --- the layout ---

# The container parts the layout makes per value type (by its text): a vec's, an option's (the constructors as the
# values the factories yield).
VEC_PARTS = [("type", "eval_type"), ("own", "eval_type"), ("new", "eval_value"), ("elem", "eval_type")]
OPT_PARTS = [("type", "eval_type"), ("some", "eval_value"), ("none", "eval_value")]


def _ctx_t(e, name, type_):
    """The argument of a layout method making types: the caller's context and `name`."""
    return e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p(name, type_))


def _ctx(e, name, value):
    """A layout method's argument from a body whose `arg` carries `xx` and `loc` (a const function's, a method's)."""
    return e.rec(p("xx", xx(e)), p("loc", loc(e)), p(name, value))


def _fail_m(e, type_):
    """The `fail` of a layout method yielding an eresult of `type_`."""
    return Fail(
        lambda msg: ret_m(e, e.eresult_err(type_, loc(e), e.s(msg) if isinstance(msg, str) else msg)),
        lambda errs: ret_m(e, e.eresult_errs(type_, errs)),
        True,
    )


LABEL = "aargvark native layout"


def _layout(e, top):
    """The layout object: the target type of each declared type by id (made on demand, in dependency order, so a
    record's field types exist first), each variant's (and enum choice's) constructor by its member's id, and the vec
    and option parts made so far by the value type's text. The methods making types take the caller's context
    (`{xx, loc, ...}`: the factories run in it) and yield eresults; `laid`, `ctor` and `moves` read what is made."""
    ag = lambda *path: e.fld(e.v("ag"), *path)
    for name, parts in [("vecparts", VEC_PARTS), ("optparts", OPT_PARTS)]:
        top.append(e.let(name + "_r", e.call_m(e.v("d"), "record", e.s("aargvark native " + name))))
        top.append(e.call_m(e.v(name + "_r"), "impl", e.rec(*[p(n, getattr(e.mb, k)()) for n, k in parts])))
    vecparts_t = e.fld(e.v("vecparts_r"), "type")
    optparts_t = e.fld(e.v("optparts_r"), "type")
    # the same in the methods' bodies
    vecparts_l, optparts_l = e.lower(vecparts_t), e.lower(optparts_t)
    top.append(e.let("layout", e.def_object(e.v("d"), LABEL)))
    type_map = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    wrapper_map = e.map_type(e.mb.types_constkey(), e.mb.types_lower_empty())
    top.append(
        e.object_impl(
            e.v("layout"),
            e.rec(
                p("types", type_map),
                p("ctors", wrapper_map),
                p("vecs", e.map_type(e.mb.types_constkey(), vecparts_t)),
                p("opts", e.map_type(e.mb.types_constkey(), optparts_t)),
                p("refs", type_map),
            ),
        )
    )
    inner = lambda name: e.fld(e.v("inner"), name)
    outer = e.v("outer")

    def m(name, arg_t, ret, body_):
        parser.method(e, top, "layout", name, arg_t, ret, body_)

    key = lambda x: e.mb.as_(x, e.mb.types_constkey())
    tyv = ty(e)
    er = lambda t_: e.call(e.mb.types_eresult(), t_)
    m("types_map", e.tup(), type_map, e.seq(e.ret(inner("types"))))
    m(
        "laid",
        ag("decl", "type"),
        tyv,
        map_lookup(e, inner("types"), e.call_m0(e.v("arg"), "id"), panic(e, e.s("the type is not laid out yet"))),
    )
    m(
        "laid_vec",
        ag("vt", "type"),
        vecparts_t,
        map_lookup(
            e,
            inner("vecs"),
            e.call(e.lower(ag("vt_text")), e.v("arg")),
            panic(e, e.s("the vec is not laid out yet: "), e.call(e.lower(ag("vt_text")), e.v("arg"))),
        ),
    )
    m(
        "ctor",
        ag("member", "type"),
        e.mb.types_lower_empty(),
        map_lookup(e, inner("ctors"), e.call_m0(e.v("arg"), "id"), panic(e, e.s("the variant is not of this layout"))),
    )

    # --- `type{xx, loc, decl}`: a declared type's target type, made the first time it is asked for ---
    fail = _fail_m(e, tyv)
    u = lambda res: unwrap_m(e, res, tyv)
    type_of = lambda vt_: u(e.call_m(outer, "type_of", _ctx(e, "vt", vt_)))
    d_ = e.v("__d")
    members = e.call_m0(d_, "members")
    struct_type = [
        e.let("__fs", e.map_new(e.mb.types_constkey(), tyv)),
        e.foreach(
            members,
            "__f",
            e.seq(
                e.let("__ft", type_of(e.call_m0(e.v("__f"), "type"))),
                e.call_m(e.v("__fs"), "put", e.tup(key(e.call_m0(e.v("__f"), "name")), e.v("__ft"))),
            ),
        ),
        e.let("__ty", e.call(e.lower(e.fld(e.v("lib"), "h_record")), e.v("__fs"))),
    ]
    # the members' names as a constant tuple (the argument of `union.declare` and `enum.type`)
    names = [
        e.let("__cells", e.list_new(e.mb.types_expr())),
        e.foreach(members, "__f", e.push(e.v("__cells"), e.stage(e.lower(e.call_m0(e.v("__f"), "name"))))),
        e.let(
            "__ncv",
            u(
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.call(e.eval_builtin("expr_tuple"), e.rec(p("loc", loc(e)), p("elements", e.v("__cells")))),
                )
            ),
        ),
    ]
    ctors_of = lambda make: e.foreach(
        members,
        "__f",
        e.call_m(
            inner("ctors"),
            "put",
            e.tup(key(e.call_m0(e.v("__f"), "id")), e.call_m(make, "get", key(e.call_m0(e.v("__f"), "name")))),
        ),
    )
    union_type = [
        *names,
        e.let("__ents", e.list_new(e.mb.builtin("types", "expr_record_entry"))),
        e.foreach(
            members,
            "__f",
            e.seq(
                e.let(
                    "__pt",
                    e.match_of(
                        e.call_m0(e.v("__f"), "payload"),
                        "__pl",
                        None,
                        p("some", type_of(e.v("__pl"))),
                        p("none", e.mb.as_(e.lower(e.v("t_unit")), tyv)),
                    ),
                ),
                e.push(
                    e.v("__ents"),
                    e.call(
                        e.eval_builtin("expr_record_entry"),
                        e.rec(
                            p("key", e.stage(e.lower(e.call_m0(e.v("__f"), "name")))),
                            p("value", e.stage(e.lower(e.v("__pt")))),
                        ),
                    ),
                ),
            ),
        ),
        e.let("ud_cv", u(macro_result(e, e.fld(e.v("union"), "declare"), graft(e, e.v("__ncv"))))),
        *macro_fields(e, LABEL, "ud", ["raw"], fail=fail),
        e.let(
            "__pcv",
            u(
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.call(e.eval_builtin("expr_record"), e.rec(p("loc", loc(e)), p("entries", e.v("__ents")))),
                )
            ),
        ),
        e.let(
            "ui_cv",
            u(
                macro_result(
                    e,
                    e.fld(e.v("union"), "impl"),
                    e.rec(p("union", e.lower(e.v("ud_raw"))), p("payloads", graft(e, e.v("__pcv")))),
                )
            ),
        ),
        *macro_fields(e, LABEL, "ui", ["type"], fail=fail),
        *const_arg(
            e,
            LABEL,
            unwrap_or(e, e.call_m(e.v("ui_f"), "get", e.s("make")), fail),
            ("keyed", "wrapper"),
            "ui_make",
            fail=fail,
        ),
        ctors_of(e.v("ui_make")),
        e.let("__ty", e.v("ui_type")),
    ]
    enum_type = [
        *names,
        e.let("en_cv", u(macro_result(e, e.fld(e.v("enum"), "type"), graft(e, e.v("__ncv"))))),
        *macro_fields(e, LABEL, "en", ["type"], fail=fail),
        *const_arg(
            e,
            LABEL,
            unwrap_or(e, e.call_m(e.v("en_f"), "get", e.s("make")), fail),
            ("keyed", "wrapper"),
            "en_make",
            fail=fail,
        ),
        ctors_of(e.v("en_make")),
        e.let("__ty", e.v("en_type")),
    ]
    put_ret = e.seq(
        e.call_m(inner("types"), "put", e.tup(key(e.call_m0(d_, "id")), e.v("__ty"))),
        ret_m(e, e.eresult_ok(tyv, e.v("__ty"))),
    )
    m(
        "type",
        _ctx_t(e, "decl", ag("decl", "type")),
        er(tyv),
        body(
            e,
            e.let("__d", e.fld(e.v("arg"), "decl")),
            e.let("__k", key(e.call_m0(d_, "id"))),
            e.if_only(
                e.call_m(inner("types"), "has", e.v("__k")),
                ret_m(e, e.eresult_ok(tyv, e.call_m(inner("types"), "get", e.v("__k")))),
            ),
            e.match_of(
                e.call_m0(d_, "kind"),
                "__dk",
                None,
                p("struct", e.seq(*struct_type, put_ret)),
                p("union", e.seq(*union_type, put_ret)),
                p("enum", e.seq(*enum_type, put_ret)),
            ),
        ),
    )

    # --- `type_of{xx, loc, vt}`: a value type's target type ---
    vt_ = e.v("__v")
    view = e.call_m0(vt_, "view")
    prim = lambda name: e.mb.as_(e.lower(e.v("t_" + name)), tyv)
    int_chain = panic(e, e.s("no int of that width"))
    for (signed, bits), name in sorted(INT_PRIMS.items()):
        cond = e.if_else(
            e.eq(e.fld(e.v("__r"), "bits"), e.int_of(bits)),
            e.fld(e.v("__r"), "signed") if signed else e.not_(e.fld(e.v("__r"), "signed")),
            e.mb.as_(e.b(False), e.mb.types_bool()),
        )
        int_chain = e.if_else(cond, prim(name), int_chain)
    m(
        "type_of",
        _ctx_t(e, "vt", ag("vt", "type")),
        er(tyv),
        body(
            e,
            e.let("__v", e.fld(e.v("arg"), "vt")),
            ret_m(
                e,
                e.eresult_ok(
                    tyv,
                    e.match_of(
                        view,
                        "__r",
                        None,
                        p("bool", prim("i1")),
                        p("string", e.mb.as_(e.lower(e.v("bytes_type")), tyv)),
                        p("int", int_chain),
                        p("float", e.if_else(e.eq(e.fld(e.v("__r"), "bits"), e.int_of(32)), prim("f32"), prim("f64"))),
                        p("list", e.fld(u(e.call_m(outer, "vec", _ctx(e, "vt", vt_))), "type")),
                        p("map", e.fld(u(e.call_m(outer, "vec", _ctx(e, "vt", vt_))), "type")),
                        p("option", e.fld(u(e.call_m(outer, "opt", _ctx(e, "vt", vt_))), "type")),
                        p("named", u(e.call_m(outer, "type", _ctx(e, "decl", e.fld(e.v("__r"), "decl"))))),
                    ),
                ),
            ),
        ),
    )
    text = e.call(e.lower(ag("vt_text")), vt_)

    # --- `vec{xx, loc, vt}`: a list's or map's vec (a map's elements are `{key, value}` records) ---
    vfail = _fail_m(e, vecparts_l)
    vu = lambda res: unwrap_m(e, res, vecparts_l)
    vtype_of = lambda x: vu(e.call_m(outer, "type_of", _ctx(e, "vt", x)))
    elem_of = e.match_of(
        view,
        "__r",
        panic(e, e.s("not a list or a map: "), e.v("__text")),
        p("list", vtype_of(e.fld(e.v("__r"), "elem"))),
        p(
            "map",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_record")),
                e.map_new(
                    e.mb.types_constkey(),
                    tyv,
                    p("key", vtype_of(e.fld(e.v("__r"), "key"))),
                    p("value", vtype_of(e.fld(e.v("__r"), "value"))),
                ),
            ),
        ),
    )
    m(
        "vec",
        _ctx_t(e, "vt", ag("vt", "type")),
        er(vecparts_t),
        body(
            e,
            e.let("__v", e.fld(e.v("arg"), "vt")),
            e.let("__text", text),
            e.let("__k", key(e.v("__text"))),
            e.if_only(
                e.call_m(inner("vecs"), "has", e.v("__k")),
                ret_m(e, e.eresult_ok(vecparts_l, e.call_m(inner("vecs"), "get", e.v("__k")))),
            ),
            e.let("__el", elem_of),
            e.let("vr_cv", vu(macro_result(e, e.fld(e.v("vec"), "type"), e.lower(e.v("__el"))))),
            *macro_fields(e, LABEL, "vr", ["type", "own"], fail=vfail),
            *const_arg(
                e, LABEL, unwrap_or(e, e.call_m(e.v("vr_f"), "get", e.s("new")), vfail), "wrapper", "vr_new", fail=vfail
            ),
            e.let(
                "__vp",
                e.mb.as_(
                    e.rec(
                        p("type", e.v("vr_type")),
                        p("own", e.v("vr_own")),
                        p("new", e.v("vr_new")),
                        p("elem", e.v("__el")),
                    ),
                    vecparts_l,
                ),
            ),
            e.call_m(inner("vecs"), "put", e.tup(e.v("__k"), e.v("__vp"))),
            ret_m(e, e.eresult_ok(vecparts_l, e.v("__vp"))),
        ),
    )

    # --- `ref_of{xx, loc, vt}`: the shared borrow type of a value type's target type (lifetimes.atz's `ref`), one
    # per value type ---
    m(
        "ref_of",
        _ctx_t(e, "vt", ag("vt", "type")),
        er(tyv),
        body(
            e,
            e.let("__v", e.fld(e.v("arg"), "vt")),
            e.let("__k", key(text)),
            e.if_only(
                e.call_m(inner("refs"), "has", e.v("__k")),
                ret_m(e, e.eresult_ok(tyv, e.call_m(inner("refs"), "get", e.v("__k")))),
            ),
            e.let("__rt", u(e.call_m(outer, "type_of", _ctx(e, "vt", vt_)))),
            e.let(
                "__rf",
                e.call(
                    e.lower(e.fld(e.v("lifetimes"), "ref")),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("__rt"))),
                ),
            ),
            e.call_m(inner("refs"), "put", e.tup(e.v("__k"), e.v("__rf"))),
            ret_m(e, e.eresult_ok(tyv, e.v("__rf"))),
        ),
    )

    # --- `opt{xx, loc, vt}`: an option's parts ---
    ofail = _fail_m(e, optparts_l)
    ou = lambda res: unwrap_m(e, res, optparts_l)
    m(
        "opt",
        _ctx_t(e, "vt", ag("vt", "type")),
        er(optparts_t),
        body(
            e,
            e.let("__v", e.fld(e.v("arg"), "vt")),
            e.let("__text", text),
            e.let("__k", key(e.v("__text"))),
            e.if_only(
                e.call_m(inner("opts"), "has", e.v("__k")),
                ret_m(e, e.eresult_ok(optparts_l, e.call_m(inner("opts"), "get", e.v("__k")))),
            ),
            e.let(
                "__el",
                e.match_of(
                    view,
                    "__r",
                    panic(e, e.s("not an option: "), e.v("__text")),
                    p("option", ou(e.call_m(outer, "type_of", _ctx(e, "vt", e.fld(e.v("__r"), "elem"))))),
                ),
            ),
            e.let("or_cv", ou(macro_result(e, e.fld(e.v("option"), "type"), e.lower(e.v("__el"))))),
            *macro_fields(e, LABEL, "or", ["type"], fail=ofail),
            # the constructors as the values the factory yields (a lowering wrapper over an owned element, a function
            # value over a plain one: lowered into a body, either is the function there)
            *[
                e.let("or_" + k, cve_value(e, unwrap_or(e, e.call_m(e.v("or_f"), "get", e.s(k)), ofail)))
                for k in ["some", "none"]
            ],
            e.let(
                "__op",
                e.mb.as_(
                    e.rec(p("type", e.v("or_type")), p("some", e.v("or_some")), p("none", e.v("or_none"))),
                    optparts_l,
                ),
            ),
            e.call_m(inner("opts"), "put", e.tup(e.v("__k"), e.v("__op"))),
            ret_m(e, e.eresult_ok(optparts_l, e.v("__op"))),
        ),
    )


def _layout_fn(e, top, kind):
    """`layout{spec}`: a const function making the spec's layout in its caller's context (every declared type, the
    tokens' list and the parse state's record); `build`, host code, calls it with its runtime spec (`const_fn`'s
    runtime arguments), its errors thrown to the module's top level."""
    label = "aargvark_" + LIBS[kind]["suffix"] + ".layout"
    arg_spec = ("rec", [("spec", ("obj", e.lower(e.fld(e.v("ag"), "spec", "type"))))])
    result_spec = ("rec", [("layout", ("obj", up(e, t(e, "layout"), 2))), ("tokens", "type"), ("state", "type")])
    lay, sp = e.v("__lay"), e.fld(e.v("__a"), "spec")
    vt = lambda tag, *args_: e.call(up(e, e.fld(e.v("ag"), "vt", tag), 1), args_[0] if args_ else e.tup())
    tyu = lambda res: unwrap_cve_m(e, res)
    top.append(e.let("dl", e.define()))
    const_fn(
        e,
        top,
        "layout_b",
        label,
        body(
            e,
            *const_arg(e, label, a(e, "argument"), arg_spec, "__a"),
            e.let(
                "__lay",
                e.call(
                    e.lower(e.fld(e.v("layout"), "new")),
                    e.rec(
                        p("types", e.map_new(e.mb.types_constkey(), ty(e))),
                        p("ctors", e.map_new(e.mb.types_constkey(), e.mb.types_lower_empty())),
                        p("vecs", e.map_new(e.mb.types_constkey(), e.lower(e.fld(e.v("vecparts_r"), "type")))),
                        p("opts", e.map_new(e.mb.types_constkey(), e.lower(e.fld(e.v("optparts_r"), "type")))),
                        p("refs", e.map_new(e.mb.types_constkey(), ty(e))),
                    ),
                ),
            ),
            e.foreach(e.call_m0(sp, "decls"), "__d", _stmt(e, tyu(e.call_m(lay, "type", _ctx(e, "decl", e.v("__d")))))),
            e.let("__tk", tyu(e.call_m(lay, "type_of", _ctx(e, "vt", vt("list", vt("string")))))),
            e.let("__sf", e.map_new(e.mb.types_constkey(), ty(e))),
            e.foreach(
                e.call_m0(sp, "state"),
                "__f",
                e.seq(
                    e.let("__st", tyu(e.call_m(lay, "type_of", _ctx(e, "vt", e.fld(e.v("__f"), "ref"))))),
                    e.call_m(
                        e.v("__sf"),
                        "put",
                        e.tup(e.mb.as_(e.fld(e.v("__f"), "key"), e.mb.types_constkey()), e.v("__st")),
                    ),
                ),
            ),
            e.let("__state", e.call(e.lower(e.fld(e.v("lib"), "h_record")), e.v("__sf"))),
            const_result(e, ("layout", lay), ("tokens", e.v("__tk")), ("state", e.v("__state"))),
        ),
        d="dl",
        result=result_spec,
        arg=arg_spec,
    )


# --- string pieces in an op's snippet ---


def _view(e, s):
    """A string's bytes as a slice (`str`)."""
    return _meth(e, s, "slice")


def _byte(e, view, i):
    """The byte at `i` of the slice `view` as an i32."""
    return e.call(e.fld(_meth(e, view, "at", i), "wrap"), _m(e, "t_i32"))


def _new_bytes(e):
    return e.mb.as_(e.call(_m(e, "bytes_new"), e.tup()), _m(e, "bytes_own"))


def _copy(e, label, view):
    """A new owned string of the bytes of the slice `view`."""
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "_b", _new_bytes(e)),
            _stmt(e, _meth(e, e.v(label + "_b"), "extend", view)),
            e.mb.return_to(label, _meth(e, e.v(label + "_b"), "move")),
        ),
    )


def _bytes_eq(e, label, a_view, b_view, a_from):
    """An expression: the bytes of `b_view` equal those of `a_view` from `a_from` (the caller checks the room)."""
    j = e.v(label + "_j")
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "_j", _i32(e, 0)),
            e.mb.labeled(
                label + "_l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(j, e.fld(b_view, "len")), e.mb.return_label(label + "_l")),
                        e.if_only(
                            e.not_(e.eq(_byte(e, a_view, e.mb.operator_add(a_from, j)), _byte(e, b_view, j))),
                            e.mb.return_to(label, e.mb.as_(e.b(False), _m(e, "t_i1"))),
                        ),
                        e.mb.set(j, e.mb.operator_add(j, _i32(e, 1))),
                    )
                ),
            ),
            e.mb.return_to(label, e.mb.as_(e.b(True), _m(e, "t_i1"))),
        ),
    )


def _views(e, label):
    """Statements binding `<label>_a` and `<label>_b` to the slices of the ops' strings `s` and `x`."""
    return [
        e.let(label + "_a", _view(e, e.v("__o_s"))),
        e.let(label + "_b", _view(e, e.v("__o_x"))),
    ]


# The ops reading string operands (`_code_ops` binds them; their bodies bind the borrow type, `_operands`).
STRING_OPS = [
    "str_len",
    "code_at",
    "index_of",
    "slice",
    "split",
    "starts_with",
    "str_eq",
    "cat",
    "str_value",
    "parse_int",
    "parse_float",
]


def _is_temp(e, name):
    """Host expression: whether the op's code value `name` is an owned temporary (its type is the owned type itself:
    a binding loads as its binding type, a borrow as a reference type)."""
    return has_b(e, xx(e), cve_type(e, e.v(name)), e.lower(e.v("owned_m")))


def _operands(e):
    """The op body's host statement binding `__str_ref`, the shared borrow type of a string (a place operand's)."""
    vt = lambda tag: e.call(e.lower(e.fld(e.v("ag"), "vt", tag)), e.tup())
    return [e.let("__str_ref", unwrap_cve_m(e, e.call_m(e.v("g"), "ref_of", _ctx(e, "vt", vt("string")))))]


def _code_ops(e, names, expr):
    """The op's result: the snippet `expr` with the string operands `names` bound as `__o_<name>`: an owned
    temporary by value (it lives through the op), a place as a shared borrow (left where it is). The choice is made
    per operand from its code value's type, each combination its own snippet."""

    def build(rest, lets):
        if not rest:
            return _code(e, e.mb.labeled("__rs", e.seq(*lets, e.mb.return_to("__rs", expr))))
        name = rest[0]
        return e.if_else(
            _is_temp(e, name),
            build(rest[1:], lets + [e.let("__o_" + name, graft(e, e.v(name)))]),
            build(rest[1:], lets + [e.let("__o_" + name, e.mb.as_(graft(e, e.v(name)), _lo(e, "__str_ref")))]),
        )

    return build(list(names), [])


def _str_ops(e):
    a_, b_ = e.v("__o_a"), e.v("__o_b")
    alen, blen = e.fld(a_, "len"), e.fld(b_, "len")
    false_ = e.mb.as_(e.b(False), _m(e, "t_i1"))
    i = e.v("__o_i")
    index_of = e.mb.labeled(
        "__o",
        e.seq(
            *_views(e, "__o"),
            e.let("__o_i", _i32(e, 0)),
            e.mb.labeled(
                "__o_l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_gt(e.mb.operator_add(i, blen), alen), e.mb.return_label("__o_l")),
                        e.if_only(_bytes_eq(e, "__o_q", a_, b_, i), e.mb.return_to("__o", i)),
                        e.mb.set(i, e.mb.operator_add(i, _i32(e, 1))),
                    )
                ),
            ),
            e.mb.return_to("__o", _i32(e, -1)),
        ),
    )
    starts_with = e.mb.labeled(
        "__o",
        e.seq(
            *_views(e, "__o"),
            e.if_only(e.mb.operator_lt(alen, blen), e.mb.return_to("__o", false_)),
            e.mb.return_to("__o", _bytes_eq(e, "__o_q", a_, b_, _i32(e, 0))),
        ),
    )
    str_eq = e.mb.labeled(
        "__o",
        e.seq(
            *_views(e, "__o"),
            e.if_only(e.not_(e.eq(alen, blen)), e.mb.return_to("__o", false_)),
            e.mb.return_to("__o", _bytes_eq(e, "__o_q", a_, b_, _i32(e, 0))),
        ),
    )
    # `s` an owned temporary: its buffer extended by `x`'s bytes; a place: a copy of it extended (left as it is)
    cat_into = lambda first: e.mb.labeled(
        "__o",
        e.seq(
            e.let("__o_c", first),
            _stmt(e, _meth(e, e.v("__o_c"), "extend", _view(e, e.v("__o_x")))),
            e.mb.return_to("__o", _meth(e, e.v("__o_c"), "move")),
        ),
    )
    cat = (
        cat_into(graft(e, e.v("s"))),
        cat_into(_copy(e, "__o_cp", _view(e, graft(e, e.v("s"))))),
    )
    st = e.v("__o_st")
    split = e.mb.labeled(
        "__o",
        e.seq(
            *_views(e, "__o"),
            e.let("__o_out", e.mb.as_(e.call(_lo(e, "__snew"), e.tup()), _lo(e, "__sown"))),
            e.let("__o_st", _i32(e, 0)),
            e.let("__o_i", _i32(e, 0)),
            e.mb.labeled(
                "__o_l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_gt(e.mb.operator_add(i, blen), alen), e.mb.return_label("__o_l")),
                        e.if_else(
                            _bytes_eq(e, "__o_q", a_, b_, i),
                            e.seq(
                                _stmt(
                                    e,
                                    _meth(
                                        e, e.v("__o_out"), "push", _copy(e, "__o_cp", _meth(e, a_, "sub", e.tup(st, i)))
                                    ),
                                ),
                                e.mb.set(i, e.mb.operator_add(i, blen)),
                                e.mb.set(st, i),
                            ),
                            e.mb.set(i, e.mb.operator_add(i, _i32(e, 1))),
                        ),
                    )
                ),
            ),
            _stmt(e, _meth(e, e.v("__o_out"), "push", _copy(e, "__o_cq", _meth(e, a_, "sub", e.tup(st, alen))))),
            e.mb.return_to("__o", _meth(e, e.v("__o_out"), "move")),
        ),
    )
    strs_parts = [
        e.let("__strs", unwrap_cve_m(e, e.call_m(e.v("g"), "vec", _ctx(e, "vt", e.v("strs_vt"))))),
        e.let("__snew", e.fld(e.v("__strs"), "new")),
        e.let("__sown", e.fld(e.v("__strs"), "own")),
    ]
    return {
        "str_len": _code_ops(e, ["s"], e.mb.as_(e.fld(e.v("__o_s"), "len"), _m(e, "t_i32"))),
        "code_at": _code_ops(e, ["s"], _byte(e, _view(e, e.v("__o_s")), graft(e, e.v("i")))),
        "index_of": _code_ops(e, ["s", "x"], index_of),
        "slice": _code_ops(
            e,
            ["s"],
            _copy(e, "__o", _meth(e, _view(e, e.v("__o_s")), "sub", e.tup(graft(e, e.v("from")), graft(e, e.v("to"))))),
        ),
        "split": e.seq(*strs_parts, _code_ops(e, ["s", "x"], split)),
        "starts_with": _code_ops(e, ["s", "x"], starts_with),
        "str_eq": _code_ops(e, ["s", "x"], str_eq),
        "cat": e.if_else(_is_temp(e, "s"), _code_ops(e, ["x"], cat[0]), _code_ops(e, ["x"], cat[1])),
        "str_value": _code_ops(e, ["s"], _copy(e, "__o", _view(e, e.v("__o_s")))),
    }


def _int_ops(e):
    """`parse_int` (a lexed token's digits accumulated in u64, overflow and the declared range checked) and the
    ints of `num_text` (decimal digits, from the magnitude in u64)."""
    u64 = lambda n: e.mb.as_(e.n(n), _m(e, "t_u64"))
    a_, j, acc = e.v("__p_a"), e.v("__p_j"), e.v("__p_acc")
    wrap = lambda x, prim: e.call(e.fld(x, "wrap"), _m(e, "t_" + prim))
    max_u64 = e.mb.operator_sub(u64(0), u64(1))
    one = u64(1)

    def parse_snippet(signed, bits, prim):
        limit_pos = e.mb.operator_sub(e.mb.operator_shl(one, u64(bits - 1 if signed else bits)), one)
        limit_neg = e.mb.operator_shl(one, u64(bits - 1))
        in_range = (
            e.if_else(e.v("__p_neg"), e.mb.operator_le(acc, limit_neg), e.mb.operator_le(acc, limit_pos))
            if signed
            else e.mb.operator_le(acc, max_u64 if bits == 64 else limit_pos)
        )
        if signed:
            magnitude = wrap(acc, "i64")
            value = wrap(
                e.if_else(e.v("__p_neg"), e.mb.operator_sub(e.mb.as_(e.n(0), _m(e, "t_i64")), magnitude), magnitude),
                prim,
            )
        else:
            value = wrap(acc, prim)
        return e.mb.labeled(
            "__p",
            e.seq(
                e.let("__p_a", _view(e, e.v("__o_s"))),
                e.let("__p_neg", e.mb.as_(e.b(False), _m(e, "t_i1"))),
                e.let("__p_j", _i32(e, 0)),
                e.if_only(
                    e.if_else(
                        e.mb.operator_gt(e.fld(a_, "len"), _i32(e, 0)),
                        e.eq(_byte(e, a_, _i32(e, 0)), _i32(e, 45)),
                        e.mb.as_(e.b(False), _m(e, "t_i1")),
                    ),
                    e.seq(e.mb.set(e.v("__p_neg"), e.mb.as_(e.b(True), _m(e, "t_i1"))), e.mb.set(j, _i32(e, 1))),
                ),
                e.let("__p_acc", u64(0)),
                e.mb.labeled(
                    "__p_l",
                    e.mb.loop(
                        e.seq(
                            e.if_only(e.mb.operator_ge(j, e.fld(a_, "len")), e.mb.return_label("__p_l")),
                            e.let("__p_d", e.mb.operator_sub(wrap(_byte(e, a_, j), "u64"), u64(48))),
                            e.if_only(
                                e.mb.operator_gt(
                                    acc, e.mb.operator_div(e.mb.operator_sub(max_u64, e.v("__p_d")), u64(10))
                                ),
                                e.mb.return_to("__p", e.call(_lo(e, "__none"), e.tup())),
                            ),
                            e.mb.set(acc, e.mb.operator_add(e.mb.operator_mul(acc, u64(10)), e.v("__p_d"))),
                            e.mb.set(j, e.mb.operator_add(j, _i32(e, 1))),
                        )
                    ),
                ),
                e.if_only(e.not_(in_range), e.mb.return_to("__p", e.call(_lo(e, "__none"), e.tup()))),
                e.mb.return_to("__p", e.call(_lo(e, "__some"), value)),
            ),
        )

    def int_chain(make):
        return int_width_chain(
            e,
            e.v("__r"),
            [((signed, bits), make(signed, bits, prim)) for (signed, bits), prim in sorted(INT_PRIMS.items())],
            panic(e, e.s("no int of that width")),
        )

    opt_fns = [
        e.let(
            "__op",
            unwrap_cve_m(
                e,
                e.call_m(e.v("g"), "opt", _ctx(e, "vt", e.call(e.lower(e.fld(e.v("ag"), "vt", "option")), e.v("ref")))),
            ),
        ),
        e.let("__some", e.fld(e.v("__op"), "some")),
        e.let("__none", e.fld(e.v("__op"), "none")),
    ]
    parse_int = e.seq(
        *opt_fns,
        e.match_of(
            e.call_m0(e.v("ref"), "view"),
            "__r",
            panic(e, e.s("parse_int of a value type that is not an int")),
            p("int", int_chain(lambda s, b, prim: _code_ops(e, ["s"], parse_snippet(s, b, prim)))),
        ),
    )

    def text_snippet(signed, bits, prim):
        # the number is read once (its code runs once) and copied
        v = e.v("__t_v")
        mag = (
            e.if_else(
                e.mb.operator_lt(wrap(v, "i64"), e.mb.as_(e.n(0), _m(e, "t_i64"))),
                wrap(e.mb.operator_sub(e.mb.as_(e.n(0), _m(e, "t_i64")), wrap(v, "i64")), "u64"),
                wrap(v, "u64"),
            )
            if signed
            else wrap(v, "u64")
        )
        u = e.v("__t_u")
        out, tmp, k = e.v("__t_out"), e.v("__t_tmp"), e.v("__t_k")
        return e.mb.labeled(
            "__t",
            e.seq(
                e.let("__t_v", graft(e, e.v("v"))),
                e.let("__t_out", _new_bytes(e)),
                e.let("__t_tmp", _new_bytes(e)),
                e.let("__t_u", mag),
                e.if_only(e.eq(u, u64(0)), _stmt(e, _meth(e, tmp, "push", e.mb.as_(e.n(48), _m(e, "t_u8"))))),
                e.mb.labeled(
                    "__t_l",
                    e.mb.loop(
                        e.seq(
                            e.if_only(e.eq(u, u64(0)), e.mb.return_label("__t_l")),
                            _stmt(
                                e,
                                _meth(
                                    e,
                                    tmp,
                                    "push",
                                    wrap(e.mb.operator_add(e.mb.operator_mod(u, u64(10)), u64(48)), "u8"),
                                ),
                            ),
                            e.mb.set(u, e.mb.operator_div(u, u64(10))),
                        )
                    ),
                ),
                *(
                    [
                        e.if_only(
                            e.mb.operator_lt(wrap(v, "i64"), e.mb.as_(e.n(0), _m(e, "t_i64"))),
                            _stmt(e, _meth(e, out, "push", e.mb.as_(e.n(45), _m(e, "t_u8")))),
                        )
                    ]
                    if signed
                    else []
                ),
                e.let("__t_k", e.mb.as_(e.fld(tmp, "len"), _m(e, "t_i32"))),
                e.mb.labeled(
                    "__t_r",
                    e.mb.loop(
                        e.seq(
                            e.if_only(e.mb.operator_le(k, _i32(e, 0)), e.mb.return_label("__t_r")),
                            e.mb.set(k, e.mb.operator_sub(k, _i32(e, 1))),
                            _stmt(e, _meth(e, out, "push", _meth(e, _view(e, tmp), "at", k))),
                        )
                    ),
                ),
                e.mb.return_to("__t", _meth(e, out, "move")),
            ),
        )

    num_text_int = int_chain(lambda s, b, prim: _code(e, text_snippet(s, b, prim)))
    return parse_int, num_text_int


def _float_ops(e, kind):
    """`parse_float` and the floats of `num_text`: text-wasm (wasm) or libc (llvm)."""
    v = graft(e, e.v("v"))
    to64 = lambda x: e.call(e.fld(x, "to_float"), _m(e, "t_f64"))
    to32 = lambda x: e.call(e.fld(x, "to_float"), _m(e, "t_f32"))
    is32 = e.eq(e.fld(e.v("__r"), "bits"), e.int_of(32))
    if kind == WASM:
        # JSON's grammar has no leading zeros: the token's are dropped (a zero before a digit) first
        a_, j, n = e.v("__f_a"), e.v("__f_j"), e.v("__f_n")
        normalized = e.mb.labeled(
            "__f_z",
            e.seq(
                e.let("__f_a", _view(e, e.v("__o_s"))),
                e.let("__f_out", _new_bytes(e)),
                e.let("__f_j", _i32(e, 0)),
                e.let("__f_n", e.fld(a_, "len")),
                e.if_only(
                    e.if_else(
                        e.mb.operator_lt(j, n), e.eq(_byte(e, a_, j), _i32(e, 45)), e.mb.as_(e.b(False), _m(e, "t_i1"))
                    ),
                    e.seq(
                        _stmt(e, _meth(e, e.v("__f_out"), "push", e.mb.as_(e.n(45), _m(e, "t_u8")))),
                        e.mb.set(j, e.mb.operator_add(j, _i32(e, 1))),
                    ),
                ),
                e.mb.labeled(
                    "__f_l",
                    e.mb.loop(
                        e.seq(
                            e.if_only(
                                e.not_(
                                    e.if_else(
                                        e.mb.operator_lt(e.mb.operator_add(j, _i32(e, 1)), n),
                                        e.if_else(
                                            e.eq(_byte(e, a_, j), _i32(e, 48)),
                                            e.if_else(
                                                e.mb.operator_ge(
                                                    _byte(e, a_, e.mb.operator_add(j, _i32(e, 1))), _i32(e, 48)
                                                ),
                                                e.mb.operator_le(
                                                    _byte(e, a_, e.mb.operator_add(j, _i32(e, 1))), _i32(e, 57)
                                                ),
                                                e.mb.as_(e.b(False), _m(e, "t_i1")),
                                            ),
                                            e.mb.as_(e.b(False), _m(e, "t_i1")),
                                        ),
                                        e.mb.as_(e.b(False), _m(e, "t_i1")),
                                    )
                                ),
                                e.mb.return_label("__f_l"),
                            ),
                            e.mb.set(j, e.mb.operator_add(j, _i32(e, 1))),
                        )
                    ),
                ),
                _stmt(e, _meth(e, e.v("__f_out"), "extend", _meth(e, a_, "sub", e.tup(j, n)))),
                e.mb.return_to("__f_z", _meth(e, e.v("__f_out"), "move")),
            ),
        )
        parsed = e.call(_m(e, "f64_parse"), e.v("__f_s"))

        def parse(convert):
            return _code_ops(
                e,
                ["s"],
                e.mb.labeled(
                    "__f",
                    e.seq(
                        e.let("__f_nb", normalized),
                        e.let("__f_s", _view(e, e.v("__f_nb"))),
                        e.match_of(
                            parsed,
                            "__f_x",
                            None,
                            p("some", e.mb.return_to("__f", e.call(_lo(e, "__some"), convert(e.v("__f_x"))))),
                            p("none", e.mb.return_to("__f", e.call(_lo(e, "__none"), e.tup()))),
                        ),
                    ),
                ),
            )

        def text(x):
            return _code(
                e,
                e.mb.labeled(
                    "__ft",
                    e.seq(
                        e.let("__ft_out", _new_bytes(e)),
                        _stmt(e, e.call(_m(e, "f64_text"), e.tup(e.mb.as_(e.v("__ft_out"), _m(e, "bytes_mut")), x))),
                        e.mb.return_to("__ft", _meth(e, e.v("__ft_out"), "move")),
                    ),
                ),
            )

    else:
        # libc: `strtod` over a NUL-terminated copy (the core lexed the token: all of it is the number); the text is
        # the shortest `%.*g` (precision 1 to 17) that `strtod` reads back as the same double
        null = conv(e, _m(e, "int_to_ptr"), e.mb.as_(e.n(0), _m(e, "t_i64")), _m(e, "t_pv"))
        strtod = lambda ptr: e.call(_m(e, "c_strtod"), e.tup(ptr, null))

        def parse(convert):
            return _code_ops(
                e,
                ["s"],
                e.mb.labeled(
                    "__f",
                    e.seq(
                        e.let("__f_b", _new_bytes(e)),
                        _stmt(e, _meth(e, e.v("__f_b"), "extend", _view(e, e.v("__o_s")))),
                        _stmt(e, _meth(e, e.v("__f_b"), "push", e.mb.as_(e.n(0), _m(e, "t_u8")))),
                        e.mb.return_to("__f", e.call(_lo(e, "__some"), convert(strtod(e.fld(e.v("__f_b"), "data"))))),
                    ),
                ),
            )

        def text(x):
            buf = e.fld(e.v("__ft_buf"), "data")
            fmt = e.mb.field(e.call(_lo(e, "__fmt"), e.tup()), e.n(0))
            return _code(
                e,
                e.mb.labeled(
                    "__ft",
                    e.seq(
                        e.let("__ft_x", x),
                        e.let("__ft_buf", _new_bytes(e)),
                        _stmt(e, _meth(e, e.v("__ft_buf"), "zeroed", _i32(e, 32))),
                        e.let("__ft_p", _i32(e, 1)),
                        e.let("__ft_n", _i32(e, 0)),
                        e.mb.labeled(
                            "__ft_l",
                            e.mb.loop(
                                e.seq(
                                    e.mb.set(
                                        e.v("__ft_n"),
                                        e.call(
                                            _m(e, "c_snprintf"),
                                            e.tup(
                                                buf,
                                                e.mb.as_(e.n(32), _m(e, "t_u64")),
                                                fmt,
                                                e.v("__ft_p"),
                                                e.v("__ft_x"),
                                            ),
                                        ),
                                    ),
                                    e.if_only(
                                        e.if_else(
                                            e.eq(strtod(buf), e.v("__ft_x")),
                                            e.mb.as_(e.b(True), _m(e, "t_i1")),
                                            e.mb.operator_ge(e.v("__ft_p"), _i32(e, 17)),
                                        ),
                                        e.mb.return_label("__ft_l"),
                                    ),
                                    e.mb.set(e.v("__ft_p"), e.mb.operator_add(e.v("__ft_p"), _i32(e, 1))),
                                )
                            ),
                        ),
                        e.mb.return_to(
                            "__ft",
                            _copy(
                                e,
                                "__ft_c",
                                _meth(e, _view(e, e.v("__ft_buf")), "sub", e.tup(_i32(e, 0), e.v("__ft_n"))),
                            ),
                        ),
                    ),
                ),
            )

    parse_float = e.match_of(
        e.call_m0(e.v("ref"), "view"),
        "__r",
        panic(e, e.s("parse_float of a value type that is not a float")),
        p("float", e.if_else(is32, parse(to32), parse(lambda x: x))),
    )
    float_text = e.if_else(is32, text(to64(v)), text(v))
    return parse_float, float_text


def _op_bodies(e, kind):
    """The ops' bodies (after their arguments are bound), by name."""

    def v(name):
        return graft(e, e.v(name))

    vt = lambda tag, *args_: e.call(e.lower(e.fld(e.v("ag"), "vt", tag)), args_[0] if args_ else e.tup())
    parse_int, num_text_int = _int_ops(e)
    parse_float, num_text_float = _float_ops(e, kind)
    opt_fns = [
        e.let("__op", unwrap_cve_m(e, e.call_m(e.v("g"), "opt", _ctx(e, "vt", vt("option", e.v("ref")))))),
        e.let("__some", e.fld(e.v("__op"), "some")),
        e.let("__none", e.fld(e.v("__op"), "none")),
    ]
    vec_fns = [
        e.let("__vp", unwrap_cve_m(e, e.call_m(e.v("g"), "vec", _ctx(e, "vt", e.v("ref"))))),
        e.let("__vnew", e.fld(e.v("__vp"), "new")),
        e.let("__vown", e.fld(e.v("__vp"), "own")),
        e.let("__velem", e.fld(e.v("__vp"), "elem")),
    ]
    new_vec = _code(e, e.mb.as_(e.call(_lo(e, "__vnew"), e.tup()), _lo(e, "__vown")))
    plain_elem = lambda ref_expr: e.match_of(
        e.call_m0(ref_expr, "view"),
        "__pe",
        e.mb.as_(e.b(False), e.mb.types_bool()),
        *[p(tag, e.mb.as_(e.b(True), e.mb.types_bool())) for tag in ["bool", "int", "float"]],
    )
    elem_vt = e.match_of(
        e.call_m0(e.v("ref"), "view"),
        "__ev",
        panic(e, e.s("not a list")),
        p("list", e.fld(e.v("__ev"), "elem")),
    )
    key_vt = e.match_of(
        e.call_m0(e.v("ref"), "view"),
        "__kv",
        panic(e, e.s("not a map")),
        p("map", e.fld(e.v("__kv"), "key")),
    )
    at = _meth(e, v("l"), "at", v("i"))
    entry_key = e.fld(_meth(e, v("m"), "at", e.v("__h_i")), "key")
    has_snippet = lambda equal: e.mb.labeled(
        "__h",
        e.seq(
            e.let("__h_i", _i32(e, 0)),
            e.mb.labeled(
                "__h_l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(e.v("__h_i"), e.fld(v("m"), "len")), e.mb.return_label("__h_l")),
                        e.if_only(equal, e.mb.return_to("__h", e.mb.as_(e.b(True), _m(e, "t_i1")))),
                        e.mb.set(e.v("__h_i"), e.mb.operator_add(e.v("__h_i"), _i32(e, 1))),
                    )
                ),
            ),
            e.mb.return_to("__h", e.mb.as_(e.b(False), _m(e, "t_i1"))),
        ),
    )
    string_key_eq = e.mb.labeled(
        "__hk",
        e.seq(
            e.let("__o_a", _view(e, entry_key)),
            e.let("__o_b", _view(e, e.v("__o_k"))),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("__o_a"), "len"), e.fld(e.v("__o_b"), "len"))),
                e.mb.return_to("__hk", e.mb.as_(e.b(False), _m(e, "t_i1"))),
            ),
            e.mb.return_to("__hk", _bytes_eq(e, "__o_q", e.v("__o_a"), e.v("__o_b"), _i32(e, 0))),
        ),
    )
    is_string = lambda ref_expr: e.match_of(
        e.call_m0(ref_expr, "view"),
        "__is",
        e.mb.as_(e.b(False), e.mb.types_bool()),
        p("string", e.mb.as_(e.b(True), e.mb.types_bool())),
    )
    bodies = {
        "str": e.seq(
            e.let(
                "__cs",
                e.call(
                    e.lower(e.fld(e.v("lib"), "cstr_dep")),
                    e.rec(p("name", e.call(e.lower(e.v("text_name")), e.v("text"))), p("text", e.v("text"))),
                ),
            ),
            _code(e, _copy(e, "__s", e.mb.as_(e.call(_lo(e, "__cs"), e.tup()), _m(e, "str_of")))),
        ),
        **_str_ops(e),
        "list_new": e.seq(*vec_fns, new_vec),
        "list_len": _code(e, e.mb.as_(e.fld(v("l"), "len"), _m(e, "t_i32"))),
        "list_at": e.seq(
            e.let("__el", elem_vt),
            e.if_else(
                plain_elem(e.v("__el")),
                _code(e, at),
                e.seq(
                    e.let("__ref", unwrap_cve_m(e, e.call_m(e.v("g"), "ref_of", _ctx(e, "vt", e.v("__el"))))),
                    _code(e, e.mb.as_(at, _lo(e, "__ref"))),
                ),
            ),
        ),
        "map_new": e.seq(*vec_fns, new_vec),
        "map_put": e.seq(
            *vec_fns,
            _code(
                e,
                _stmt(
                    e,
                    _meth(e, v("m"), "push", e.mb.as_(e.rec(p("key", v("k")), p("value", v("v"))), _lo(e, "__velem"))),
                ),
            ),
        ),
        "map_has": e.if_else(
            is_string(key_vt),
            e.seq(*_operands(e), _code_ops(e, ["k"], has_snippet(string_key_eq))),
            _code(e, has_snippet(e.eq(entry_key, v("k")))),
        ),
        "map_len": _code(e, e.mb.as_(e.fld(v("m"), "len"), _m(e, "t_i32"))),
        "map_key_at": _code(e, e.fld(_meth(e, v("m"), "at", v("i")), "key")),
        "map_value_at": _code(e, e.fld(_meth(e, v("m"), "at", v("i")), "value")),
        "parse_int": parse_int,
        "parse_float": e.seq(*opt_fns, parse_float),
        "num_text": e.seq(
            *(
                []
                if kind == WASM
                else [
                    e.let(
                        "__fmt",
                        e.call(
                            e.lower(e.fld(e.v("lib"), "cstr_dep")),
                            e.rec(p("name", e.call(e.lower(e.v("text_name")), e.s("%.*g"))), p("text", e.s("%.*g"))),
                        ),
                    )
                ]
            ),
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__r",
                panic(e, e.s("num_text of a value type that is not a number")),
                p("int", num_text_int),
                p("float", num_text_float),
            ),
        ),
        "some": e.seq(*opt_fns, _code(e, e.call(_lo(e, "__some"), v("v")))),
        "none": e.seq(*opt_fns, _code(e, e.call(_lo(e, "__none"), e.tup()))),
        "variant": e.seq(
            e.let("__ct", e.call_m(e.v("g"), "ctor", e.v("vr"))), _code(e, e.call(_lo(e, "__ct"), v("pl")))
        ),
        # a string, a list or a map (an owned vec) moves out of its binding explicitly; anything else is taken as its
        # type (a reference to an option or a union, a case's payload included, loads whole: it moves)
        "take": e.match_of(
            e.call_m0(e.v("ref"), "view"),
            "__tk",
            e.seq(
                e.let("__tt", unwrap_cve_m(e, e.call_m(e.v("g"), "type_of", _ctx(e, "vt", e.v("ref"))))),
                _code(e, e.mb.as_(v("v"), _lo(e, "__tt"))),
            ),
            *[p(tag, _code(e, _meth(e, v("v"), "move"))) for tag in ["string", "list", "map"]],
        ),
        # a value to bind or match and read where it is: a string, a list, a map or an option that is a place as its
        # shared borrow (binding it would move it out, matching it would move its payload out), a temporary (it moves
        # in) or a borrow (copied) as it is; a number, a bool or a declared type as it is (a struct is read field by
        # field where it is; a union's payloads are structs, which have no borrow here)
        "borrow": e.if_else(
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__bw",
                e.mb.as_(e.b(True), e.mb.types_bool()),
                *[p(tag, e.mb.as_(e.b(False), e.mb.types_bool())) for tag in ["bool", "int", "float", "named"]],
            ),
            e.if_else(
                or_b(
                    e,
                    _is_temp(e, "v"),
                    has_b(e, xx(e), cve_type(e, e.v("v")), e.lower(e.fld(e.v("destructor"), "lb_m"))),
                ),
                _code(e, v("v")),
                e.seq(
                    e.let("__bref", unwrap_cve_m(e, e.call_m(e.v("g"), "ref_of", _ctx(e, "vt", e.v("ref"))))),
                    _code(e, e.mb.as_(v("v"), _lo(e, "__bref"))),
                ),
            ),
            _code(e, v("v")),
        ),
    }
    bodies["split"] = e.seq(e.let("strs_vt", vt("list", vt("string"))), bodies["split"])
    for name in STRING_OPS:
        bodies[name] = e.seq(*_operands(e), bodies[name])
    return bodies


def _text_name(e, top):
    """`text_name(text)`: the dependency name of a string constant: `aargvark_s_` and the hex of its bytes (two
    texts never share a name)."""
    hexd = e.list_new(e.mb.types_string(), *[e.s(c) for c in "0123456789abcdef"])
    n = e.v("__n")
    set_func(
        e,
        top,
        "aargvark_native",
        "text_name",
        e.mb.types_string(),
        e.mb.types_string(),
        e.seq(
            e.let("__h", hexd),
            e.let("__out", e.list_new(e.mb.types_string(), e.s("aargvark_s_"))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "__b",
                e.seq(
                    e.let("__n", e.mb.as_(e.v("__b"), e.mb.types_int())),
                    e.let("__u", e.if_else(e.mb.operator_lt(n, e.int_of(0)), e.mb.operator_add(n, e.int_of(256)), n)),
                    e.push(e.v("__out"), e.call_m(e.v("__h"), "get", e.mb.operator_div(e.v("__u"), e.int_of(16)))),
                    e.push(e.v("__out"), e.call_m(e.v("__h"), "get", e.mb.operator_mod(e.v("__u"), e.int_of(16)))),
                ),
            ),
            e.ret(e.join(e.v("__out"), "")),
        ),
    )


def _ops(e, top, kind):
    parser.layer_ops(e, top, "aargvark_" + LIBS[kind]["suffix"], _op_bodies(e, kind))


# --- the entry point ---

# The environment variables the entry reads, and its texts (each a constant: `cstr_dep`).
ENTRY_TEXTS = {
    # WASI's environment is a list of `NAME=value` strings; libc's `getenv` takes the name
    "complete_var": "AARGVARK_COMPLETE=",
    "no_color_var": "NO_COLOR=",
    "complete_name": "AARGVARK_COMPLETE",
    "no_color_name": "NO_COLOR",
    "empty": "empty",
    "partial": "partial",
    "bad_complete": "Invalid value for AARGVARK_COMPLETE\n",
}
WASI = "wasi_snapshot_preview1"
# The WASI functions the entry imports: (name, parameter type bindings, result type binding); every pointer is a
# `ptr(u8)` (the wasm signature is i32 either way).
WASI_FNS = [
    ("args_sizes_get", ["t_pu8", "t_pu8"], "t_i32"),
    ("args_get", ["t_pu8", "t_pu8"], "t_i32"),
    ("environ_sizes_get", ["t_pu8", "t_pu8"], "t_i32"),
    ("environ_get", ["t_pu8", "t_pu8"], "t_i32"),
    ("fd_fdstat_get", ["t_i32", "t_pu8"], "t_i32"),
    ("fd_write", ["t_i32", "t_pu8", "t_i32", "t_pu8"], "t_i32"),
    ("proc_exit", ["t_i32"], "t_void"),
]
# fdstat's `fs_filetype` (its first byte) of a terminal: `character_device`.
FILETYPE_CHARACTER_DEVICE = 2


def _entry_host(e, kind):
    """`build`'s host statements the entry's body lowers: the texts, the WASI imports (wasm), the token list's parts
    and the modes' constructors."""
    lib = lambda name: e.lower(e.fld(e.v("lib"), name))
    out = []
    for key, text in ENTRY_TEXTS.items():
        out.append(
            e.let(
                "lit_" + key,
                e.call(
                    lib("cstr_dep"),
                    e.rec(p("name", e.call(e.lower(e.v("text_name")), e.s(text))), p("text", e.s(text))),
                ),
            )
        )
    root_name = e.call_m0(e.call_m0(e.v("sp"), "root"), "name")
    out.append(
        e.let(
            "lit_root",
            e.call(
                lib("cstr_dep"), e.rec(p("name", e.call(e.lower(e.v("text_name")), root_name)), p("text", root_name))
            ),
        )
    )
    if kind == WASM:
        for name, params, ret in WASI_FNS:
            out.append(
                e.let(
                    "wasi_" + name,
                    e.call(
                        lib("import_fn"),
                        e.rec(
                            p("module", e.s(WASI)),
                            p("name", e.s(name)),
                            p(
                                "ty",
                                e.call(
                                    lib("h_fn"),
                                    e.rec(
                                        p(
                                            "params",
                                            e.list_new(
                                                e.mb.eval_type(),
                                                *[e.mb.as_(e.lower(e.v(x)), e.mb.eval_type()) for x in params],
                                            ),
                                        ),
                                        p("ret", e.mb.as_(e.lower(e.v(ret)), e.mb.eval_type())),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            )
    vt = lambda tag, *args_: e.call(e.lower(e.fld(e.v("ag"), "vt", tag)), args_[0] if args_ else e.tup())
    out.append(e.let("__tkp", e.call_m(e.v("lay"), "laid_vec", vt("list", vt("string")))))
    out.append(e.let("tok_new", e.fld(e.v("__tkp"), "new")))
    out.append(e.let("tok_own", e.fld(e.v("__tkp"), "own")))
    from .syntax import MODES, T_MODE

    modes = e.call_m0(e.call_m(e.v("sp"), "fixed", e.s(T_MODE)), "members")
    for i, mode in enumerate(MODES):
        out.append(e.let("mode_" + mode, e.call_m(e.v("lay"), "ctor", e.call_m(modes, "get", e.int_of(i)))))
    return out


class _Entry:
    """Staged pieces of the entry's body (in a function body staged by `build`: module bindings two levels up,
    `build`'s one)."""

    def __init__(self, e):
        self.e = e

    def m(self, name):
        return self.e.lower(self.e.lower(self.e.v(name)))

    def h(self, name):
        return self.e.lower(self.e.v(name))

    def i32(self, n):
        return self.e.mb.as_(self.e.n(n), self.m("t_i32")) if isinstance(n, int) else n

    def add(self, a_, b_):
        return self.e.mb.operator_add(self.i32(a_), self.i32(b_))

    def mul(self, a_, b_):
        return self.e.mb.operator_mul(self.i32(a_), self.i32(b_))

    def stmt(self, expr):
        return self.e.seq(expr, self.e.seq())

    def call(self, fn_name, *args_):
        e = self.e
        return e.call(self.h(fn_name), args_[0] if len(args_) == 1 else e.tup(*args_))

    def new_bytes(self):
        e = self.e
        return e.mb.as_(e.call(self.m("bytes_new"), e.tup()), self.m("bytes_own"))

    def text(self, key):
        """The text constant `lit_<key>` as a `str`."""
        e = self.e
        return e.mb.as_(e.call(self.h("lit_" + key), e.tup()), self.m("str_of"))

    def text_owned(self, label, key):
        """A new owned string of the text constant `lit_<key>`."""
        return _copy_view(self, label, self.text(key))

    def eq_text(self, label, view, key):
        """Whether the bytes of the `str` `view` are the text constant `lit_<key>`'s."""
        e = self.e
        return e.mb.labeled(
            label,
            e.seq(
                e.let(label + "_a", view),
                e.let(label + "_t", self.text(key)),
                e.if_only(
                    e.not_(e.eq(e.fld(e.v(label + "_a"), "len"), e.fld(e.v(label + "_t"), "len"))),
                    e.mb.return_to(label, e.mb.as_(e.b(False), self.m("t_i1"))),
                ),
                e.mb.return_to(label, _bytes_eq_entry(self, label + "_q", e.v(label + "_a"), e.v(label + "_t"))),
            ),
        )


def _bytes_eq_entry(en, label, a_view, b_view):
    """An expression: the slices `a_view` and `b_view` (of the same length) hold the same bytes."""
    e = en.e
    j = e.v(label + "_j")
    byte = lambda v: e.call(e.fld(e.call(e.fld(v, "at"), j), "wrap"), en.m("t_i32"))
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "_j", en.i32(0)),
            e.mb.labeled(
                label + "_l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(j, e.fld(b_view, "len")), e.mb.return_label(label + "_l")),
                        e.if_only(
                            e.not_(e.eq(byte(a_view), byte(b_view))),
                            e.mb.return_to(label, e.mb.as_(e.b(False), en.m("t_i1"))),
                        ),
                        e.mb.set(j, en.add(j, 1)),
                    )
                ),
            ),
            e.mb.return_to(label, e.mb.as_(e.b(True), en.m("t_i1"))),
        ),
    )


def _entry_flow(en, args, rest, errs, var_complete, color, write, exit_):
    """The entry's flow over the program's arguments (the expressions `args`, `rest` and `errs`: three owned lists
    of the arguments, `rest` without the first, `errs` for an error's report), the value of `AARGVARK_COMPLETE`
    (`var_complete(present, absent)`: `present(view)` with the value's `str`, else `absent`), `color` (an i1),
    `write(fd, owned string)` and `exit_(code)` (statements; `exit_` never returns)."""
    e = en.e
    complete = lambda view: e.seq(
        e.let(
            "__mode",
            e.if_else(
                en.eq_text("__qe", view, "empty"),
                e.call(en.h("mode_complete_empty"), e.tup()),
                e.if_else(
                    en.eq_text("__qp", view, "partial"),
                    e.call(en.h("mode_complete_partial"), e.tup()),
                    e.seq(write(2, en.text_owned("__bc", "bad_complete")), exit_(1)),
                ),
            ),
        ),
        e.match_of(
            en.call("parse_dep", rest, e.v("__mode")),
            "__c",
            e.seq(),
            p("complete", write(1, en.call("complete_dep", e.v("__c")))),
        ),
        exit_(0),
    )
    run = e.match_of(
        en.call("parse_dep", args, e.call(en.h("mode_run"), e.tup())),
        "__r",
        None,
        # the root's value taken out of the case (as the layer's `take` takes a struct: cast to its type)
        p("value", e.mb.return_to("__nm", e.mb.as_(e.v("__r"), en.h("root_t")))),
        p("help", e.seq(write(1, en.call("help_dep", e.v("__r"), color)), exit_(0))),
        p(
            "error",
            e.seq(write(2, en.call("error_dep", en.text_owned("__rn", "root"), errs, e.v("__r"))), exit_(1)),
        ),
        # a run parse never completes
        p("complete", e.call(en.m("trap"), e.tup())),
    )
    return var_complete(complete, run)


def _conv(en, name, value, to):
    return conv(en.e, en.m(name), value, en.m(to))


def _cstr_len(en, label, ptr):
    """An expression: the length of the NUL-terminated bytes at the `ptr(u8)` `ptr` (a binding)."""
    e = en.e
    n = e.v(label + "_n")
    byte = e.call(e.fld(e.call(e.fld(ptr, "at"), n), "wrap"), en.m("t_i32"))
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "_n", en.i32(0)),
            e.mb.labeled(
                label + "_l",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.eq(byte, en.i32(0)), e.mb.return_label(label + "_l")),
                        e.mb.set(n, en.add(n, 1)),
                    )
                ),
            ),
            e.mb.return_to(label, n),
        ),
    )


def _copy_view(en, label, view):
    """A new owned string of the `str` `view`."""
    e = en.e
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "_b", en.new_bytes()),
            en.stmt(e.call(e.fld(e.v(label + "_b"), "extend"), view)),
            e.mb.return_to(label, e.call(e.fld(e.v(label + "_b"), "move"), e.tup())),
        ),
    )


def _lists(en, view_of):
    """Statements binding the three argument lists (`__args`, `__rest`, `__errs`) and the loop pushing the arguments
    (`view_of(i)`: the `str` of argument `i`, `i` from 1 to `__argc`, after its statements bind what it reads)."""
    e = en.e
    new_list = lambda: e.mb.as_(e.call(en.h("tok_new"), e.tup()), en.h("tok_own"))
    i = e.v("__ai")
    push = lambda lst, label: en.stmt(e.call(e.fld(e.v(lst), "push"), _copy_view(en, label, e.v("__av_s"))))
    return [
        e.let("__args", new_list()),
        e.let("__rest", new_list()),
        e.let("__errs", new_list()),
        e.let("__ai", en.i32(1)),
        e.mb.labeled(
            "__al",
            e.mb.loop(
                e.seq(
                    e.if_only(e.mb.operator_ge(i, e.v("__argc")), e.mb.return_label("__al")),
                    *view_of(i),
                    push("__args", "__c1"),
                    push("__errs", "__c2"),
                    e.if_only(e.mb.operator_ge(i, en.i32(2)), push("__rest", "__c3")),
                    e.mb.set(i, en.add(i, 1)),
                )
            ),
        ),
    ]


def _main_wasm(e):
    """The WASI entry's body: the arguments (`args_sizes_get`/`args_get`), the environment (`environ_sizes_get`/
    `environ_get`: `AARGVARK_COMPLETE`, `NO_COLOR`), stdout a terminal (`fd_fdstat_get`: a character device), the
    texts written by `fd_write`, the exit by `proc_exit`."""
    en = _Entry(e)
    addr = lambda ptr: _conv(en, "ptr_to_int", ptr, "t_i32")
    pat = lambda a_: _conv(en, "int_to_ptr", a_, "t_pu8")
    cell = lambda a_: e.call(e.fld(_conv(en, "int_to_ptr", a_, "t_pi32"), "at"), en.i32(0))
    byte_at = lambda a_: e.call(e.fld(e.call(e.fld(pat(a_), "at"), en.i32(0)), "wrap"), en.m("t_i32"))
    data = lambda name: addr(e.fld(e.v(name), "data"))
    trap = e.call(en.m("trap"), e.tup())

    def buf(name, n):
        return [e.let(name, en.new_bytes()), en.stmt(e.call(e.fld(e.v(name), "zeroed"), n))]

    def ok(call_expr):
        """A WASI call that must succeed (an errno of 0): anything else is the host's failure."""
        return e.if_only(e.not_(e.eq(call_expr, en.i32(0))), trap)

    def write(fd, string):
        return e.seq(
            e.let("__w", string),
            *buf("__wv", en.i32(12)),
            e.mb.set(cell(data("__wv")), addr(e.fld(e.v("__w"), "data"))),
            e.mb.set(cell(en.add(data("__wv"), 4)), e.mb.as_(e.fld(e.v("__w"), "len"), en.m("t_i32"))),
            ok(en.call("wasi_fd_write", en.i32(fd), pat(data("__wv")), en.i32(1), pat(en.add(data("__wv"), 8)))),
            e.seq(),
        )

    def exit_(code):
        return e.seq(en.call("wasi_proc_exit", en.i32(code)), trap)

    def sizes(prefix, sizes_fn, get_fn):
        """The count and the pointers (`<prefix>_count`, `<prefix>_ptrs`: a buffer of i32 addresses) of the
        argument or environment strings."""
        return [
            *buf(prefix + "_sz", en.i32(8)),
            ok(en.call(sizes_fn, pat(data(prefix + "_sz")), pat(en.add(data(prefix + "_sz"), 4)))),
            e.let(prefix + "_count", cell(data(prefix + "_sz"))),
            *buf(prefix + "_ptrs", en.mul(e.v(prefix + "_count"), 4)),
            *buf(prefix + "_buf", cell(en.add(data(prefix + "_sz"), 4))),
            ok(en.call(get_fn, pat(data(prefix + "_ptrs")), pat(data(prefix + "_buf")))),
        ]

    def string_at(prefix, i, bind):
        """Statements binding `bind_p` (the address of string `i`), `bind_n` (its length) and `bind_s` (its str)."""
        return [
            e.let(bind + "_p", cell(en.add(data(prefix + "_ptrs"), en.mul(i, 4)))),
            e.let(bind + "_pp", pat(e.v(bind + "_p"))),
            e.let(bind + "_n", _cstr_len(en, bind + "_ln", e.v(bind + "_pp"))),
            e.let(bind + "_s", e.mb.as_(e.tup(e.v(bind + "_pp"), e.v(bind + "_n")), en.m("str_of"))),
        ]

    def starts(label, view, key):
        """Whether the `str` `view` (a binding) starts with the text `lit_<key>`."""
        klen = e.fld(en.text(key), "len")
        return e.if_else(
            e.mb.operator_ge(e.fld(view, "len"), klen),
            en.eq_text(label, e.call(e.fld(view, "sub"), e.tup(en.i32(0), klen)), key),
            e.mb.as_(e.b(False), en.m("t_i1")),
        )

    env_i = e.v("__ei")
    environ = [
        *sizes("__en", "wasi_environ_sizes_get", "wasi_environ_get"),
        e.let("__cv", e.mb.as_(e.b(False), en.m("t_i1"))),
        e.let("__cv_p", en.i32(0)),
        e.let("__cv_n", en.i32(0)),
        e.let("__nc", e.mb.as_(e.b(False), en.m("t_i1"))),
        e.let("__ei", en.i32(0)),
        e.mb.labeled(
            "__el",
            e.mb.loop(
                e.seq(
                    e.if_only(e.mb.operator_ge(env_i, e.v("__en_count")), e.mb.return_label("__el")),
                    *string_at("__en", env_i, "__ev"),
                    e.if_only(
                        starts("__sc", e.v("__ev_s"), "complete_var"),
                        e.seq(
                            e.mb.set(e.v("__cv"), e.mb.as_(e.b(True), en.m("t_i1"))),
                            e.mb.set(e.v("__cv_p"), en.add(e.v("__ev_p"), len(ENTRY_TEXTS["complete_var"]))),
                            e.mb.set(
                                e.v("__cv_n"),
                                e.mb.operator_sub(e.v("__ev_n"), en.i32(len(ENTRY_TEXTS["complete_var"]))),
                            ),
                        ),
                    ),
                    e.if_only(
                        starts("__sn", e.v("__ev_s"), "no_color_var"),
                        e.mb.set(e.v("__nc"), e.mb.as_(e.b(True), en.m("t_i1"))),
                    ),
                    e.mb.set(env_i, en.add(env_i, 1)),
                )
            ),
        ),
    ]
    tty = [
        *buf("__fs", en.i32(24)),
        e.let(
            "__tty",
            e.if_else(
                e.eq(en.call("wasi_fd_fdstat_get", en.i32(1), pat(data("__fs"))), en.i32(0)),
                e.eq(byte_at(data("__fs")), en.i32(FILETYPE_CHARACTER_DEVICE)),
                e.mb.as_(e.b(False), en.m("t_i1")),
            ),
        ),
        e.let("__color", e.if_else(e.v("__nc"), e.mb.as_(e.b(False), en.m("t_i1")), e.v("__tty"))),
    ]

    def arg_view(i):
        return string_at("__ar", i, "__av")

    flow = _entry_flow(
        en,
        e.v("__args"),
        e.v("__rest"),
        e.v("__errs"),
        lambda present, absent: e.if_else(
            e.v("__cv"),
            present(e.mb.as_(e.tup(pat(e.v("__cv_p")), e.v("__cv_n")), en.m("str_of"))),
            absent,
        ),
        e.v("__color"),
        write,
        exit_,
    )
    return e.mb.labeled(
        "__nm",
        e.seq(
            *sizes("__ar", "wasi_args_sizes_get", "wasi_args_get"),
            e.let("__argc", e.v("__ar_count")),
            *_lists(en, arg_view),
            *environ,
            *tty,
            flow,
        ),
    )


def _main_llvm(e):
    """libc's entry body over `main`'s `argc` and `argv`: `getenv` (`AARGVARK_COMPLETE`, `NO_COLOR`), `isatty(1)`,
    the texts written by `write`, the exit by `exit`."""
    en = _Entry(e)
    trap = e.call(en.m("trap"), e.tup())
    is_null = lambda ptr: e.eq(_conv(en, "ptr_to_int", ptr, "t_i64"), e.mb.as_(e.n(0), en.m("t_i64")))
    cstr = lambda key: e.mb.field(e.call(en.h("lit_" + key), e.tup()), e.n(0))

    def write(fd, string):
        return e.seq(
            e.let("__w", string),
            en.stmt(
                e.call(
                    en.m("c_write"),
                    e.tup(
                        en.i32(fd),
                        _conv(en, "ptr_cast", e.fld(e.v("__w"), "data"), "t_pv"),
                        _conv(en, "num_cast", e.mb.as_(e.fld(e.v("__w"), "len"), en.m("t_i32")), "t_u64"),
                    ),
                )
            ),
            e.seq(),
        )

    def exit_(code):
        return e.seq(e.call(en.m("c_exit"), en.i32(code)), trap)

    def arg_view(i):
        return [
            e.let("__av_pp", e.call(e.fld(e.v("argv"), "at"), i)),
            e.let("__av_n", _cstr_len(en, "__av_ln", e.v("__av_pp"))),
            e.let("__av_s", e.mb.as_(e.tup(e.v("__av_pp"), e.v("__av_n")), en.m("str_of"))),
        ]

    flow = _entry_flow(
        en,
        e.v("__args"),
        e.v("__rest"),
        e.v("__errs"),
        lambda present, absent: e.if_else(
            is_null(e.v("__cv_p")),
            absent,
            e.seq(
                e.let("__cv_n", _cstr_len(en, "__cv_ln", e.v("__cv_p"))),
                present(e.mb.as_(e.tup(e.v("__cv_p"), e.v("__cv_n")), en.m("str_of"))),
            ),
        ),
        e.v("__color"),
        write,
        exit_,
    )
    return e.mb.labeled(
        "__nm",
        e.seq(
            e.let("__argc", e.v("argc")),
            *_lists(en, arg_view),
            e.let("__cv_p", e.call(en.m("c_getenv"), cstr("complete_name"))),
            e.let(
                "__color",
                e.if_else(
                    is_null(e.call(en.m("c_getenv"), cstr("no_color_name"))),
                    e.not_(e.eq(e.call(en.m("c_isatty"), en.i32(1)), en.i32(0))),
                    e.mb.as_(e.b(False), en.m("t_i1")),
                ),
            ),
            flow,
        ),
    )


# The functions `build` yields, by name (each bound `<name>_dep` there).
EXPORTED_FNS = ["parse", "line", "help", "error", "complete", "debug", "debug_line", "main"]


def _build(e, top, kind):
    """`build({spec})`: the layout (every declared type made), the parse state's record, the parser, and the
    functions (declared, then their bodies given: the core's constant functions compose them)."""
    sp, lay = e.v("sp"), e.v("lay")
    lib = lambda name: e.lower(e.fld(e.v("lib"), name))
    ty = lambda name: e.mb.as_(e.lower(e.v(name)), e.mb.eval_type())
    vt = lambda tag, *args_: e.call(e.lower(e.fld(e.v("ag"), "vt", tag)), args_[0] if args_ else e.tup())

    def decl_type(name):
        return e.call_m(lay, "laid", e.call_m(sp, "fixed", e.s(name)))

    def fn_t(params, ret):
        return e.call(lib("h_fn"), e.rec(p("params", e.list_new(e.mb.eval_type(), *params)), p("ret", ret)))

    def core_call(fn_expr, *params):
        return e.call(
            e.lower(e.lower(fn_expr)),
            e.tup(e.lower(e.v("pr")), model_json.ops_lowered(e, 2, list(parser.OPS)), *params),
        )

    def dep(name, prefix, params, ty_, body_):
        return [
            e.let(
                name + "_dep",
                e.call(
                    lib("func_declare"),
                    e.rec(
                        p("name", e.cat(e.s(prefix), e.call_m0(e.call_m0(sp, "root"), "name"))),
                        p("params", e.list_new(e.mb.types_string(), *[e.s(x) for x in params])),
                        p("ty", ty_),
                    ),
                ),
            ),
            e.call(lib("func_impl"), e.rec(p("dep", e.v(name + "_dep")), p("body", body_))),
        ]

    from .syntax import T_ERROR, T_HELP, T_LINE_RESULT, T_MODE, T_RESULT

    string, i32, i1 = ty("bytes_type"), ty("t_i32"), ty("t_i1")
    bodies = {
        "parse": e.stage(core_call(e.fld(e.v("ag"), "gen_parse"), e.v("tokens"), e.v("mode"))),
        "line": e.stage(core_call(e.fld(e.v("al"), "gen_line"), e.v("text"), e.v("cursor"))),
        "help": e.stage(core_call(e.fld(e.v("atx"), "gen_help_text"), e.v("help"), e.v("color"))),
        "error": e.stage(core_call(e.fld(e.v("atx"), "gen_error_text"), e.v("command"), e.v("tokens"), e.v("error"))),
        "complete": e.stage(core_call(e.fld(e.v("atx"), "gen_complete_text"), e.v("candidates"))),
        "debug": e.stage(core_call(e.fld(e.v("atx"), "gen_debug"), e.lower(e.v("result_ref")), e.v("value"))),
        "debug_line": e.stage(core_call(e.fld(e.v("atx"), "gen_debug"), e.lower(e.v("line_ref")), e.v("value"))),
    }
    qual = "aargvark_" + LIBS[kind]["suffix"]
    top.append(e.let("build_b", e.def_func(e.v("db"), qual + ".build")))
    top.append(e.let("build", e.fld(e.v("build_b"), "func")))
    set_func(
        e,
        top,
        qual,
        "build",
        e.rec(p("spec", e.fld(e.v("ag"), "spec", "type"))),
        e.rec(
            p("layout", t(e, "layout")),
            p("parser", e.fld(e.v("ag"), "parser", "type")),
            *[p(name, e.mb.eval_value()) for name in EXPORTED_FNS],
        ),
        e.seq(
            e.let("sp", e.fld(e.v("arg"), "spec")),
            e.let("__lr", e.call(e.lower(e.fld(e.v("layout_b"), "func")), e.rec(p("spec", sp)))),
            e.let("lay", e.fld(e.v("__lr"), "layout")),
            e.let("state_t", e.fld(e.v("__lr"), "state")),
            e.let("tokens_t", e.fld(e.v("__lr"), "tokens")),
            e.let(
                "pr",
                e.call(
                    e.lower(e.fld(e.v("ag"), "parser", "new")),
                    e.rec(
                        p("spec", sp),
                        p("target", as_object(e, lay)),
                        p("types", e.call_m0(lay, "types_map")),
                        p("state_t", e.v("state_t")),
                        p("int_t", i32),
                        p("str_t", string),
                        p("bool_t", i1),
                    ),
                ),
            ),
            e.let("result_ref", vt("named", e.call_m(sp, "fixed", e.s(T_RESULT)))),
            e.let("line_ref", vt("named", e.call_m(sp, "fixed", e.s(T_LINE_RESULT)))),
            *dep(
                "parse",
                "aargvark_parse_",
                ["tokens", "mode"],
                fn_t([e.v("tokens_t"), decl_type(T_MODE)], decl_type(T_RESULT)),
                bodies["parse"],
            ),
            *dep(
                "line",
                "aargvark_line_",
                ["text", "cursor"],
                fn_t([string, i32], decl_type(T_LINE_RESULT)),
                bodies["line"],
            ),
            *dep(
                "help", "aargvark_help_text_", ["help", "color"], fn_t([decl_type(T_HELP), i1], string), bodies["help"]
            ),
            *dep(
                "error",
                "aargvark_error_text_",
                ["command", "tokens", "error"],
                fn_t([string, e.v("tokens_t"), decl_type(T_ERROR)], string),
                bodies["error"],
            ),
            *dep(
                "complete",
                "aargvark_complete_text_",
                ["candidates"],
                fn_t([e.v("tokens_t")], string),
                bodies["complete"],
            ),
            *dep("debug", "aargvark_debug_", ["value"], fn_t([decl_type(T_RESULT)], string), bodies["debug"]),
            *dep(
                "debug_line",
                "aargvark_debug_line_",
                ["value"],
                fn_t([decl_type(T_LINE_RESULT)], string),
                bodies["debug_line"],
            ),
            *_entry_host(e, kind),
            e.let("root_t", e.call_m(lay, "laid", e.call_m(sp, "struct", e.call_m0(sp, "root")))),
            *(
                dep("main", "aargvark_wasi_main_", [], fn_t([], e.v("root_t")), e.stage(_main_wasm(e)))
                if kind == WASM
                else dep(
                    "main",
                    "aargvark_c_main_",
                    ["argc", "argv"],
                    fn_t([i32, ty("t_ppu8")], e.v("root_t")),
                    e.stage(_main_llvm(e)),
                )
            ),
            e.ret(
                e.rec(p("layout", lay), p("parser", e.v("pr")), *[p(name, e.v(name + "_dep")) for name in EXPORTED_FNS])
            ),
        ),
        exc=errs_t(e),
        declare=False,
    )


def module(e, kind):
    top = []
    _imports(e, top, kind)
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _layout(e, top)
    _text_name(e, top)
    _ops(e, top, kind)
    # the sets in dependency order (finishing a set finishes the sets it uses): `d` (the layout and the ops), `dl`
    # (the const function `layout`, over `d`'s methods), `db` (`build`, calling `layout`)
    _layout_fn(e, top, kind)
    top.append(e.finish(e.v("d")))
    top.append(e.finish(e.v("dl")))
    top.append(e.let("db", e.define()))
    _build(e, top, kind)
    top.append(e.finish(e.v("db")))
    # the strings' types and constructor (a test app makes its strings with them)
    top.append(
        e.ret(
            e.rec(
                p("build", e.v("build")),
                p(
                    "strings",
                    e.rec(
                        p("type", e.v("bytes_type")),
                        p("own", e.v("bytes_own")),
                        p("new", e.v("bytes_new")),
                        p("str_of", e.v("str_of")),
                    ),
                ),
            )
        )
    )
    return top
