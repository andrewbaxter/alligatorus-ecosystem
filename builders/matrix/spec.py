"""The target acceptance matrix (docs/target-matrix.md) as data: its cases, each case's checks and functions, and
the types each check runs over on a kit. The checks' code is in cases.py; nothing here imports a builder, so the
registry can list the matrix's modules from it.

A check runs once per op assignment of the set it runs over (`assignments`), with the ops:

    t           the type under test
    s, d        a conversion's source and destination types
    b           the target's bool type
    k           a number constant chosen with the type (the first value outside its range)
    <fn name>   a function the case declares
    <decl name> a type the case declares (Decl): a struct is its type, cast from a record literal; a union a
                record of its `type` and one constructor per variant (`U.v(payload) as U.type`, a variant without
                a payload taking `()`); an option a value with `some(v)` and `none(())`; an interface its type,
                whose fields are its methods (`S.m(x)` calls `m` on `x`); an implementation a value with
                `new(inner)`

A case's functions and declared types are defined once per type `t` a check uses them with. A negative case's checks and
functions may have a rejected form (`bad`): each assignment of each of its checks makes one module that must fail to
build, with every rejected form of the case in place of its accepted one; a module of the accepted forms (the case's
twin) must pass, so a rejection can't come from anything but the rejected form."""

from collections import namedtuple

from .keys import UNIQ, Rec

# The type sets a check runs over.
NUMERIC = "numeric"  # every numeric type
SIGNED = "signed"  # int and float
INTEGER = "integer"  # int and uint
UINT = "uint"
INT = "int"  # the signed integer types
FLOAT = "float"
FIRST = "first"  # the first int type: for checks about something other than the type
BOUNDED = "bounded"  # every integer type of at most 32 bits, with `k` the first value outside its range
PAIRS_WRAP = "pairs_wrap"  # distinct integer types
PAIRS_TO_FLOAT = "pairs_to_float"  # integer or float to a distinct float
PAIRS_TRUNC = "pairs_trunc"  # float to integer
PAIRS_WIDEN = "pairs_widen"  # a type to one holding every value of it: an operation over the two widens
PAIRS_MISMATCH = "pairs_mismatch"  # neither holds the other: signed with unsigned, an integer too wide for a float
PAIRS_NARROW_INT = "pairs_narrow_int"  # an integer type to the next narrower one of its category
PAIRS_NARROW_FLOAT = "pairs_narrow_float"  # a float to the next narrower one
ONCE = "once"

# `block`: statements ending in a yield, else one expression.
Check = namedtuple("Check", ["name", "over", "ops", "block", "bad"], defaults=[False])
# `params`: (name, "t" or "b"); `ret`: "t", "b" or None (no value); `calls`: the case's functions the body calls;
# `block`: the body returns itself, else it is the return value (or a statement, with no return value).
Fn = namedtuple("Fn", ["name", "params", "ret", "calls", "block", "bad"], defaults=[False])
# `kind`: STRUCT (`members`: (field, ref)), UNION ((variant, ref or None: no payload)), OPTION ((("some", ref),)),
# IFACE ((method, return ref): methods without arguments) or IMPL (an object of the inner type `inner`
# implementing the interface declaration `iface`, `members` its methods (name, None) with bodies
# `<case>_<impl>_<method>_body` staged over `t` and `inner`); a ref is "t", "b" or another declaration's name.
# A case's declarations are defined in order, each naming only earlier ones, except that any declaration may name a
# struct: every struct is declared by name before any declaration is defined, and given its fields in its place in
# the order (so an option of a struct, or of a struct naming the option in turn, can come first).
Decl = namedtuple("Decl", ["name", "kind", "members", "iface", "inner"], defaults=[None, None])
STRUCT = "struct"
UNION = "union"
OPTION = "option"
IFACE = "iface"
IMPL = "impl"
Case = namedtuple("Case", ["id", "title", "checks", "fns", "negative", "decls"], defaults=[(), False, ()])


