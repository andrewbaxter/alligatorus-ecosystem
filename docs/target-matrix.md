# Target acceptance matrix

A fixed set of cases every target must pass, or explicitly exclude with a reason, so targets can be used without
discovering missing features one app at a time, and so a new target has a definition of done. It lives in the
`matrix` project: `builders/matrix/`, `code/matrix/`, `tests/matrix/`.

Targets: **dynamic** (the builtin target, run as the module compiles), **wat** (+ wasi, under wasmtime), **llvm**
(native), **js** (node), **glsl** (a fragment shader drawn in headless chromium's WebGL2).

## Principles

- **Standard behavior is the simple case.** Cases check `2 + 3 = 5`, `6 / 2 = 3`, `2 < 3`; never overflow, division
  by zero, NaN, shift-by-width or rounding, which may differ per target. Values fit a signed 8-bit range (U1's an
  unsigned one, X15's is the first outside the type's).
- **Cases are written once, in the language.** Every check is a const function in `matrix.atz` staged over the
  caller's ops (the type under test, the bool type, the case's functions and declared types). It uses the
  language's own forms (operators, `as` from consts, `if`, `loop`/`labeled`, `match`, field access, calls, `set`),
  so a passing cell means portable code written that way works on the target.
- **The kit provides only what is genuinely per-target**: the program setup, the categorized types, the
  declarations each target authors its own way (functions, structs, unions, options, interfaces), and the failure
  report.
- **Only the exit status is checked.** A positive module exits 0, printing nothing, when every check passes, else
  with the failed check's index; a rejected module must fail to build. The tests are `at test` files
  (`tests/matrix/*.att`) written from the kits, one per module.
- **No silent gaps.** A kit lists the cases it excludes (by design: GLSL forbids recursion) and the cases it can't
  express yet (gaps: a target lacking unions), each with a reason. Every gap is a failing test
  (`gap-<target>-<case>.att`, a check through `gap.sh` printing the reason); exclusions are listed in
  `tests/matrix/excluded`. When only one check on one op assignment is impossible by the target's nature (js
  can't shift a bigint right logically: `>>>` is number-only), the kit excludes that check alone
  (`CHECK_EXCLUSIONS`, with the reason): the root doesn't stage it, the case's other checks still run, and it is
  listed in `excluded` as `<target>-<check>-<assignment>`.
- **Negative cases have a twin.** Since only the exit status is checked, a negative case's module of accepted forms
  must pass, and each rejected form is its own module (one per check and type), so a rejection can't come from
  anything else, and one type rejecting can't hide another accepting.

## Standard forms

Decided with the matrix; a target whose own form differs fails the cell until it supports the standard one.

- **Primitive consts**: `5 as T` for every numeric type, `true as B` for the bool type.
- **Conversions**: `x.wrap(T)` (integer to integer), `x.to_float(T)` (integer or float to float), `x.trunc(T)`
  (float to integer). `as` converts only losslessly; implicit narrowing of a run-time value is rejected.
- **Structs**: a record literal cast to the struct type, `{x: 1 as t, y: 2 as t} as P`; fields read `p.x` and
  assigned `set p.x`.
- **Unions**: tagged, with a constructor per variant: `U.num(7) as U.type`, `U.none(()) as U.type` for a variant
  without a payload; read with `match` on the variant names, binding the payload.
- **Options**: `O.some(v)`, `O.none(())`, read with `match` on `some`/`none`.
- **Interfaces**: an interface type whose fields are its methods, `S.val(x)` calling `val` on `x`; an
  implementation's value made by `A.new(inner)`.
- **Function calls**: no arguments as `()`, one argument as itself, more as a tuple.

## Cases

Types each check runs over: *numeric* (every int, uint and float type), *integer* (int and uint), *signed* (int and
float), *int*, *uint*, *float*, *first* (the first int type, for checks about something other than the type),
*bounded* (integer types of at most 32 bits, with `k` the first value outside the type's range: number literals are
doubles, so a 64-bit range has no literal past it), pairs of types for conversions and mismatches, or *once*.

