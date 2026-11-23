"""What every jiff kit shares: the record of ops a function body's const function call takes (core.ops), built from
a kit's `Body`, which gives each op's value where the body is staged:

    prim(prim)          the target type of an abstract prim or a kit type (`text`, `sink`)
    struct(name)        a struct's type
    ref_type(ty)        the type of a borrow of `ty` (spec.ref_; where memory is managed, `ty`'s own)
    shared_type(name)   the counted type of the struct `name` (spec.shared_; where memory is managed, the struct's)
    option(ty)          the option of `ty`'s op value (its `some` and `none` constructors); option_type(ty) its type
    list_type(ty)       the list type of `ty` (the dynamic kit's: spec.list_)
    union(name)         a union's op value, `{type, <variant constructor>...}` (an enum `n_<enum>`, the error union
                        `e` or a result union `r_<ty>`)
    fn(name)            a function's value
    text_const(value)   the kit `text` of the text constant `value` (core.Ctx.text_k)
    param(name)         a parameter of the function the body belongs to
    core(area)          the core module of the area (core.file_of)"""

from ..eco_mb import entry
from . import core, spec, table


def exported(f):
    """Whether a kit exports the function `f`: all but its own sink functions."""
    return not (spec.is_kit_fn(f) and spec.is_printer(f))


def public(f):
    """Whether the function `f`'s exported form converts: it takes a `text`, or prints."""
    return spec.is_printer(f) or any(ty == "text" for _, ty in f.params)


def fn_t(builder, lib, params, ret):
    """The function type over the parameter types `params` returning `ret`, by the target library bound as `lib`'s
    `fn` (llvm `lib`, js `js`)."""
    return builder.call(
        builder.field(builder.use(lib), "fn"),
        builder.record(entry("params", builder.tuple(*params)), entry("ret", ret)),
    )


def printer_result(builder, union, call, text):
    """A fallible printer's exported result (spec.PRINTER_RESULT, the op value `union()`) of its `call`: `ok` with
    the printed `text` (evaluated once the call succeeded), else the call's error."""

    def result(variant, value):
        return builder.module_builder.as_(
            builder.call(builder.field(union(), variant), value), builder.field(union(), "type")
        )

    return builder.match_of(
        call,
        "__printed",
        None,
        builder.entry("ok", result("ok", text)),
        builder.entry("err", result("err", builder.use("__printed"))),
    )


# A `tzdb`'s index (tzdb_module.flat_lets): `TZDB_STRIDE` entries per name, its name's start and end in the names'
# bytes (from `TZDB_NAME`), then its TZif data's in the data's (from `TZDB_TZIF`).
TZDB_STRIDE = 4
TZDB_NAME = 0
TZDB_TZIF = 2


def tzdb_entry(builder, i, k, num):
    """The position in a `tzdb`'s index of the name `i`'s entry `k` (`i`: the target's index expression; `num(n)`
    the target's int constant `n`)."""
    return builder.module_builder.operator_add(builder.module_builder.operator_mul(i, num(TZDB_STRIDE)), num(k))


def ty_of(body, ty):
    """The target type of the type reference `ty`."""
    if spec.is_prim(ty) or spec.is_kit_type(ty):
        return body.prim(ty)
    if spec.is_ref(ty):
        return body.ref_type(spec.ref_inner(ty))
    if spec.is_shared(ty):
        return body.shared_type(spec.shared_inner(ty))
    if spec.is_option(ty):
        return body.option_type(spec.option_inner(ty))
    if spec.is_list(ty):
        return body.list_type(spec.list_inner(ty))
    if spec.is_enum(ty):
        return body.enum_type(ty)
    return body.struct(ty)