def expr(name, over, ops=None, bad=False):
    return Check(name, over, ops if ops is not None else (["b"] if over == ONCE else ["t"]), False, bad)


def block(name, over, ops=None, bad=False):
    return Check(name, over, ops if ops is not None else (["b"] if over == ONCE else ["t", "b"]), True, bad)


_ONE = Fn("one", [("a", "t")], "t", [], False)
_P = Decl("P", STRUCT, [("x", "t"), ("y", "t")])
_Q = Decl("Q", STRUCT, [("p", "P"), ("z", "t")])
_U = Decl("U", UNION, [("num", "t"), ("none", None)])
_O = Decl("O", OPTION, [("some", "t")])
# Self-referential and mutually recursive: the options name the structs, declared before their fields are given.
_ON = Decl("ON", OPTION, [("some", "Node")])
_NODE = Decl("Node", STRUCT, [("v", "t"), ("next", "ON")])
_OA = Decl("OA", OPTION, [("some", "A")])
_OB = Decl("OB", OPTION, [("some", "B")])
_A = Decl("A", STRUCT, [("v", "t"), ("b", "OB")])
_B = Decl("B", STRUCT, [("v", "t"), ("a", "OA")])

# The key cases' keys: one of each kind (an int, a bool, a unique, a tuple, a record, a string).
K_KEYS = [3, True, UNIQ, (1, "a"), Rec(((("a"), 1), (True, "b"))), "s"]
_K = Decl("K", STRUCT, [(key, "t") for key in K_KEYS])
# A struct keyed 0 and 1: the shape of a pair (a tuple is the record of its indices).
_T2 = Decl("T2", STRUCT, [(0, "t"), (1, "t")])
# Declared apart from K and T2 with the same keys (listed in another order): distinct types of the same shape.
_K2 = Decl("K2", STRUCT, [(key, "t") for key in reversed(K_KEYS)])
_T2B = Decl("T2b", STRUCT, [(1, "t"), (0, "t")])
# A union whose variants are keyed by each kind of key, each with a payload.
_KU = Decl("KU", UNION, [(key, "t") for key in K_KEYS])