| id | case | over |
|---|---|---|
| N1 | const to each type, compared; bound to a local | numeric |
| N2 | `+ - *`; unary negate; grouping: `(2 + 3) * 4`, `2 + 3 * 4`, `(10 - 4) - 3`, `10 - (4 - 3)`, `-(2 + 3) + 10` | numeric; signed |
| N3 | exact division; integer division truncates (`7 / 2 = 3`) | numeric; integer |
| N4 | `== != < <= > >=` (`<=`/`>=` on equal and unequal operands), negatives compared, a comparison as an `if` condition | numeric; signed |
| N5 | `wrap`, `to_float`, `trunc` between every pair | pairs |
| N6 | float fractions: `2.5` const, `1.5 + 1`, `5 / 2 = 2.5`, `2.5 < 3`, `2.5.trunc = 2` | float; pairs |
| I1 | `%` | integer |
| I2 | `& \| ^`; `~` (`~6 = -7`) | integer; int |
| I3 | `<< >>`; logical `>>` of a positive value | integer |
| U1 | values above the signed range: `200 > 100`, `200 / 2`, `200 >> 1`, `250 - 50` | uint |
| B1 | bool consts, `==`/`!=` on bools | once |
| B2 | `and or not`; short-circuit (the right operand's side effect runs only when needed) | once; numeric |
| B3 | mutable locals; a bool local set from a comparison, negated, read as a condition | numeric; first |
| C1 | valued `if`/`else`; `if` without `else` as a statement; `if`/`else if`/`else` | numeric |
| C2 | loop left by a labeled return | numeric |
| C3 | skipping an iteration (a labeled block in the loop body) | numeric |
| C4 | nested loops, the inner one leaving the outer one with a value | numeric |
| C5 | a labeled block (not a loop) left early with a value | numeric |
| C6 | `return` from inside a loop | numeric |
| F1 | functions of 0, 1 and 3 parameters; a bool parameter | numeric |
| F2 | a function with no return value | numeric |
| F3 | recursion | numeric |
| F4 | mutual recursion | numeric |
| F5 | a function value chosen at run time | numeric |
| D1 | struct: construct, read fields | numeric |
| D2 | nested struct | numeric |
| D3 | struct passed to and returned from a function | numeric |
| D4 | struct field assigned | numeric |
| D5 | tuple literal, components read | numeric |
| D6 | union: variants with and without a payload, `match` | numeric |
| D7 | option: `some`, `none`, `match` | numeric |
| D8 | self-referential type: a three-node list walked | numeric |
| D9 | mutually recursive types walked across | numeric |
| O1 | interface with two implementations, called through the interface | numeric |

Negative (each rejected form must fail to build; the case's accepted forms must pass):

| id | rejected | accepted | over |
|---|---|---|---|
| X1 | `1.5 as T` | `1 as T` | integer |
| X2 | `-1 as T` | `1 as T` | uint |
| X3 | `true as T`, `"1" as T`, `1 as B` | matching kinds | numeric; once |
| X4 | `a + b`, `a == b`, `a < b` of two different types; a bool added to a number | same type | mismatched pairs; first |
| X5 | a bool argument where the parameter is numeric | numeric argument | first |
| X6 | two arguments to a one-parameter function | one | first |
| X7 | a function returning a bool where its type says numeric | numeric | first |
| X8 | struct literal missing a field, with an unknown field, with a wrongly typed field | correct literal | first |
| X9 | reading an unknown field | known field | first |
| X10 | constructing an unknown union variant | known variant | first |
| X11 | non-exhaustive `match` | exhaustive | first |
| X12 | a numeric `if` condition | a comparison | first |
| X13 | a valued `if` without `else` | with `else` | first |
| X14 | `x as T` narrowing a run-time value | `wrap` / `to_float` | narrower pairs |
| X15 | `k as T` with `k` the first value outside `T`'s range | `1 as T` | bounded |
| X16 | `set x` to a bool where `x` is numeric | a number | first |

A rejected form never uses a bool constant (`true as B`): a target rejecting bool constants would fail it for the
wrong reason. A comparison stands in for a bool value.

## Running

- `python3 -m builders` builds `matrix.atz` and the matrix's modules (listed in the registry from `table.py`);
  `python3 -m builders.matrix [--check]` writes `tests/matrix`'s test files from the kits (one `.att` per module, a
  `gap-<target>-<case>.att` per gap, `excluded`), removing stale ones.
- `at test tests/matrix` runs them (or one file: `at test tests/matrix/matrix-wat-n2.att`). glsl needs `$CHROMIUM`
  (or `chromium` on PATH) and node; js needs node.
- A failing module's status is the index of its first failed check, in the order `roots.py` stages them (a case's
  checks in order, each over its types in the kit's category order, less its check exclusions); dynamic panics with the check's name and
  types.

## Results

2026-11-07, ecosystem `ce82738` (the fill-in: dynamic/compiler, native, js and glsl streams merged), compiler
`ea3ea4a4` on branch `target-matrix`. ✓ passes; ✗ fails; for a negative case, "twin" is its accepted-forms module
failing and "n/m accepted" counts rejected modules that built; gap and excl as listed by the kit (its GAPS,
EXCLUSIONS and CHECK_EXCLUSIONS; `tests/matrix/excluded`). Every gap test fails as designed (29 of them).

| case | dynamic | wat | llvm | js | glsl |
|---|---|---|---|---|---|
| N1 const to each type | ✓ | ✓ | ✓ | ✓ | ✓ |
| N2 + - * and negate, grouped | ✓ | ✓ | ✓ | ✓ | ✓ |
| N3 exact division; integer division truncates | ✓ | ✓ | ✓ | ✓ | ✓ |
| N4 comparisons | ✓ | ✓ | ✓ | ✓ | ✓ |
| N5 conversions | ✓ | ✓ | ✓ | ✓ | ✓ |
| N6 float fractions | ✓ | ✓ | ✓ | ✓ | ✓ |
| I1 remainder | ✓ | ✓ | ✓ | ✓ | ✓ |
| I2 bitwise | ✓ | ✓ | ✓ | ✓ | ✓ |
| I3 shifts | ✓ | ✓ | ✓ | ✓ | ✓ |
| U1 unsigned values above the signed range | ✓ | ✓ | ✓ | ✓ | ✓ |
| B1 bool consts and equality | ✓ | ✓ | ✓ | ✓ | ✓ |
| B2 and, or, not, short-circuit | ✓ | ✓ | ✓ | ✓ | ✓ |
| B3 mutable locals | ✓ | ✓ | ✓ | ✓ | ✓ |
| C1 if/else | ✓ | ✓ | ✓ | ✓ | ✓ |
| C2 loop left by a labeled return | ✓ | ✓ | ✓ | ✓ | ✓ |
| C3 skipping an iteration | ✓ | ✓ | ✓ | ✓ | ✓ |
| C4 nested loops, inner leaves outer | ✓ | ✓ | ✓ | ✓ | ✓ |
| C5 labeled block left with a value | ✓ | ✓ | ✓ | ✓ | ✓ |
| C6 early return from inside a loop | ✓ | ✓ | ✓ | ✓ | ✓ |
| F1 functions of 0, 1 and 3 parameters, a bool parameter | ✓ | ✓ | ✓ | ✓ | ✓ |
| F2 a function with no return value | ✓ | ✓ | ✓ | ✓ | ✓ |
| F3 recursion | ✓ | ✓ | ✓ | ✓ | excl |
| F4 mutual recursion | ✓ | ✓ | ✓ | ✓ | excl |
| F5 a function value chosen at run time | ✗ | ✓ | ✓ | ✓ | excl |
| D1 a struct: construct, read fields | ✓ | ✓ | ✓ | ✓ | gap |
| D2 a nested struct | ✓ | ✓ | ✓ | ✓ | gap |
| D3 a struct passed to and returned from a function | ✓ | ✓ | ✓ | ✓ | gap |
| D4 a struct field assigned | ✓ | ✓ | ✓ | ✓ | gap |
| D5 a tuple: construct, read components | ✓ | ✓ | ✓ | gap | ✓ |
| D6 a union: variants with and without a payload, match | ✓ | ✓ | ✓ | gap | gap |
| D7 an option: some, none, match | ✓ | ✓ | ✓ | gap | gap |
| D8 a self-referential type: a list of three nodes, summed by walking it | gap | gap | gap | gap | gap |
| D9 mutually recursive types, walked across | gap | gap | gap | gap | gap |
| O1 an interface with two implementations, called through the interface | ✓ | gap | gap | gap | gap |
| X1 non-integral const to an integer type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X2 negative const to an unsigned type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X3 const of the wrong kind | ✓ | ✓ | ✓ | ✓ | ✓ |
| X4 binary operator on mismatched types | ✗ 12/19 accepted | ✓ | ✓ | ✓ | ✓ |
| X5 argument of the wrong type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X6 wrong argument count | ✓ | ✓ | ✓ | ✓ | ✓ |
| X7 return value of the wrong type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X8 struct literal with a missing, an unknown or a wrongly typed field | ✓ | ✓ | ✓ | ✓ | gap |
| X9 reading an unknown field | ✓ | ✓ | ✓ | ✓ | gap |
| X10 constructing an unknown union variant | ✓ | ✓ | ✓ | gap | gap |
| X11 non-exhaustive match | ✓ | ✓ | ✓ | gap | gap |
| X12 non-bool if condition | ✓ | ✓ | ✓ | ✓ | ✓ |
| X13 valued if without else | ✓ | ✓ | ✓ | ✓ | ✓ |
| X14 implicit narrowing of a run-time value | ✗ 7/7 accepted | ✓ | ✓ | ✓ | ✓ |
| X15 const outside the type's range | ✓ | ✓ | ✓ | ✓ | ✓ |
| X16 a value of the wrong type assigned to a local | ✓ | ✓ | ✓ | ✓ | ✓ |

pass/fail(+gaps): dynamic 45/50, wat 47/50, llvm 47/50, js 42/50, glsl 34/47

Remaining failures, all on dynamic, all waiting on a decision (below):

- X4 (12 of 19 rejected modules build), X14 (7 of 7): dynamic numerics are not strict. A mixed-type binary
  operation promotes, and `as` narrows a run-time value. The strict rules (no implicit mixing, `as` lossless only,
  same-type arithmetic keeping its type) were implemented and reverted: they break ecosystem code that mixes types
  at run time (`double * int` under `vec-wasm`/`lifetimes`, `long < int` under `merman-editor`, `ni.i + 1`
  promoting to double in `core/values.atz`, `l.expr.value as int` in `core/srcmap.atz`, 117 tests in all).
- F5 (dynamic): the dynamic target has no run-time function type. Every definition-set function is its own
  constant type, so a valued `if` over two functions can't be typed by signature. The check passes on the other
  targets only because their kits hand every function op to the checks as a function reference value (wat
  `fn_ref` + `call_indirect`, llvm `fnptr`/`fn_ref` with an indirect call, js `fn_x as <its fn type>`): the
  compiler's `if` converts later arms to the first arm's raw value type before `targetIf`, so two different
  function constants can't share a valued `if` (ConstEval, around line 1480). That makes every matrix call on
  those targets indirect; marking function-valued ops in the kit contract would restore direct calls elsewhere.

What the fill-in changed (2026-11-07):

- dynamic (compiler): bool `!=`, `and`, `or` (short-circuit, the right operand evaluated in a forked scope);
  `wrap`/`to_float`/`trunc` on every numeric type (float to `uint`/`ulong` truncation fixed on the way); a run-time
  `if` condition must convert to bool; a field read on a non-type object constant is a captured error (was a
  `ClassCastException`). C6 was not a compiler bug: an unlabeled `return` leaves the loop body, so the case now
  labels the function body and returns to it.
- wat, llvm: `i1` is the target's bool (accepts itself and bool constants only, numbers never convert to it, no
  integer type accepts it; lossless int widening kept); structs are `wasm.record` / `llvm.record` (`llvm.struct` is
  the memory/initializer struct: fields need an address); functions are declared before any body
  (`func_declare` + `func_impl`); llvm gained `fnptr`/`fn_ref`; unions via `union-wasm`/`union-llvm` closed D6,
  X10, X11. json-dynamic's `bool` event now carries a bool, not an int.
