"""The target acceptance matrix (docs/target-matrix.md) as data: its cases, each case's checks and functions, and
the types each check runs over on a kit. The checks' code is in cases.py; nothing here imports a builder, so the
registry can list the matrix's modules from it.

A check runs once per operand assignment of the set it runs over (`assignments`), with the operands:

    type                the type under test
    source, destination a conversion's source and destination types
    boolean             the target's bool type
    constant            a number constant chosen with the type (the first value outside its range)
    <function name>     a function the case declares
    <declaration name>  a type the case declares (Declaration): a struct is its type, cast from a record literal; a
    union a
                        record of its `type` and one constructor per variant (`U.v(payload) as U.type`, a variant
                        without a payload taking `()`); an option a value with `some(v)` and `none(())`; an interface
                        its type, whose fields are its methods (`S.m(x)` calls `m` on `x`); an implementation a value
                        with `new(inner)`

A case's functions and declared types are defined once per type `type` a check uses them with. A negative case's checks
and functions may have a rejected form (`bad`): each assignment of each of its checks makes one module that must fail to
build, with every rejected form of the case in place of its accepted one; a module of the accepted forms (the case's
twin) must pass, so a rejection can't come from anything but the rejected form."""

from collections import namedtuple

from .keys import UNIQUE, RecordKey

# The type sets a check runs over.
NUMERIC = "numeric"  # every numeric type
SIGNED = "signed"  # int and float
INTEGER = "integer"  # int and uint
UINT = "uint"
INT = "int"  # the signed integer types
FLOAT = "float"
FIRST = "first"  # the first int type: for checks about something other than the type
BOUNDED = "bounded"  # every integer type of at most 32 bits, with `constant` the first value outside its range
PAIRS_WRAP = "pairs_wrap"  # distinct integer types
PAIRS_TO_FLOAT = "pairs_to_float"  # integer or float to a distinct float
PAIRS_TRUNCATE = "pairs_truncate"  # float to integer
PAIRS_WIDEN = "pairs_widen"  # a type to one holding every value of it: an operation over the two widens
PAIRS_MISMATCH = "pairs_mismatch"  # neither holds the other: signed with unsigned, an integer too wide for a float
PAIRS_NARROW_INT = "pairs_narrow_int"  # an integer type to the next narrower one of its category
PAIRS_NARROW_FLOAT = "pairs_narrow_float"  # a float to the next narrower one
ONCE = "once"

# `block`: statements ending in a yield, else one expression.
Check = namedtuple("Check", ["name", "over", "operands", "block", "bad"], defaults=[False])
# `parameters`: (name, "type" or "boolean"); `return_type`: "type", "boolean" or None (no value); `calls`: the case's
# functions the body calls; `block`: the body returns itself, else it is the return value (or a statement, with no
# return value).
Function = namedtuple("Function", ["name", "parameters", "return_type", "calls", "block", "bad"], defaults=[False])
# `kind`: STRUCT (`members`: (field, ref)), UNION ((variant, ref or None: no payload)), OPTION ((("some", ref),)),
# INTERFACE ((method, return ref): methods without arguments) or IMPLEMENTATION (an object of the inner type `inner`
# implementing the interface declaration `interface`, `members` its methods (name, None) with bodies
# `<case>_<implementation>_<method>_body` staged over `type` and `inner`); a ref is "type", "boolean" or another
# declaration's name. A case's declarations are defined in order, each naming only earlier ones, except that any
# declaration may name a struct: every struct is declared by name before any declaration is defined, and given its
# fields in its place in the order (so an option of a struct, or of a struct naming the option in turn, can come first).
Declaration = namedtuple("Declaration", ["name", "kind", "members", "interface", "inner"], defaults=[None, None])
STRUCT = "struct"
UNION = "union"
OPTION = "option"
INTERFACE = "interface"
IMPLEMENTATION = "implementation"
Case = namedtuple("Case", ["id", "title", "checks", "functions", "negative", "declarations"], defaults=[(), False, ()])


def expression(name, over, operands=None, bad=False):
    return Check(
        name, over, operands if operands is not None else (["boolean"] if over == ONCE else ["type"]), False, bad
    )


def block(name, over, operands=None, bad=False):
    return Check(
        name,
        over,
        operands if operands is not None else (["boolean"] if over == ONCE else ["type", "boolean"]),
        True,
        bad,
    )


