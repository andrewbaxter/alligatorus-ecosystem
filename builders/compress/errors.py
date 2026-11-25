"""The error a compress module throws, shared by its builders: a record `err {kind, offset}`, `kind` a union
(`ekind`) with a variant per failure carrying what that failure knows (a record `ek_<kind>`), `offset` the input
byte the reader had reached. `declare` makes the types, `throw` an expression throwing one, `functions` the
`kind_name(kind)` -> str and `error_text(err)` -> str functions (declared ahead by the module), `export` the
`error` record a module returns: `{type, kind_type, kind_name, text}`."""

from ..source_builder import entry


def declare(builder, L, top, kinds):
    """`kinds`: kind name -> list of (field name, type expression) of its payload."""
    L.record(top, "err")
    L.union(top, "error_kind")
    for kind, fields in kinds.items():
        L.record(top, "ek_" + kind)
        L.implement(top, "ek_" + kind, *[entry(name, type_) for name, type_ in fields])
        L.variant(top, "error_kind", kind, "ek_" + kind)
    L.implement(top, "err", entry("kind", L.union_type("error_kind")), entry("offset", L.int_type()))


def kind(builder, L, name, **fields):
    """The kind value `name` with its payload `fields`."""
    return L.union_value("error_kind", name, L.make("ek_" + name, *[entry(k, v) for k, v in fields.items()]))


def throw(builder, L, name, offset, **fields):
    """Throws the error `name` (with its payload `fields`) at the input offset `offset`."""
    return builder.module_builder.throw_(
        L.make("err", entry("kind", kind(builder, L, name, **fields)), entry("offset", offset))
    )


def functions(builder, L, top, texts):
    """`texts`: kind name -> the parts of its description, reading the payload as `__k`."""
    L.define_function(
        top,
        "kind_name",
        L.union_type("error_kind"),
        L.string_type(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"), "__k", None, *[entry(name, builder.string_constant(name)) for name in texts]
                )
            )
        ),
    )
    L.define_function(
        top,
        "error_text",
        L.record_type("err"),
        L.string_type(),
        builder.sequence(
            builder.let(
                "__t",
                builder.match_of(
                    builder.field(builder.use("arg"), "kind"),
                    "__k",
                    None,
                    *[entry(name, builder.concatenate(*parts)) for name, parts in texts.items()]
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.use("__t"),
                    builder.string(" at offset "),
                    builder.to_string(builder.field(builder.use("arg"), "offset")),
                )
            ),
        ),
    )


def export(builder, L):
    return builder.record(
        entry("type", L.record_type("err")),
        entry("kind_type", L.union_type("error_kind")),
        entry("kind_name", builder.use("kind_name")),
        entry("text", builder.use("error_text")),
    )
