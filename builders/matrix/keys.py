"""The keys of the matrix's key cases (spec.K_KEYS) as expressions: a key is a str, an int, a bool, UNIQ (a builtin
identity, the same constant in every stage), a tuple of keys or a Rec (a record of keys)."""

from collections import namedtuple

# A record key: its (key, value) pairs.
Rec = namedtuple("Rec", ["pairs"])


class _Uniq:
    def __repr__(self):
        return "UNIQ"


UNIQ = _Uniq()


def key_expr(e, key, staged=False):
    """The constant expression of the key `key`; `staged`: in code staged into a target's body, which has no
    builtins in scope (the unique is lowered in from the stage above)."""
    if key is UNIQ:
        return e.lower(e.mb.eval_aspect_drop_dynamic_id()) if staged else e.mb.eval_aspect_drop_dynamic_id()
    if isinstance(key, bool):
        return e.b(key)
    if isinstance(key, int):
        return e.n(key)
    if isinstance(key, str):
        return e.s(key)
    if isinstance(key, Rec):
        return e.mb.record([(key_expr(e, k, staged), key_expr(e, v, staged)) for k, v in key.pairs])
    if isinstance(key, tuple):
        return e.tup(*[key_expr(e, k, staged) for k in key])
    raise ValueError("key_expr: not a key " + repr(key))


def rec_of(e, pairs, staged=False):
    """A record literal of (key, value expression) pairs, the keys any keys."""
    return e.mb.record([(key_expr(e, k, staged), v) for k, v in pairs])