_ONE = Function("one", [("value", "type")], "type", [], False)
_POINT = Declaration("point", STRUCT, [("horizontal", "type"), ("vertical", "type")])
_NESTED = Declaration("nested", STRUCT, [("point", "point"), ("depth", "type")])
_CHOICE = Declaration("choice", UNION, [("number", "type"), ("none", None)])
_OPTIONAL = Declaration("optional", OPTION, [("some", "type")])
# Self-referential and mutually recursive: the options name the structs, declared before their fields are given.
_OPTIONAL_NODE = Declaration("optional_node", OPTION, [("some", "node")])
_NODE = Declaration("node", STRUCT, [("value", "type"), ("next", "optional_node")])
_OPTIONAL_ALPHA = Declaration("optional_alpha", OPTION, [("some", "alpha")])
_OPTIONAL_BETA = Declaration("optional_beta", OPTION, [("some", "beta")])
_ALPHA = Declaration("alpha", STRUCT, [("value", "type"), ("beta", "optional_beta")])
_BETA = Declaration("beta", STRUCT, [("value", "type"), ("alpha", "optional_alpha")])

# The key cases' keys: one of each kind (an int, a bool, a unique, a tuple, a record, a string).
SAMPLE_KEYS = [3, True, UNIQUE, (1, "alpha"), RecordKey(((("alpha"), 1), (True, "beta"))), "word"]
_KEYED = Declaration("keyed", STRUCT, [(key, "type") for key in SAMPLE_KEYS])
# A struct keyed 0 and 1: the shape of a pair (a tuple is the record of its indices).
_PAIR = Declaration("pair", STRUCT, [(0, "type"), (1, "type")])
# Declared apart from `keyed` and `pair` with the same keys (listed in another order): distinct types of the same shape.
_KEYED_REORDERED = Declaration("keyed_reordered", STRUCT, [(key, "type") for key in reversed(SAMPLE_KEYS)])
_PAIR_REORDERED = Declaration("pair_reordered", STRUCT, [(1, "type"), (0, "type")])
# A union whose variants are keyed by each kind of key, each with a payload.
_KEYED_UNION = Declaration("keyed_union", UNION, [(key, "type") for key in SAMPLE_KEYS])

