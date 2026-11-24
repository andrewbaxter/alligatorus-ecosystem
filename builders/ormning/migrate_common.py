"""Migration-part builders shared by the good-ormning dialects (statement text, graph node descriptions)."""

from .common import tokens_push_identifier, new_tokens, tokens_push
from .schema_common import graph_id


def comma_identifiers(library, tokens, list_, name, id_of):
    """`a, b, c` identifiers (`id_of(x)` of each element) into the tokens `tokens`."""
    builder = library.builder
    return builder.sequence(
        library.cell(name + "_first", library.true()),
        library.each(
            list_,
            name,
            library.if_(library.not_(library.cell_value(name + "_first")), tokens_push(library, tokens, ",")),
            library.cell_set(name + "_first", library.false()),
            tokens_push_identifier(library, tokens, id_of(builder.use(name))),
        ),
    )


def statement(library, push_statement, *pieces):
    """A statement from pieces (pushed by `push_statement(tokens)`): strings are `s`, ("id", expr) identifiers, ("s",
    expr) computed text."""
    builder = library.builder
    out = [builder.let("tokens", new_tokens(library))]
    for piece in pieces:
        if isinstance(piece, tuple):
            out.append(library.call_method(builder.use("tokens"), piece[0], piece[1]))
        else:
            out.append(tokens_push(library, builder.use("tokens"), piece))
    out.append(push_statement(builder.use("tokens")))
    return builder.sequence(*out)


def describe(library, node):
    """The node `node`'s description in messages."""
    builder = library.builder
    return library.match(
        node,
        "described",
        [
            (
                "table",
                library.concatenate(
                    "table ", library.accessor(library.accessor(builder.use("described"), "def"), "id")
                ),
            ),
            (
                "field",
                library.concatenate(
                    "field ",
                    builder.field(builder.use("described"), "table_id"),
                    ".",
                    library.accessor(builder.field(builder.use("described"), "def"), "id"),
                ),
            ),
            (
                "constraint",
                library.concatenate(
                    "constraint ",
                    builder.field(builder.use("described"), "table_id"),
                    ".",
                    library.accessor(builder.field(builder.use("described"), "def"), "id"),
                ),
            ),
            (
                "index",
                library.concatenate(
                    "index ",
                    builder.field(builder.use("described"), "table_id"),
                    ".",
                    library.accessor(builder.field(builder.use("described"), "def"), "id"),
                ),
            ),
        ],
    )


def child_renamed(library, node, kind_digit):
    """The pre-rename graph id of the child node `node` (of the kind `kind_digit`), if it or its table was renamed."""
    builder = library.builder
    definition = builder.field(node, "def")
    return library.if_value(
        library.or_(
            library.is_some(builder.field(node, "table_renamed_from")),
            library.is_some(library.accessor(definition, "renamed_from")),
        ),
        library.some(
            "str",
            graph_id(
                library,
                kind_digit,
                library.option_or(
                    builder.field(node, "table_renamed_from"), "table_renamed_from", builder.field(node, "table_id")
                ),
                library.option_or(
                    library.accessor(definition, "renamed_from"), "renamed_from", library.accessor(definition, "id")
                ),
            ),
        ),
        library.none("str"),
    )
