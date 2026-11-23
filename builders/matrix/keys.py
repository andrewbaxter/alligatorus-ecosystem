"""The keys of the matrix's key cases (spec.K_KEYS) as expressions: a key is a str, an int, a bool, UNIQ (a builtin
identity, the same constant in every stage), a tuple of keys or a Rec (a record of keys)."""

from collections import namedtuple

# A record key: its (key, value) pairs.
Rec = namedtuple("Rec", ["pairs"])


class _Uniq:
    def __repr__(self):
        return "UNIQ"


UNIQ = _Uniq()


def key_expr(builder, key, staged=False):
    """The constant expression of the key `key`; `staged`: in code staged into a target's body, which has no
    builtins in scope (the unique is lowered in from the stage above)."""
    if key is UNIQ:
        return (
            builder.lower(builder.module_builder.eval_aspect_drop_dynamic_id())
            if staged
            else builder.module_builder.eval_aspect_drop_dynamic_id()
        )
    if isinstance(key, bool):
        return builder.boolean(key)
    if isinstance(key, int):
        return builder.number(key)
    if isinstance(key, str):
        return builder.string(key)
    if isinstance(key, Rec):
        return builder.module_builder.record(
            [(key_expr(builder, k, staged), key_expr(builder, v, staged)) for k, v in key.pairs]
        )
    if isinstance(key, tuple):
        return builder.tuple(*[key_expr(builder, k, staged) for k in key])
    raise ValueError("key_expr: not a key " + repr(key))


def rec_of(builder, pairs, staged=False):
    """A record literal of (key, value expression) pairs, the keys any keys."""
    return builder.module_builder.record([(key_expr(builder, k, staged), v) for k, v in pairs])