CASES = [
    Case(
        "n1",
        "const to each type",
        [expression("n1_eq", NUMERIC), expression("n1_ne", NUMERIC), block("n1_local", NUMERIC, ["type"])],
    ),
    Case(
        "n2",
        "+ - * and negate, grouped",
        [
            expression("n2_add", NUMERIC),
            expression("n2_sub", NUMERIC),
            expression("n2_mul", NUMERIC),
            expression("n2_neg", SIGNED),
            expression("n2_group_mul", NUMERIC),
            expression("n2_group_add", NUMERIC),
            expression("n2_sub_left", NUMERIC),
            expression("n2_sub_right", NUMERIC),
            expression("n2_neg_group", SIGNED),
        ],
    ),
    Case(
        "n3",
        "exact division; integer division truncates",
        [expression("n3_div", NUMERIC), expression("n3_int", INTEGER)],
    ),
    Case(
        "n4",
        "comparisons",
        [
            expression("n4_eq", NUMERIC),
            expression("n4_ne", NUMERIC),
            expression("n4_lt", NUMERIC),
            expression("n4_le", NUMERIC),
            expression("n4_gt", NUMERIC),
            expression("n4_ge", NUMERIC),
            expression("n4_not_lt", NUMERIC),
            expression("n4_le_lt", NUMERIC),
            expression("n4_ge_gt", NUMERIC),
            expression("n4_neg_lt", SIGNED),
            expression("n4_neg_gt", SIGNED),
            block("n4_condition", NUMERIC, ["type"]),
        ],
    ),
    Case(
        "n5",
        "conversions",
        [
            expression("n5_wrap", PAIRS_WRAP, ["source", "destination"]),
            expression("n5_to_float", PAIRS_TO_FLOAT, ["source", "destination"]),
            expression("n5_trunc", PAIRS_TRUNCATE, ["source", "destination"]),
        ],
    ),
    Case(
        "n6",
        "float fractions",
        [
            expression("n6_const", FLOAT),
            expression("n6_add", FLOAT),
            expression("n6_div", FLOAT),
            expression("n6_lt", FLOAT),
            expression("n6_trunc", PAIRS_TRUNCATE, ["source", "destination"]),
        ],
    ),
    Case(
        "n7",
        "mixed-type operations widen",
        [
            block("n7_add", PAIRS_WIDEN, ["source", "destination"]),
            block("n7_sub", PAIRS_WIDEN, ["source", "destination"]),
            expression("n7_lt", PAIRS_WIDEN, ["source", "destination"]),
            block("n7_const", NUMERIC, ["type"]),
            block("n7_const_left", NUMERIC, ["type"]),
            block("n7_const_lt", NUMERIC, ["type"]),
        ],
    ),
    Case("i1", "remainder", [expression("i1_mod", INTEGER)]),
    Case(
        "i2",
        "bitwise",
        [
            expression("i2_and", INTEGER),
            expression("i2_or", INTEGER),
            expression("i2_xor", INTEGER),
            expression("i2_not", INT),
        ],
    ),
    Case(
        "i3", "shifts", [expression("i3_shl", INTEGER), expression("i3_shr", INTEGER), expression("i3_ushr", INTEGER)]
    ),
    Case(
        "u1",
        "unsigned values above the signed range",
        [expression("u1_gt", UINT), expression("u1_div", UINT), expression("u1_shr", UINT), expression("u1_sub", UINT)],
    ),
    Case(
        "b1",
        "bool consts and equality",
        [
            expression("b1_true", ONCE),
            expression("b1_not_false", ONCE),
            expression("b1_eq", ONCE),
            expression("b1_ne", ONCE),
        ],
    ),
    Case(
        "b2",
        "and, or, not, short-circuit",
        [
            expression("b2_and", ONCE),
            expression("b2_or", ONCE),
            expression("b2_not", ONCE),
            block("b2_and_skips", NUMERIC),
            block("b2_and_runs", NUMERIC),
            block("b2_or_skips", NUMERIC),
            block("b2_or_runs", NUMERIC),
        ],
    ),
    Case("b3", "mutable locals", [block("b3_set", NUMERIC, ["type"]), block("b3_bool", FIRST, ["type", "boolean"])]),
    Case(
        "c1",
        "if/else",
        [
            block("c1_valued", NUMERIC, ["type"]),
            block("c1_stmt", NUMERIC, ["type"]),
            block("c1_chain", NUMERIC, ["type"]),
        ],
    ),
    Case("c2", "loop left by a labeled return", [block("c2_loop", NUMERIC, ["type"])]),
    Case("c3", "skipping an iteration", [block("c3_skip", NUMERIC, ["type"])]),
    Case("c4", "nested loops, inner leaves outer", [block("c4_nested", NUMERIC, ["type"])]),
    Case("c5", "labeled block left with a value", [block("c5_block", NUMERIC, ["type"])]),
    Case(
        "c6",
        "early return from inside a loop",
        [expression("c6_find", NUMERIC, ["type", "find"])],
        [Function("find", [("limit", "type")], "type", [], False)],
    ),
    Case(
        "c7",
        "a valued `if` whose else arm never falls through: an `if` both of whose branches leave the function, a loop "
        "left only by a return",
        [
            expression("c7_near", NUMERIC, ["type", "leave"]),
            expression("c7_mid", NUMERIC, ["type", "leave"]),
            expression("c7_far", NUMERIC, ["type", "leave"]),
            expression("c7_loop_near", NUMERIC, ["type", "spin"]),
            expression("c7_loop_far", NUMERIC, ["type", "spin"]),
        ],
        [
            Function("leave", [("number", "type")], "type", [], False),
            Function("spin", [("number", "type")], "type", [], False),
        ],
    ),
    Case(
        "f1",
        "functions of 0, 1 and 3 parameters, a bool parameter",
        [
            expression("f1_zero", NUMERIC, ["type", "zero"]),
            expression("f1_one", NUMERIC, ["type", "one"]),
            expression("f1_three", NUMERIC, ["type", "three"]),
            expression("f1_pick_true", NUMERIC, ["type", "pick"]),
            expression("f1_pick_false", NUMERIC, ["type", "pick"]),
        ],
        [
            Function("zero", [], "type", [], False),
            _ONE,
            Function("three", [("first", "type"), ("second", "type"), ("third", "type")], "type", [], False),
            Function("pick", [("condition", "boolean"), ("value", "type")], "type", [], False),
        ],
    ),
    Case(
        "f2",
        "a function with no return value",
        [block("f2_call", NUMERIC, ["type", "no_operation"])],
        [Function("no_operation", [("value", "type")], None, [], True)],
    ),
    Case(
        "f3",
        "recursion",
        [expression("f3_fact", NUMERIC, ["type", "factorial"])],
        [Function("factorial", [("number", "type")], "type", ["factorial"], False)],
    ),
    Case(
        "f4",
        "mutual recursion",
        [expression("f4_even", NUMERIC, ["type", "even"]), expression("f4_odd", NUMERIC, ["type", "odd"])],
        [
            Function("even", [("number", "type")], "boolean", ["odd"], False),
            Function("odd", [("number", "type")], "boolean", ["even"], False),
        ],
    ),
    Case(
        "d1", "a struct: construct, read fields", [block("d1_read", NUMERIC, ["type", "point"])], declarations=[_POINT]
    ),
    Case(
        "d2",
        "a nested struct",
        [block("d2_nested", NUMERIC, ["type", "point", "nested"])],
        declarations=[_POINT, _NESTED],
    ),
    Case(
        "d3",
        "a struct passed to and returned from a function",
        [expression("d3_swap", NUMERIC, ["type", "point", "swap"])],
        [Function("swap", [("point_value", "point")], "point", [], False)],
        declarations=[_POINT],
    ),
    Case("d4", "a struct field assigned", [block("d4_set", NUMERIC, ["type", "point"])], declarations=[_POINT]),
    Case("d5", "a tuple: construct, read components", [block("d5_tuple", NUMERIC, ["type"])]),
    Case("k1", "a binding named by each kind of key", [block("k1_bind", NUMERIC, ["type"])]),
    Case(
        "k2",
        "a struct whose fields are keyed by each kind of key: construct, read, assign",
        [block("k2_fields", NUMERIC, ["type", "keyed"])],
        declarations=[_KEYED],
    ),
    Case(
        "k3",
        "a tuple is the record of its indices: a tuple and a record keyed 0, 1 make the same struct",
        [block("k3_tuple", NUMERIC, ["type", "pair"])],
        declarations=[_PAIR],
    ),
    Case(
        "k4",
        "a struct converts to another struct with the same keys, field by field (through its record view)",
        [block("k4_convert", NUMERIC, ["type", "keyed", "keyed_reordered", "pair", "pair_reordered"])],
        declarations=[_KEYED, _KEYED_REORDERED, _PAIR, _PAIR_REORDERED],
    ),
    Case(
        "k5",
        "a struct keyed 0, 1 as a call's argument: one parameter takes it whole, two take its elements",
        [block("k5_call", NUMERIC, ["type", "pair", "first", "add"])],
        [
            Function("first", [("pair", "pair")], "type", [], False),
            Function("add", [("left", "type"), ("right", "type")], "type", [], False),
        ],
        declarations=[_PAIR],
    ),
    Case(
        "k6",
        "a union whose variants are keyed by each kind of key: construct each, match it",
        [block("k6_union", NUMERIC, ["type", "keyed_union"])],
        declarations=[_KEYED_UNION],
    ),
    Case(
        "d6",
        "a union: variants with and without a payload, match",
        [block("d6_payload", NUMERIC, ["type", "choice"]), block("d6_empty", NUMERIC, ["type", "choice"])],
        declarations=[_CHOICE],
    ),
    Case(
        "d7",
        "an option: some, none, match",
        [block("d7_some", NUMERIC, ["type", "optional"]), block("d7_none", NUMERIC, ["type", "optional"])],
        declarations=[_OPTIONAL],
    ),
    Case(
        "d10",
        "an option made of a field of a struct local, matched where it is made and where a function returns it",
        [
            block("d10_local", NUMERIC, ["type", "point", "optional"]),
            block("d10_returned", NUMERIC, ["type", "optional", "some_field"]),
        ],
        [Function("some_field", [("value", "type")], "optional", [], False)],
        declarations=[_POINT, _OPTIONAL],
    ),
    Case(
        "d8",
        "a self-referential type: a list of three nodes, summed by walking it",
        [block("d8_sum", NUMERIC, ["type", "node", "optional_node"])],
        declarations=[_OPTIONAL_NODE, _NODE],
    ),
    Case(
        "d9",
        "mutually recursive types, walked across",
        [block("d9_walk", NUMERIC, ["type", "alpha", "optional_beta", "beta", "optional_alpha"])],
        declarations=[_OPTIONAL_ALPHA, _OPTIONAL_BETA, _ALPHA, _BETA],
    ),
    Case(
        "o1",
        "an interface with two implementations, called through the interface",
        [
            expression("o1_twice", NUMERIC, ["type", "valued", "doubling", "incrementing"]),
            expression("o1_plus", NUMERIC, ["type", "valued", "doubling", "incrementing"]),
        ],
        declarations=[
            Declaration("valued", INTERFACE, [("value", "type")]),
            Declaration("doubling", IMPLEMENTATION, [("value", None)], interface="valued", inner="type"),
            Declaration("incrementing", IMPLEMENTATION, [("value", None)], interface="valued", inner="type"),
        ],
    ),
    Case("x1", "non-integral const to an integer type", [expression("x1_fraction", INTEGER, bad=True)], negative=True),
    Case("x2", "negative const to an unsigned type", [expression("x2_neg", UINT, bad=True)], negative=True),
    Case(
        "x3",
        "const of the wrong kind",
        [
            expression("x3_bool", NUMERIC, bad=True),
            expression("x3_str", NUMERIC, bad=True),
            expression("x3_number_bool", ONCE, bad=True),
        ],
        negative=True,
    ),
    Case(
        "x4",
        "binary operator on mismatched types",
        [
            expression("x4_add", PAIRS_MISMATCH, ["source", "destination"], bad=True),
            expression("x4_eq", PAIRS_MISMATCH, ["source", "destination"], bad=True),
            expression("x4_lt", PAIRS_MISMATCH, ["source", "destination"], bad=True),
            expression("x4_bool", FIRST, ["type"], bad=True),
            expression("x4_fraction", INTEGER, bad=True),
            expression("x4_range", BOUNDED, ["type", "constant"], bad=True),
        ],
        negative=True,
    ),
    Case(
        "x5",
        "argument of the wrong type",
        [expression("x5_arg", FIRST, ["type", "boolean", "one"], bad=True)],
        [_ONE],
        negative=True,
    ),
    Case(
        "x6", "wrong argument count", [expression("x6_count", FIRST, ["type", "one"], bad=True)], [_ONE], negative=True
    ),
    Case(
        "x7",
        "return value of the wrong type",
        [expression("x7_return", FIRST, ["type", "result"])],
        [Function("result", [], "type", [], False, bad=True)],
        negative=True,
    ),
    Case(
        "x8",
        "struct literal with a missing, an unknown or a wrongly typed field",
        [
            expression("x8_missing", FIRST, ["type", "point"], bad=True),
            expression("x8_unknown", FIRST, ["type", "point"], bad=True),
            expression("x8_type", FIRST, ["type", "point"], bad=True),
        ],
        negative=True,
        declarations=[_POINT],
    ),
    Case(
        "x9",
        "reading an unknown field",
        [expression("x9_field", FIRST, ["type", "point"], bad=True)],
        negative=True,
        declarations=[_POINT],
    ),
    Case(
        "x10",
        "constructing an unknown union variant",
        [block("x10_variant", FIRST, ["type", "choice"], bad=True)],
        negative=True,
        declarations=[_CHOICE],
    ),
    Case(
        "x11",
        "non-exhaustive match",
        [block("x11_match", FIRST, ["type", "choice"], bad=True)],
        negative=True,
        declarations=[_CHOICE],
    ),
    Case("x12", "non-bool if condition", [block("x12_condition", FIRST, ["type"], bad=True)], negative=True),
    Case("x13", "valued if without else", [block("x13_no_else", FIRST, ["type"], bad=True)], negative=True),
    Case(
        "x14",
        "implicit narrowing of a dynamic value",
        [
            block("x14_int", PAIRS_NARROW_INT, ["source", "destination"], bad=True),
            block("x14_float", PAIRS_NARROW_FLOAT, ["source", "destination"], bad=True),
        ],
        negative=True,
    ),
    Case(
        "x15",
        "const outside the type's range",
        [expression("x15_range", BOUNDED, ["type", "constant"], bad=True)],
        negative=True,
    ),
    Case(
        "x16",
        "a value of the wrong type assigned to a local",
        [block("x16_set", FIRST, ["type"], bad=True)],
        negative=True,
    ),
]