- js: a binding's read is a place (`set` assigns its `var`); `and`/`or` short-circuit; `to_number`/`to_bigint`
  replaced by `wrap`/`to_float`/`trunc`; `func_declare`/`func_impl` (a declared function is defined in a module on
  first use; a use before its body is an error); the `if`/`match` hook types its result by the declaration's named
  type; per-check exclusions (`CHECK_EXCLUSIONS`), used for `ushr` on bigint.
- glsl: labeled exits and loops per the design below (`glsl_flow.py`: `break`/`continue`/`return` when they map
  directly, else the block outlined into a synthetic function with `in`/`inout` parameters; the two-label path
  exists but no case exercises it); `return` goes through the exit path and is cast to the return type (rejects
  X7); `ushr` as `int(uint(a) >> b)`; int/uint constants range-checked; `main`'s body is labeled so a failed check
  leaves the shader.

## Adding a target

Write `builders/matrix/kit_<target>.py` (see `roots.py` for the contract: TARGET, RUN, TYPES, EXCLUSIONS,
CHECK_EXCLUSIONS, GAPS, `program`) and add it to `table.KITS`. Every case is then generated for it unless excluded or listed as a gap.

## glsl labeled exits

GLSL has no labels, only `break`, `continue` and `return`. Lowering, chosen for the least unexpected cost:

