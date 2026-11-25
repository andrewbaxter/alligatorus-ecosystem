"""The error a compress module throws, shared by its builders: a record `err {kind, offset}`, `kind` a union
(`ekind`) with a variant per failure carrying what that failure knows (a record `ek_<kind>`), `offset` the input
byte the reader had reached. `declare` makes the types, `throw` an expression throwing one, `functions` the
`kind_name(kind)` -> str and `error_text(err)` -> str functions (declared ahead by the module), `export` the
`error` record a module returns: `{type, kind_type, kind_name, text}`."""

from ..eco_mb import p


def declare(e, L, top, kinds):
    """`kinds`: kind name -> list of (field name, type expression) of its payload."""
    L.record(top, "err")
    L.union(top, "ekind")
    for kind, fields in kinds.items():
        L.record(top, "ek_" + kind)
        L.impl(top, "ek_" + kind, *[p(name, type_) for name, type_ in fields])
        L.variant(top, "ekind", kind, "ek_" + kind)
    L.impl(top, "err", p("kind", L.UT("ekind")), p("offset", L.int_t()))


def kind(e, L, name, **fields):
    """The kind value `name` with its payload `fields`."""
    return L.uv("ekind", name, L.mk("ek_" + name, *[p(k, v) for k, v in fields.items()]))


def throw(e, L, name, offset, **fields):
    """Throws the error `name` (with its payload `fields`) at the input offset `offset`."""
    return e.mb.throw_(L.mk("err", p("kind", kind(e, L, name, **fields)), p("offset", offset)))


def functions(e, L, top, texts):
    """`texts`: kind name -> the parts of its description, reading the payload as `__k`."""
    L.func(
        top,
        "kind_name",
        L.UT("ekind"),
        L.str_t(),
        e.seq(e.ret(e.match_of(e.v("arg"), "__k", None, *[p(name, e.dstr(name)) for name in texts]))),
    )
    L.func(
        top,
        "error_text",
        L.T("err"),
        L.str_t(),
        e.seq(
            e.let(
                "__t",
                e.match_of(
                    e.fld(e.v("arg"), "kind"), "__k", None, *[p(name, e.cat(*parts)) for name, parts in texts.items()]
                ),
            ),
            e.ret(e.cat(e.v("__t"), e.s(" at offset "), e.to_str(e.fld(e.v("arg"), "offset")))),
        ),
    )


def export(e, L):
    return e.rec(
        p("type", L.T("err")),
        p("kind_type", L.UT("ekind")),
        p("kind_name", e.v("kind_name")),
        p("text", e.v("error_text")),
    )
