"""The error a compress module throws, shared by its builders: a record `error {kind, offset}`, `kind` a union
(`error_kind`) with a variant per failure carrying what that failure knows (a record `error_kind_<kind>`), `offset` the
input byte the reader had reached. `declare` makes the types, `throw` an expression throwing one, `functions` the
`kind_name(kind)` -> str and `error_text(error)` -> str functions (declared ahead by the module), `export` the
`error` record a module returns: `{type, kind_type, kind_name, text}`."""

from ..source_builder import entry


def declare(builder, library, top, kinds):
    """`kinds`: kind name -> list of (field name, type expression) of its payload."""
    library.record(top, "error")
    library.union(top, "error_kind")
    for kind, fields in kinds.items():
        library.record(top, "error_kind_" + kind)
        library.implement(top, "error_kind_" + kind, *[entry(name, type_) for name, type_ in fields])
        library.variant(top, "error_kind", kind, "error_kind_" + kind)
    library.implement(
        top, "error", entry("kind", library.union_type("error_kind")), entry("offset", library.int_type())
    )


def kind(builder, library, name, **fields):
    """The kind value `name` with its payload `fields`."""
    return library.union_value(
        "error_kind", name, library.make("error_kind_" + name, *[entry(name, value) for name, value in fields.items()])
    )


def throw(builder, library, name, offset, **fields):
    """Throws the error `name` (with its payload `fields`) at the input offset `offset`."""
    return builder.module_builder.throw_(
        library.make("error", entry("kind", kind(builder, library, name, **fields)), entry("offset", offset))
    )


def functions(builder, library, top, texts):
    """`texts`: kind name -> the parts of its description, reading the payload as `__payload`."""
    library.define_function(
        top,
        "kind_name",
        library.union_type("error_kind"),
        library.string_type(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__payload",
                    None,
                    *[entry(name, builder.string_constant(name)) for name in texts]
                )
            )
        ),
    )
    library.define_function(
        top,
        "error_text",
        library.record_type("error"),
        library.string_type(),
        builder.sequence(
            builder.let(
                "__text",
                builder.match_of(
                    builder.field(builder.use("arg"), "kind"),
                    "__payload",
                    None,
                    *[entry(name, builder.concatenate(*parts)) for name, parts in texts.items()]
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.use("__text"),
                    builder.string(" at offset "),
                    builder.to_string(builder.field(builder.use("arg"), "offset")),
                )
            ),
        ),
    )


def export(builder, library):
    return builder.record(
        entry("type", library.record_type("error")),
        entry("kind_type", library.union_type("error_kind")),
        entry("kind_name", builder.use("kind_name")),
        entry("text", builder.use("error_text")),
    )