- An exit to the innermost enclosing loop's label is `break`; to the label of the loop's body is `continue`; to the
  function's own label is `return`.
- Any other exit target (a labeled block that isn't a loop or function body, or a loop further out) gets its body
  outlined into a **synthetic function**: locals the body reads are `in` params, locals it writes are `inout`
  params (GLSL has no pointers or aliasing, so copy-in/copy-out is exact), and the exit becomes `return` with the
  value. GLSL compilers inline every call (recursion is forbidden), so this costs nothing after inlining, while
  flags leave extra conditionals that can survive into the shader.
- Only when an exit crosses two outlined labels does the inner synthetic function return which label it left by,
  and the caller branches on it.

Every block check (`yield` is a labeled return out of the check's block) depends on this on glsl.

## Open (2026-11-07)

- Strict dynamic numerics (X4, X14): decide whether the dynamic target forbids implicit mixing and narrowing. If
  so, the ecosystem migrates first: mixed-type sites become explicit `wrap`/`to_float`/`trunc`, and number literals
  adopt the other operand's type (today they are all double constants).
- A dynamic run-time function type with a signature (F5), e.g. `types.function(arg, ret)` that a definition-set
  function casts to when the signature matches; and whether a valued `if`/`match` over function constants infers it
  or the arms cast explicitly (then cases.py adds the cast). The compiler's `if` converting later arms to the first
  arm's raw type before `targetIf` is the same limitation on the other targets (their kits pass function refs).
- Native int widening: `i8` to `i16` (and the other lossless int widenings) is still implicit on wat and llvm; the
  matrix doesn't test it either way.
- llvm: passing an `llvm.struct` (the memory/initializer struct) to a function raises `ClassCastException`
  (`Opt$None` to `Opt$Some`) in the compiler instead of an error.
- Strings are not in the matrix: a string const, a concatenation and an equality would be a case over the targets
  with a string type (js, dynamic, wat's text-wasm), a gap elsewhere; decide whether that belongs here.