CASES = [
    Case(
        "n1", "const to each type", [expr("n1_eq", NUMERIC), expr("n1_ne", NUMERIC), block("n1_local", NUMERIC, ["t"])]
    ),
    Case(
        "n2",
        "+ - * and negate, grouped",
        [
            expr("n2_add", NUMERIC),
            expr("n2_sub", NUMERIC),
            expr("n2_mul", NUMERIC),
            expr("n2_neg", SIGNED),
            expr("n2_group_mul", NUMERIC),
            expr("n2_group_add", NUMERIC),
            expr("n2_sub_left", NUMERIC),
            expr("n2_sub_right", NUMERIC),
            expr("n2_neg_group", SIGNED),
        ],
    ),
    Case("n3", "exact division; integer division truncates", [expr("n3_div", NUMERIC), expr("n3_int", INTEGER)]),
    Case(
        "n4",
        "comparisons",
        [
            expr("n4_eq", NUMERIC),
            expr("n4_ne", NUMERIC),
            expr("n4_lt", NUMERIC),
            expr("n4_le", NUMERIC),
            expr("n4_gt", NUMERIC),
            expr("n4_ge", NUMERIC),
            expr("n4_not_lt", NUMERIC),
            expr("n4_le_lt", NUMERIC),
            expr("n4_ge_gt", NUMERIC),
            expr("n4_neg_lt", SIGNED),
            expr("n4_neg_gt", SIGNED),
            block("n4_cond", NUMERIC, ["t"]),
        ],
    ),
    Case(
        "n5",
        "conversions",
        [
            expr("n5_wrap", PAIRS_WRAP, ["s", "d"]),
            expr("n5_to_float", PAIRS_TO_FLOAT, ["s", "d"]),
            expr("n5_trunc", PAIRS_TRUNC, ["s", "d"]),
        ],
    ),
    Case(
        "n6",
        "float fractions",
        [
            expr("n6_const", FLOAT),
            expr("n6_add", FLOAT),
            expr("n6_div", FLOAT),
            expr("n6_lt", FLOAT),
            expr("n6_trunc", PAIRS_TRUNC, ["s", "d"]),
        ],
    ),
    Case(
        "n7",
        "mixed-type operations widen",
        [
            block("n7_add", PAIRS_WIDEN, ["s", "d"]),
            block("n7_sub", PAIRS_WIDEN, ["s", "d"]),
            expr("n7_lt", PAIRS_WIDEN, ["s", "d"]),
            block("n7_const", NUMERIC, ["t"]),
            block("n7_const_left", NUMERIC, ["t"]),
            block("n7_const_lt", NUMERIC, ["t"]),
        ],
    ),
    Case("i1", "remainder", [expr("i1_mod", INTEGER)]),
    Case(
        "i2",
        "bitwise",
        [expr("i2_and", INTEGER), expr("i2_or", INTEGER), expr("i2_xor", INTEGER), expr("i2_not", INT)],
    ),
    Case("i3", "shifts", [expr("i3_shl", INTEGER), expr("i3_shr", INTEGER), expr("i3_ushr", INTEGER)]),
    Case(
        "u1",
        "unsigned values above the signed range",
        [expr("u1_gt", UINT), expr("u1_div", UINT), expr("u1_shr", UINT), expr("u1_sub", UINT)],
    ),
    Case(
        "b1",
        "bool consts and equality",
        [expr("b1_true", ONCE), expr("b1_not_false", ONCE), expr("b1_eq", ONCE), expr("b1_ne", ONCE)],
    ),
    Case(
        "b2",
        "and, or, not, short-circuit",
        [
            expr("b2_and", ONCE),
            expr("b2_or", ONCE),
            expr("b2_not", ONCE),
            block("b2_and_skips", NUMERIC),
            block("b2_and_runs", NUMERIC),
            block("b2_or_skips", NUMERIC),
            block("b2_or_runs", NUMERIC),
        ],
    ),
    Case("b3", "mutable locals", [block("b3_set", NUMERIC, ["t"]), block("b3_bool", FIRST, ["t", "b"])]),
    Case(
        "c1",
        "if/else",
        [block("c1_valued", NUMERIC, ["t"]), block("c1_stmt", NUMERIC, ["t"]), block("c1_chain", NUMERIC, ["t"])],
    ),
    Case("c2", "loop left by a labeled return", [block("c2_loop", NUMERIC, ["t"])]),
    Case("c3", "skipping an iteration", [block("c3_skip", NUMERIC, ["t"])]),
    Case("c4", "nested loops, inner leaves outer", [block("c4_nested", NUMERIC, ["t"])]),
    Case("c5", "labeled block left with a value", [block("c5_block", NUMERIC, ["t"])]),
    Case(
        "c6",
        "early return from inside a loop",
        [expr("c6_find", NUMERIC, ["t", "find"])],
        [Fn("find", [("n", "t")], "t", [], False)],
    ),
    Case(
        "c7",
        "a valued `if` whose else arm never falls through: an `if` both of whose branches leave the function, a loop "
        "left only by a return",
        [
            expr("c7_near", NUMERIC, ["t", "leave"]),
            expr("c7_mid", NUMERIC, ["t", "leave"]),
            expr("c7_far", NUMERIC, ["t", "leave"]),
            expr("c7_loop_near", NUMERIC, ["t", "spin"]),
            expr("c7_loop_far", NUMERIC, ["t", "spin"]),
        ],
        [Fn("leave", [("n", "t")], "t", [], False), Fn("spin", [("n", "t")], "t", [], False)],
    ),
    Case(
        "f1",
        "functions of 0, 1 and 3 parameters, a bool parameter",
        [
            expr("f1_zero", NUMERIC, ["t", "zero"]),
            expr("f1_one", NUMERIC, ["t", "one"]),
            expr("f1_three", NUMERIC, ["t", "three"]),
            expr("f1_pick_true", NUMERIC, ["t", "pick"]),
            expr("f1_pick_false", NUMERIC, ["t", "pick"]),
        ],
        [
            Fn("zero", [], "t", [], False),
            _ONE,
            Fn("three", [("a", "t"), ("b2", "t"), ("c", "t")], "t", [], False),
            Fn("pick", [("c", "b"), ("a", "t")], "t", [], False),
        ],
    ),
    Case(
        "f2",
        "a function with no return value",
        [block("f2_call", NUMERIC, ["t", "noop"])],
        [Fn("noop", [("a", "t")], None, [], True)],
    ),
    Case(
        "f3", "recursion", [expr("f3_fact", NUMERIC, ["t", "fact"])], [Fn("fact", [("n", "t")], "t", ["fact"], False)]
    ),
    Case(
        "f4",
        "mutual recursion",
        [expr("f4_even", NUMERIC, ["t", "even"]), expr("f4_odd", NUMERIC, ["t", "odd"])],
        [Fn("even", [("n", "t")], "b", ["odd"], False), Fn("odd", [("n", "t")], "b", ["even"], False)],
    ),
    Case("d1", "a struct: construct, read fields", [block("d1_read", NUMERIC, ["t", "P"])], decls=[_P]),
    Case("d2", "a nested struct", [block("d2_nested", NUMERIC, ["t", "P", "Q"])], decls=[_P, _Q]),
    Case(
        "d3",
        "a struct passed to and returned from a function",
        [expr("d3_swap", NUMERIC, ["t", "P", "swap"])],
        [Fn("swap", [("p", "P")], "P", [], False)],
        decls=[_P],
    ),
    Case("d4", "a struct field assigned", [block("d4_set", NUMERIC, ["t", "P"])], decls=[_P]),
    Case("d5", "a tuple: construct, read components", [block("d5_tuple", NUMERIC, ["t"])]),
    Case("k1", "a binding named by each kind of key", [block("k1_bind", NUMERIC, ["t"])]),
    Case(
        "k2",
        "a struct whose fields are keyed by each kind of key: construct, read, assign",
        [block("k2_fields", NUMERIC, ["t", "K"])],
        decls=[_K],
    ),
    Case(
        "k3",
        "a tuple is the record of its indices: a tuple and a record keyed 0, 1 make the same struct",
        [block("k3_tuple", NUMERIC, ["t", "T2"])],
        decls=[_T2],
    ),
    Case(
        "k4",
        "a struct converts to another struct with the same keys, field by field (through its record view)",
        [block("k4_convert", NUMERIC, ["t", "K", "K2", "T2", "T2b"])],
        decls=[_K, _K2, _T2, _T2B],
    ),
    Case(
        "k5",
        "a struct keyed 0, 1 as a call's argument: one parameter takes it whole, two take its elements",
        [block("k5_call", NUMERIC, ["t", "T2", "first", "add"])],
        [Fn("first", [("p", "T2")], "t", [], False), Fn("add", [("a", "t"), ("b", "t")], "t", [], False)],
        decls=[_T2],
    ),
    Case(
        "k6",
        "a union whose variants are keyed by each kind of key: construct each, match it",
        [block("k6_union", NUMERIC, ["t", "KU"])],
        decls=[_KU],
    ),
    Case(
        "d6",
        "a union: variants with and without a payload, match",
        [block("d6_payload", NUMERIC, ["t", "U"]), block("d6_empty", NUMERIC, ["t", "U"])],
        decls=[_U],
    ),
    Case(
        "d7",
        "an option: some, none, match",
        [block("d7_some", NUMERIC, ["t", "O"]), block("d7_none", NUMERIC, ["t", "O"])],
        decls=[_O],
    ),
    Case(
        "d10",
        "an option made of a field of a struct local, matched where it is made and where a function returns it",
        [block("d10_local", NUMERIC, ["t", "P", "O"]), block("d10_returned", NUMERIC, ["t", "O", "some_x"])],
        [Fn("some_x", [("a", "t")], "O", [], False)],
        decls=[_P, _O],
    ),
    Case(
        "d8",
        "a self-referential type: a list of three nodes, summed by walking it",
        [block("d8_sum", NUMERIC, ["t", "Node", "ON"])],
        decls=[_ON, _NODE],
    ),
    Case(
        "d9",
        "mutually recursive types, walked across",
        [block("d9_walk", NUMERIC, ["t", "A", "OB", "B", "OA"])],
        decls=[_OA, _OB, _A, _B],
    ),
    Case(
        "o1",
        "an interface with two implementations, called through the interface",
        [expr("o1_twice", NUMERIC, ["t", "S", "A", "B"]), expr("o1_plus", NUMERIC, ["t", "S", "A", "B"])],
        decls=[
            Decl("S", IFACE, [("val", "t")]),
            Decl("A", IMPL, [("val", None)], iface="S", inner="t"),
            Decl("B", IMPL, [("val", None)], iface="S", inner="t"),
        ],
    ),
    Case("x1", "non-integral const to an integer type", [expr("x1_frac", INTEGER, bad=True)], negative=True),
    Case("x2", "negative const to an unsigned type", [expr("x2_neg", UINT, bad=True)], negative=True),
    Case(
        "x3",
        "const of the wrong kind",
        [expr("x3_bool", NUMERIC, bad=True), expr("x3_str", NUMERIC, bad=True), expr("x3_num_bool", ONCE, bad=True)],
        negative=True,
    ),
    Case(
        "x4",
        "binary operator on mismatched types",
        [
            expr("x4_add", PAIRS_MISMATCH, ["s", "d"], bad=True),
            expr("x4_eq", PAIRS_MISMATCH, ["s", "d"], bad=True),
            expr("x4_lt", PAIRS_MISMATCH, ["s", "d"], bad=True),
            expr("x4_bool", FIRST, ["t"], bad=True),
            expr("x4_frac", INTEGER, bad=True),
            expr("x4_range", BOUNDED, ["t", "k"], bad=True),
        ],
        negative=True,
    ),
    Case(
        "x5", "argument of the wrong type", [expr("x5_arg", FIRST, ["t", "b", "one"], bad=True)], [_ONE], negative=True
    ),
    Case("x6", "wrong argument count", [expr("x6_count", FIRST, ["t", "one"], bad=True)], [_ONE], negative=True),
    Case(
        "x7",
        "return value of the wrong type",
        [expr("x7_ret", FIRST, ["t", "r"])],
        [Fn("r", [], "t", [], False, bad=True)],
        negative=True,
    ),
    Case(
        "x8",
        "struct literal with a missing, an unknown or a wrongly typed field",
        [
            expr("x8_missing", FIRST, ["t", "P"], bad=True),
            expr("x8_unknown", FIRST, ["t", "P"], bad=True),
            expr("x8_type", FIRST, ["t", "P"], bad=True),
        ],
        negative=True,
        decls=[_P],
    ),
    Case("x9", "reading an unknown field", [expr("x9_field", FIRST, ["t", "P"], bad=True)], negative=True, decls=[_P]),
    Case(
        "x10",
        "constructing an unknown union variant",
        [block("x10_variant", FIRST, ["t", "U"], bad=True)],
        negative=True,
        decls=[_U],
    ),
    Case("x11", "non-exhaustive match", [block("x11_match", FIRST, ["t", "U"], bad=True)], negative=True, decls=[_U]),
    Case("x12", "non-bool if condition", [block("x12_cond", FIRST, ["t"], bad=True)], negative=True),
    Case("x13", "valued if without else", [block("x13_no_else", FIRST, ["t"], bad=True)], negative=True),
    Case(
        "x14",
        "implicit narrowing of a run-time value",
        [
            block("x14_int", PAIRS_NARROW_INT, ["s", "d"], bad=True),
            block("x14_float", PAIRS_NARROW_FLOAT, ["s", "d"], bad=True),
        ],
        negative=True,
    ),
    Case(
        "x15",
        "const outside the type's range",
        [expr("x15_range", BOUNDED, ["t", "k"], bad=True)],
        negative=True,
    ),
    Case(
        "x16",
        "a value of the wrong type assigned to a local",
        [block("x16_set", FIRST, ["t"], bad=True)],
        negative=True,
    ),
]