def op_value(builder, body, f, name):
    if name.startswith("t_"):
        return body.prim(name[2:])
    if name.startswith("s_"):
        return body.struct(name[2:])
    if name.startswith("rt_"):
        return body.ref_type(name[3:])
    if name == "e" or name.startswith("r_") or name.startswith("n_"):
        return body.union(name)
    if name.startswith("o_"):
        return body.option(name[2:])
    if name.startswith("ot_"):
        return body.option_type(name[3:])
    if name.startswith("l_"):
        return body.list_type(name[2:])
    if name.startswith("f_"):
        return body.fn(name[2:])
    if core.is_text_op(name):
        return body.text_const(core.text_of_op(name))
    assert name in [n for n, _ in f.params], (f.name, name)
    return body.param(name)


def core_call(builder, body, f, repr):
    """The call of `f`'s const function in its area's core module for the i128 representation `repr` (the kit's):
    the function's body, staged here (a kit function has none: the kit writes its body)."""
    assert not spec.is_kit_fn(f), f.name
    ops = [builder.entry(name, op_value(builder, body, f, name)) for name in core.ops(f, repr)]
    return builder.call(builder.field(body.core(spec.area_of(f)), core.export_name(f, repr)), builder.record(*ops))


def enums(kit):
    """(name, [(variant, payload ty or None)]) of every enum's union (`n_<enum>`) on the kit `kit`."""
    return [("n_" + n.name, [(v, n.payloads[v]) for v in n.variants]) for n in spec.enums_for(kit)]


def enums_by_name(kit):
    """{enum name: [(variant, payload ty or None)]} on the kit `kit`."""
    return {n.name: [(v, n.payloads[v]) for v in n.variants] for n in spec.enums_for(kit)}


# The payload of the target's string type (a public form's: each kit's `_union` makes it), in `unions`.
STRING = "__string"


def unions(kit):
    """(name, [(variant, payload ty or None)]) of the unions made after the structs on the kit `kit`: the error
    union `e`, then the result unions, then the result union of the fallible printers' public forms
    (spec.PRINTER_RESULT, whose `ok` is the target's string: `STRING`) when the kit builds one."""
    out = [("e", [(v.name, v.payload) for v in spec.errors_for(kit)])]
    for ty in spec.results_for(kit):
        out.append((spec.result_name(ty), [("ok", ty), ("err", "e")]))
    if spec.fallible_printers(kit):
        out.append((spec.PRINTER_RESULT, [("ok", STRING), ("err", "e")]))
    return out


def core_imports(builder, kit):
    """The bindings `jiff_<area>` of the core module of every area the kit `kit` builds."""
    return [
        builder.let("jiff_" + a, builder.import_local("jiff_" + a, core.file_of(a)))
        for a in table.AREAS
        if kit in table.kits_of(a)
    ]


def managed_bodies(builder, ret, struct, param):
    """{kit function: body} of the buffer and handle kit functions (spec.BUF_TYPES, spec.handle) where memory is
    managed (dynamic, js): a buffer is its text or bytes and a counted struct the struct, so each is the identity, but
    a handle's view, which makes the view struct of the owned one's fields (or yields its one field). `ret(x)`: the
    body returning `x`; `struct(name)`: the struct's type there; `param(name)`: a parameter."""
    v = param
    out = {
        "text_buf_of": lambda: ret(v("t")),
        "text_buf_text": lambda: ret(v("b")),
        "bytes_buf_of": lambda: ret(v("b")),
        "bytes_buf_bytes": lambda: ret(v("b")),
    }
    for h in spec.HANDLES.values():
        out[h.name + "_new"] = lambda: ret(v("value"))
        out[h.name + "_clone"] = lambda: ret(v("h"))
        if h.field is not None:
            out[h.name + "_view"] = lambda h=h: ret(builder.field(v("h"), h.field))
        else:
            out[h.name + "_view"] = lambda h=h: ret(
                builder.module_builder.as_(
                    builder.record(*[entry(n, builder.field(v("h"), n)) for n, _ in spec.struct_named(h.owned).fields]),
                    struct(h.view),
                )
            )
    return out
