"""The keys of the matrix's key cases (spec.SAMPLE_KEYS) as expressions: a key is a str, an int, a bool, UNIQUE (a
builtin identity, the same constant in every stage), a tuple of keys or a RecordKey (a record of keys)."""

from collections import namedtuple

# A record key: its (key, value) pairs.
RecordKey = namedtuple("RecordKey", ["pairs"])


class _Unique:
    def __repr__(self):
        return "UNIQUE"


UNIQUE = _Unique()


def key_expression(builder, key, staged=False):
    """The constant expression of the key `key`; `staged`: in code staged into a target's body, which has no
    builtins in scope (the unique is lowered in from the stage above)."""
    if key is UNIQUE:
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
    if isinstance(key, RecordKey):
        return builder.module_builder.record(
            [
                (key_expression(builder, inner_key, staged), key_expression(builder, inner_value, staged))
                for inner_key, inner_value in key.pairs
            ]
        )
    if isinstance(key, tuple):
        return builder.tuple(*[key_expression(builder, inner_key, staged) for inner_key in key])
    raise ValueError("key_expression: not a key " + repr(key))


def record_of(builder, pairs, staged=False):
    """A record literal of (key, value expression) pairs, the keys any keys."""
    return builder.module_builder.record([(key_expression(builder, key, staged), value) for key, value in pairs])
