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

2026-10-29, ecosystem `96886e3` + this matrix, compiler `f7822ae3`. ✓ passes; ✗ fails; for a negative case, "twin"
is its accepted-forms module failing and "n/m accepted" counts rejected modules that built; gap and excl as listed
by the kit (its GAPS and EXCLUSIONS; `tests/matrix/excluded`). The checks added on 2026-11-06 (N2 grouping, N3
integer truncation, N4 unequal and negative comparisons, N6, I2 `~`, I3 logical shift, U1, B3 bool local, C1 chain,
F1 bool parameter, X4 `==`/`<`/bool, X15, X16) have not been run yet.

| case | dynamic | wat | llvm | js | glsl |
|---|---|---|---|---|---|
| N1 const to each type | ✓ | ✓ | ✓ | ✓ | ✗ |
| N2 + - * and negate | ✓ | ✓ | ✓ | ✓ | ✓ |
| N3 exact division | ✓ | ✓ | ✓ | ✓ | ✓ |
| N4 comparisons | ✓ | ✓ | ✓ | ✗ | ✗ |
| N5 conversions | ✗ | ✓ | ✓ | ✗ | ✓ |
| I1 remainder | ✓ | ✓ | ✓ | ✓ | ✓ |
| I2 bitwise | ✓ | ✓ | ✓ | ✓ | ✓ |
| I3 shifts | ✓ | ✓ | ✓ | ✓ | ✓ |
| B1 bool consts and equality | ✗ | ✗ | ✗ | ✓ | ✓ |
| B2 and, or, not, short-circuit | ✗ | ✗ | ✗ | ✗ | ✗ |
| B3 mutable locals | ✓ | ✓ | ✓ | ✗ | ✗ |
| C1 if/else | ✓ | ✓ | ✓ | ✗ | ✗ |
| C2 loop left by a labeled return | ✓ | ✓ | ✓ | ✗ | ✗ |
| C3 skipping an iteration | ✓ | ✓ | ✓ | ✗ | ✗ |
| C4 nested loops, inner leaves outer | ✓ | ✓ | ✓ | ✗ | ✗ |
| C5 labeled block left with a value | ✓ | ✓ | ✓ | ✓ | ✗ |
| C6 early return from inside a loop | ✗ | ✗ | ✗ | ✗ | ✗ |
| F1 functions of 0, 1 and 3 parameters | ✓ | ✓ | ✓ | ✓ | ✓ |
| F2 a function with no return value | ✓ | ✓ | ✓ | ✓ | ✗ |
| F3 recursion | ✗ | ✗ | ✗ | ✗ | excl |
| F4 mutual recursion | ✗ | ✗ | ✗ | ✗ | excl |
| F5 a function value chosen at run time | ✗ | ✗ | ✗ | ✗ | excl |
| D1 a struct: construct, read fields | ✓ | ✗ | ✓ | ✓ | gap |
| D2 a nested struct | ✓ | ✗ | ✓ | ✓ | gap |
| D3 a struct passed to and returned from a function | ✓ | ✗ | ✗ | ✓ | gap |
| D4 a struct field assigned | ✓ | ✗ | ✓ | ✓ | gap |
| D5 a tuple: construct, read components | ✓ | ✗ | ✗ | gap | ✗ |
| D6 a union: variants with and without a payload, match | ✓ | gap | gap | gap | gap |
| D7 an option: some, none, match | ✓ | ✓ | ✓ | gap | gap |
| D8 a self-referential type: a list of three nodes, summed by walking it | gap | gap | gap | gap | gap |
| D9 mutually recursive types, walked across | gap | gap | gap | gap | gap |
| O1 an interface with two implementations, called through the interface | ✓ | gap | gap | gap | gap |
| X1 non-integral const to an integer type |  ✗ 8/8 accepted | ✓ | ✓ | ✓ | ✓ |
| X2 negative const to an unsigned type |  ✗ 4/4 accepted | ✓ | ✓ | ✓ | ✓ |
| X3 const of the wrong kind | ✓ | ✗ twin ✗ 1/21 accepted | ✗ twin ✗ 1/21 accepted | ✓ | ✓ |
| X4 binary operator on mismatched types |  ✗ 4/6 accepted | ✓ | ✓ | ✓ | ✓ |
| X5 argument of the wrong type | ✓ |  ✗ 1/1 accepted |  ✗ 1/1 accepted | ✓ | ✓ |
| X6 wrong argument count | ✓ | ✓ | ✓ | ✓ | ✓ |
| X7 return value of the wrong type | ✓ |  ✗ 1/1 accepted |  ✗ 1/1 accepted | ✓ |  ✗ 1/1 accepted |
| X8 struct literal with a missing, an unknown or a wrongly typed field | ✓ | ✗ twin | ✗ twin | ✓ | gap |
| X9 reading an unknown field | ✓ | ✗ twin | ✗ twin | ✓ | gap |
| X10 constructing an unknown union variant | ✓ | gap | gap | gap | gap |
| X11 non-exhaustive match | ✓ | gap | gap | gap | gap |
| X12 non-bool if condition |  ✗ 1/1 accepted | ✓ | ✓ | ✗ twin | ✗ twin |
| X13 valued if without else | ✓ | ✓ | ✓ | ✓ | ✗ twin |
| X14 implicit narrowing of a run-time value | ✗ twin ✗ 7/7 accepted | ✓ | ✓ | ✓ | ✓ |