CASE_IDS = [case_.id for case_ in CASES]


def case(case_id):
    for candidate in CASES:
        if candidate.id == case_id:
            return candidate
    raise KeyError(case_id)


def checks():
    return [check for case_ in CASES for check in case_.checks]


def assignments(kit, over):
    """The operand assignments, lists of (operand, type name or, for `constant`, number), a check runs with on `kit` (a
    kits.Kit: its `types`, and `bits`: the width of each numeric type, an integer's None when unbounded)."""
    types = kit.types
    integers = types["int"] + types["uint"]
    floats = types["float"]
    if over == NUMERIC:
        return [[("type", type_name)] for type_name in integers + floats]
    if over == SIGNED:
        return [[("type", type_name)] for type_name in types["int"] + floats]
    if over == INTEGER:
        return [[("type", type_name)] for type_name in integers]
    if over == UINT:
        return [[("type", type_name)] for type_name in types["uint"]]
    if over == INT:
        return [[("type", type_name)] for type_name in types["int"]]
    if over == FLOAT:
        return [[("type", type_name)] for type_name in floats]
    if over == BOUNDED:
        # Number literals are doubles: a value past a 64-bit range has no literal, so wider types have no check.
        out = []
        for category, signed in [("int", True), ("uint", False)]:
            for type_name in types[category]:
                bits = kit.bits[type_name]
                if bits is not None and bits <= 32:
                    out.append([("type", type_name), ("constant", 2 ** (bits - 1 if signed else bits))])
        return out
    if over == FIRST:
        return [[("type", types["int"][0])]]
    if over == PAIRS_WRAP:
        return [
            [("source", source), ("destination", destination)]
            for source in integers
            for destination in integers
            if source != destination
        ]
    if over == PAIRS_TO_FLOAT:
        return [
            [("source", source), ("destination", destination)]
            for source in integers + floats
            for destination in floats
            if source != destination
        ]
    if over == PAIRS_TRUNCATE:
        return [[("source", source), ("destination", destination)] for source in floats for destination in integers]
    if over == PAIRS_WIDEN:
        return [
            [("source", source), ("destination", destination)]
            for source in integers + floats
            for destination in integers + floats
            if source != destination and _holds(kit, destination, source)
        ]
    if over == PAIRS_MISMATCH:
        # Signed with unsigned (also the unsigned one narrower, which an assignment would widen), and per float the
        # first type of each integer category too wide for it.
        sign_pairs = [(types["int"][:1], types["uint"][:1]), (types["uint"][:1], types["int"][1:2])]
        signs = [(first[0], second[0]) for first, second in sign_pairs if first and second]
        lossy = [
            (next(type_name for type_name in types[category] if not _holds(kit, destination, type_name)), destination)
            for destination in floats
            for category in ["int", "uint"]
            if any(not _holds(kit, destination, type_name) for type_name in types[category])
        ]
        return [[("source", source), ("destination", destination)] for source, destination in signs + lossy]
    if over == PAIRS_NARROW_INT:
        return [
            [("source", type_names[i + 1]), ("destination", type_names[i])]
            for type_names in [types["int"], types["uint"]]
            for i in range(len(type_names) - 1)
        ]
    if over == PAIRS_NARROW_FLOAT:
        return [[("source", floats[i + 1]), ("destination", floats[i])] for i in range(len(floats) - 1)]
    if over == ONCE:
        return [[]]
    raise AssertionError(over)


def _holds(kit, destination, source):
    """Whether the type `destination` holds every value of the type `source` (an operation over the two widens to
    `destination`): integers of one category, `source` no wider; floats, `source` no wider; an integer into a float of
    at least twice its width (its mantissa holds it: 16 bits into 32, 32 into 64)."""
    types = kit.types
    floats = types["float"]
    source_bits, destination_bits = kit.bits[source], kit.bits[destination]
    if destination in floats:
        return (
            source_bits <= destination_bits
            if source in floats
            else source_bits is not None and 2 * source_bits <= destination_bits
        )
    same = any(source in types[category] and destination in types[category] for category in ["int", "uint"])
    return same and source_bits is not None and destination_bits is not None and source_bits <= destination_bits


def assignment_name(assignment):
    return "_".join(value for _, value in assignment if isinstance(value, str))