CASE_IDS = [c.id for c in CASES]


def case(case_id):
    for c in CASES:
        if c.id == case_id:
            return c
    raise KeyError(case_id)


def checks():
    return [c for case_ in CASES for c in case_.checks]


def assignments(kit, over):
    """The op assignments, lists of (op, type name or, for `k`, number), a check runs with on `kit` (a kits.Kit: its
    `types`, and `bits`: the width of each numeric type, an integer's None when unbounded)."""
    types = kit.types
    ints = types["int"] + types["uint"]
    floats = types["float"]
    if over == NUMERIC:
        return [[("t", n)] for n in ints + floats]
    if over == SIGNED:
        return [[("t", n)] for n in types["int"] + floats]
    if over == INTEGER:
        return [[("t", n)] for n in ints]
    if over == UINT:
        return [[("t", n)] for n in types["uint"]]
    if over == INT:
        return [[("t", n)] for n in types["int"]]
    if over == FLOAT:
        return [[("t", n)] for n in floats]
    if over == BOUNDED:
        # Number literals are doubles: a value past a 64-bit range has no literal, so wider types have no check.
        out = []
        for category, signed in [("int", True), ("uint", False)]:
            for n in types[category]:
                bits = kit.bits[n]
                if bits is not None and bits <= 32:
                    out.append([("t", n), ("k", 2 ** (bits - 1 if signed else bits))])
        return out
    if over == FIRST:
        return [[("t", types["int"][0])]]
    if over == PAIRS_WRAP:
        return [[("s", s), ("d", d)] for s in ints for d in ints if s != d]
    if over == PAIRS_TO_FLOAT:
        return [[("s", s), ("d", d)] for s in ints + floats for d in floats if s != d]
    if over == PAIRS_TRUNC:
        return [[("s", s), ("d", d)] for s in floats for d in ints]
    if over == PAIRS_WIDEN:
        return [[("s", s), ("d", d)] for s in ints + floats for d in ints + floats if s != d and _holds(kit, d, s)]
    if over == PAIRS_MISMATCH:
        # Signed with unsigned (also the unsigned one narrower, which an assignment would widen), and per float the
        # first type of each integer category too wide for it.
        sign_pairs = [(types["int"][:1], types["uint"][:1]), (types["uint"][:1], types["int"][1:2])]
        signs = [(a[0], b[0]) for a, b in sign_pairs if a and b]
        lossy = [
            (next(n for n in types[c] if not _holds(kit, d, n)), d)
            for d in floats
            for c in ["int", "uint"]
            if any(not _holds(kit, d, n) for n in types[c])
        ]
        return [[("s", s), ("d", d)] for s, d in signs + lossy]
    if over == PAIRS_NARROW_INT:
        return [[("s", ns[i + 1]), ("d", ns[i])] for ns in [types["int"], types["uint"]] for i in range(len(ns) - 1)]
    if over == PAIRS_NARROW_FLOAT:
        return [[("s", floats[i + 1]), ("d", floats[i])] for i in range(len(floats) - 1)]
    if over == ONCE:
        return [[]]
    raise AssertionError(over)


def _holds(kit, d, s):
    """Whether the type `d` holds every value of the type `s` (an operation over the two widens to `d`): integers
    of one category, `s` no wider; floats, `s` no wider; an integer into a float of at least twice its width (its
    mantissa holds it: 16 bits into 32, 32 into 64)."""
    types = kit.types
    floats = types["float"]
    sb, db = kit.bits[s], kit.bits[d]
    if d in floats:
        return sb <= db if s in floats else sb is not None and 2 * sb <= db
    same = any(s in types[c] and d in types[c] for c in ["int", "uint"])
    return same and sb is not None and db is not None and sb <= db


def assignment_name(assignment):
    return "-".join(n for _, n in assignment if isinstance(n, str))