pass/fail(+gaps): dynamic 32/46, wat 24/46, llvm 27/46, js 25/46, glsl 15/43

Notable causes (first error of the failing module):

- B1, B2, X3 twin (wat, llvm): `true as i1` is rejected ("source bool cannot convert to dest u1"). dynamic: `bool`
  has no `!=` (B1) or `and` (B2).
- B2 short-circuit, B3, C1–C4, X12 twin (js): assigning a local is rejected ("this value is not a variable, field or
  element"); N4's `if` check hits the same.
- N5: dynamic has no `wrap`/`to_float`/`trunc`; js has `to_number`/`to_bigint` instead (js: since 2026-11-07 the
  standard `b.wrap(bigint)`, `x.to_float(number)`, `n.trunc(bigint)`).
- C6 (every target): a `return` inside a `loop` leaves the block's end reachable ("return sites yield a value but
  the end of the block is reachable without one"), also in a plain dynamic function.
- F3, F4: wat, llvm and js can't name a function in its own (or an earlier function's) body ("No bound value
  fn_fact_i8"); dynamic crashes (`IllegalStateException: source_func_result::field`).
- F5: no target unifies two functions in a valued `if` (wat/llvm "if branches must yield values", dynamic
  "definition_set_function cannot convert", js `ClassCastException`).
- D1–D4, X8/X9 twins (wat): record-wasm's owned record doesn't cast from a record literal; a record field of record
  type is rejected ("cty must be a type known at compile time").
- D3 (llvm): `ClassCastException` (Opt$None to Opt$Some) passing a struct to a function; X8/X9 twins: "struct value
  is not addressable" reading a field of a struct literal.
- D5 (wat, llvm, glsl): a tuple literal of target values can't be bound ("Value with a JVM representation is being
  bound under a non-JVM target").
- X1, X2, X4, X12, X14 (dynamic): `1.5`/`-1` const casts, mixed-type `+`, a numeric `if` condition and `as`
  narrowing are all accepted.
- X5, X7 (wat, llvm; X7 glsl): a bool (i1) is accepted as a numeric argument or return value.
- glsl: loops are unsupported (C2–C4, C6); every block check fails (no labeled exits, below).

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

## Open at the merge (2026-11-06)

- master since gained `union-wasm.atz` / `union-llvm.atz` (tagged unions with payloads, read with `match`): the
  wat and llvm kits can declare D6/X10/X11 with it, closing those gaps.
- wat structs: the kit declares them with record-wasm's owned record, which doesn't cast from a record literal
  (D1–D4 fail); master's `wat-record-test` and `struct-test-wasm` show the current record forms to author against.
- Strings are not in the matrix: a string const, a concatenation and an equality would be a case over the targets
  with a string type (js, dynamic, wat's text-wasm), a gap elsewhere; decide whether that belongs here.
