"""The matrix kits' tables: what the registry (through table.py) and the test file writer read of each kit, data
alone, so this module imports nothing of the builders. A kit (kit_dynamic.py, kit_llvm.py, kit_js.py, kit_glsl.py:
its `program`) is named by its table's `target`; `run` is what makes its module run its checks ("run" or "build"),
`exclusive` the resources its tests hold alone (`at test`), `types` the type names of each numeric category, `bits`
each numeric type's width (an integer's None when unbounded), `exclusions` and `gaps` {case id: reason} and
`check_exclusions` {(check name, assignment name): reason}: one check on one operand assignment the target can't express
by its nature, which the root then doesn't stage."""

from collections import namedtuple

Kit = namedtuple("Kit", ["target", "run", "exclusive", "types", "bits", "exclusions", "check_exclusions", "gaps"])

# The cases a by-value kit excludes: a struct holds its fields by value, so one holding an option of itself (or of a
# struct holding it) would be infinite.
HEAP = "recursive data types need heap allocation; the llvm target expresses by-value data"

# The dynamic target (the builtin target `lower` blocks run on): `at build` runs the checks (they run as the module
# compiles).
DYNAMIC = Kit(
    target="dynamic",
    run="build",
    exclusive=[],
    types={
        "int": ["byte", "short", "int", "long"],
        "uint": ["ubyte", "ushort", "uint", "ulong"],
        "float": ["float", "double"],
    },
    bits={
        "byte": 8,
        "short": 16,
        "int": 32,
        "long": 64,
        "ubyte": 8,
        "ushort": 16,
        "uint": 32,
        "ulong": 64,
        "float": 32,
        "double": 64,
    },
    exclusions={},
    check_exclusions={},
    gaps={},
)

LLVM = Kit(
    target="llvm",
    run="run",
    exclusive=[],
    types={
        "int": ["i8", "i16", "i32", "i64"],
        "uint": ["u8", "u16", "u32", "u64"],
        "float": ["f32", "f64"],
    },
    bits={"i8": 8, "i16": 16, "i32": 32, "i64": 64, "u8": 8, "u16": 16, "u32": 32, "u64": 64, "f32": 32, "f64": 64},
    exclusions={"d8": HEAP, "d9": HEAP},
    check_exclusions={},
    gaps={},
)

# js has `bigint` (an integer, unbounded) and `number` (a float) and no unsigned type.
JS = Kit(
    target="js",
    run="run",
    exclusive=[],
    types={"int": ["bigint"], "uint": [], "float": ["number"]},
    bits={"bigint": None, "number": 64},
    exclusions={},
    check_exclusions={
        (
            "i3_ushr",
            "bigint",
        ): "js has no unsigned right shift of a bigint (`>>>` is number-only: a bigint is unbounded)",
    },
    gaps={},
)

_NO_UNION = "GLSL has no tagged unions"
_NO_OPTION = "GLSL has no option type"
_NO_RECURSIVE = "GLSL has no recursive data types: no heap, no recursion"

# The glsl app spawns chromium, which the tests share one at a time.
GLSL = Kit(
    target="glsl",
    run="run",
    exclusive=["chromium"],
    types={"int": ["int"], "uint": ["uint"], "float": ["float"]},
    bits={"int": 32, "uint": 32, "float": 32},
    exclusions={
        "f3": "GLSL ES forbids recursion",
        "f4": "GLSL ES forbids recursion",
        "d6": _NO_UNION,
        "d7": _NO_OPTION,
        "d10": _NO_OPTION,
        "d8": _NO_RECURSIVE,
        "d9": _NO_RECURSIVE,
        "o1": "GLSL has no interfaces or function values",
        "x10": _NO_UNION,
        "x11": _NO_UNION,
        "k6": _NO_UNION,
    },
    check_exclusions={},
    gaps={},
)

# The JVM has no unsigned types; `byte` and `short` compute as ints and narrow.
JAVA = Kit(
    target="java",
    run="run",
    exclusive=[],
    types={"int": ["byte", "short", "int", "long"], "uint": [], "float": ["float", "double"]},
    bits={"byte": 8, "short": 16, "int": 32, "long": 64, "float": 32, "double": 64},
    exclusions={},
    check_exclusions={},
    gaps={},
)

KITS = [DYNAMIC, LLVM, JS, GLSL, JAVA]
# The kits whose roots import the llvm target (apps of Linux and WASI, registry.py: a root file per triple) and those
# whose roots import no llvm target.
KITS_LLVM = [LLVM]
KITS_FREE = [kit for kit in KITS if kit not in KITS_LLVM]
