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
- **A target implements its base functionality.** Each target's implementation expresses what that target is
  (js objects are references, wat and llvm data is by value); the matrix doesn't shoehorn one design into every
  target. A case a target can't express without a different design (a self-referential type on a by-value target
  needs heap allocation) is an exclusion with its reason, not a feature to add to it.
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
- **Numeric operations** (binary, on run-time values, every target): an operation over two values of one type
  has that type (`byte + byte` is a `byte`). A number constant takes the other operand's type (`x + 1` is `x`'s
  type); a constant that doesn't fit it (`byte_x + 300`, `int_x + 1.5`) is a captured error; two constants fold.
  Two run-time types widen losslessly to the one holding every value of the other: a narrower integer to a wider
  one of the same signedness, `float` to `double`, an integer to a float holding it exactly (8 and 16 bits into
  32-bit floats, up to 32 bits into 64-bit ones); the result has the wider type. Everything else is rejected:
  signed with unsigned, an integer too wide for the float, a bool with a number. Comparisons take the same
  operands (the result is a bool), bitwise operators integers only; a shift keeps its left operand's type.
- **Structs**: a record literal cast to the struct type, `{x: 1 as t, y: 2 as t} as P`; fields read `p.x` and
  assigned `set p.x`.
- **Declare-then-define types**: a struct type is declared by name before its fields are given, so a declaration
  made before them can name it (an option of it, `ON = option(Node)` before `Node = {v: t, next: ON}`, or the
  mutually recursive `A`/`B` through options). A case's declarations are made in order, each naming earlier ones
  or any struct (`spec.Decl`, the kit contract in `roots.py`).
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
doubles, so a 64-bit range has no literal past it), pairs of types for conversions, for widening (`s` into the `d`
holding it) and for mismatches (neither holding the other: the first signed and unsigned types both ways round, and
per float the first type of each integer category too wide for it), or *once*.

| id | case | over |
|---|---|---|
| N1 | const to each type, compared; bound to a local | numeric |
| N2 | `+ - *`; unary negate; grouping: `(2 + 3) * 4`, `2 + 3 * 4`, `(10 - 4) - 3`, `10 - (4 - 3)`, `-(2 + 3) + 10` | numeric; signed |
| N3 | exact division; integer division truncates (`7 / 2 = 3`) | numeric; integer |
| N4 | `== != < <= > >=` (`<=`/`>=` on equal and unequal operands), negatives compared, a comparison as an `if` condition | numeric; signed |
| N5 | `wrap`, `to_float`, `trunc` between every pair | pairs |
| N6 | float fractions: `2.5` const, `1.5 + 1`, `5 / 2 = 2.5`, `2.5 < 3`, `2.5.trunc = 2` | float; pairs |
| N7 | mixed types widen: `s + d` and `d - s` set into a `d` local, `s < d`; a constant takes the other operand's type: `x + 1`, `1 + x` set into `x`, `x < 3` | widening pairs; numeric |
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
| C7 | a valued `if` whose arm never falls through: an `if` both of whose branches return, a loop left only by a return | numeric |
| F1 | functions of 0, 1 and 3 parameters; a bool parameter | numeric |
| F2 | a function with no return value | numeric |
| F3 | recursion | numeric |
| F4 | mutual recursion | numeric |
| D1 | struct: construct, read fields | numeric |
| D2 | nested struct | numeric |
| D3 | struct passed to and returned from a function | numeric |
| D4 | struct field assigned | numeric |
| D5 | tuple literal, components read | numeric |
| D6 | union: variants with and without a payload, `match` | numeric |
| D7 | option: `some`, `none`, `match` | numeric |
| D8 | self-referential type: a three-node list walked | numeric |
| D9 | mutually recursive types walked across | numeric |
| D10 | option made of a struct local's field, matched unbound where made and as a function's result | numeric |
| K1 | bindings named by each kind of key: an int, a bool, a unique, a tuple, a record, a string | numeric |
| K2 | a struct whose fields are keyed by each kind of key: constructed from a record literal, read, a field assigned | numeric |
| K3 | a tuple and a record keyed `1` then `0` cast to the struct keyed `0`, `1` (a tuple is the record of its indices) | numeric |
| O1 | interface with two implementations, called through the interface | numeric |

Negative (each rejected form must fail to build; the case's accepted forms must pass):

| id | rejected | accepted | over |
|---|---|---|---|
| X1 | `1.5 as T` | `1 as T` | integer |
| X2 | `-1 as T` | `1 as T` | uint |
| X3 | `true as T`, `"1" as T`, `1 as B` | matching kinds | numeric; once |
| X4 | `a + b`, `a == b`, `a < b` of two types neither holding the other; a bool added to a number; `x + 1.5` on an integer; `x + k` with `k` the first value outside `x`'s type | same type; `x + 1` | mismatched pairs; first; integer; bounded |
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

2026-11-07, ecosystem branch `target-matrix` after `c64c861` with the numeric operation rule (N7, the reduced X4,
wat/llvm widening through `target_mb.num_op`), compiler `625d4a4c` on branch `target-matrix` (numeric binary
operations keep their type, widen losslessly, constants adopt), then the js data cases (D5, D6, D7, O1, X10,
X11), then O1 on wat and llvm (`iface-tagged`), then the recursive types (D8, D9: compiler `cde7500a`, declared
records on dynamic; js; excluded on wat and llvm), then glsl structs (D1 to D4, X8, X9) and the remaining glsl gaps
made exclusions. ✓ passes; ✗ fails; for a negative case, "twin" is
its accepted-forms module failing and "n/m accepted" counts rejected modules that built; gap and excl as listed by
the kit (its GAPS, EXCLUSIONS and CHECK_EXCLUSIONS; `tests/matrix/excluded`). There are no gaps left; every test
passes (569 tests, 0 failed).

2026-11-08: const keys (K1 to K3: a key is a string, an integer by value, a bool, a unique, or a tuple/record of
keys; a tuple is the record keyed 0..n-1; targets name fields themselves, by position in canonical key order; js
structs are `js.record_declare`/`js.record_impl`, local records, `js.object` stays the host-object declaration):
the full suite passes (741 tests, 0 failed).

| case | dynamic | wat | llvm | js | glsl |
|---|---|---|---|---|---|
| N1 const to each type | ✓ | ✓ | ✓ | ✓ | ✓ |
| N2 + - * and negate, grouped | ✓ | ✓ | ✓ | ✓ | ✓ |
| N3 exact division; integer division truncates | ✓ | ✓ | ✓ | ✓ | ✓ |
| N4 comparisons | ✓ | ✓ | ✓ | ✓ | ✓ |
| N5 conversions | ✓ | ✓ | ✓ | ✓ | ✓ |
| N6 float fractions | ✓ | ✓ | ✓ | ✓ | ✓ |
| N7 mixed-type operations widen | ✓ | ✓ | ✓ | ✓ | ✓ |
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
| D1 a struct: construct, read fields | ✓ | ✓ | ✓ | ✓ | ✓ |
| D2 a nested struct | ✓ | ✓ | ✓ | ✓ | ✓ |
| D3 a struct passed to and returned from a function | ✓ | ✓ | ✓ | ✓ | ✓ |
| D4 a struct field assigned | ✓ | ✓ | ✓ | ✓ | ✓ |
| D5 a tuple: construct, read components | ✓ | ✓ | ✓ | ✓ | ✓ |
| D6 a union: variants with and without a payload, match | ✓ | ✓ | ✓ | ✓ | excl |
| D7 an option: some, none, match | ✓ | ✓ | ✓ | ✓ | excl |
| D8 a self-referential type: a list of three nodes, summed by walking it | ✓ | excl | excl | ✓ | excl |
| D9 mutually recursive types, walked across | ✓ | excl | excl | ✓ | excl |
| K1 bindings named by each kind of key | ✓ | ✓ | ✓ | ✓ | ✓ |
| K2 a struct keyed by each kind of key: construct, read, assign | ✓ | ✓ | ✓ | ✓ | ✓ |
| K3 a tuple is the record of its indices | ✓ | ✓ | ✓ | ✓ | ✓ |
| O1 an interface with two implementations, called through the interface | ✓ | ✓ | ✓ | ✓ | excl |
| X1 non-integral const to an integer type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X2 negative const to an unsigned type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X3 const of the wrong kind | ✓ | ✓ | ✓ | ✓ | ✓ |
| X4 binary operator on mismatched types | ✓ | ✓ | ✓ | ✓ | ✓ |
| X5 argument of the wrong type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X6 wrong argument count | ✓ | ✓ | ✓ | ✓ | ✓ |
| X7 return value of the wrong type | ✓ | ✓ | ✓ | ✓ | ✓ |
| X8 struct literal with a missing, an unknown or a wrongly typed field | ✓ | ✓ | ✓ | ✓ | ✓ |
| X9 reading an unknown field | ✓ | ✓ | ✓ | ✓ | ✓ |
| X10 constructing an unknown union variant | ✓ | ✓ | ✓ | ✓ | excl |
| X11 non-exhaustive match | ✓ | ✓ | ✓ | ✓ | excl |
| X12 non-bool if condition | ✓ | ✓ | ✓ | ✓ | ✓ |
| X13 valued if without else | ✓ | ✓ | ✓ | ✓ | ✓ |
| X14 implicit narrowing of a run-time value | ✓ | ✓ | ✓ | ✓ | ✓ |
| X15 const outside the type's range | ✓ | ✓ | ✓ | ✓ | ✓ |
| X16 a value of the wrong type assigned to a local | ✓ | ✓ | ✓ | ✓ | ✓ |

pass/fail(+gaps): dynamic 50/50, wat 48/48, llvm 48/48, js 50/50, glsl 41/41

X14 passes on dynamic since `c1c378c9`. Its ecosystem migration: runtime narrowing sites became
`wrap`/`trunc`/`to_float` (`srcmap`, `enumeration`, `destructor`, `webgl-uniforms`, `webidl`, `webidl-wasm`,
`json-dynamic`, `spa-pod`, the wat/llvm/js/glsl integer-literal checks and const index reads, `const_int`), number
literals in host integer arithmetic became typed `int` constants (`eco_mb.incr`, the glsl flow walker, wat/llvm/wasi
counters and byte widths, json.atz's arithmetic as `ops.int` constants), and signed `str_utf8`/file bytes reach
`list(ubyte)` users through `target_mb.ubytes` (each byte wrapped). The numeric operation rule (Standard forms)
needed no further ecosystem migration: every non-matrix test passes with it.

What the fill-in changed (2026-11-07):

- numeric operations (the rule in Standard forms): dynamic (compiler `Numerics.binary`) keeps same-type results
  (`byte + byte` is a `byte`, narrowed back from the int register; negate and bit-not keep the type too), adopts a
  constant into the other operand's type for every operator, widens mixed run-time types losslessly and rejects
  the rest; wat and llvm widen through `target_mb.num_op` (the narrower operand's operator hands the operation to
  the wider type's); js and glsl have no pair that widens (a bigint has no bound, a 32-bit int doesn't fit a
  32-bit float) and already rejected every mix. This closed B2, B3, C2, C3, C4, C6, F1, F3, F4, O1 and the X5/X6
  twins on dynamic (they failed on `x = x + (1 as byte)` assigning an `int`), and X4 everywhere.
- dynamic (compiler): bool `!=`, `and`, `or` (short-circuit, the right operand evaluated in a forked scope);
  `wrap`/`to_float`/`trunc` on every numeric type (float to `uint`/`ulong` truncation fixed on the way); a run-time
  `if` condition must convert to bool; a field read on a non-type object constant is a captured error (was a
  `ClassCastException`). C6 was not a compiler bug: an unlabeled `return` leaves the loop body, so the case now
  labels the function body and returns to it.
- wat, llvm: `i1` is the target's bool (accepts itself and bool constants only, numbers never convert to it, no
  integer type accepts it; lossless int widening kept); structs are `wasm.record` / `llvm.record` (`llvm.struct` is
  the memory/initializer struct: fields need an address); functions are declared before any body
  (`func_declare` + `func_impl`); unions via `union-wasm`/`union-llvm` closed D6, X10, X11. json-dynamic's `bool`
  event now carries a bool, not an int. Then O1 (2026-11-07): `iface-tagged-wasm`/`iface-tagged-llvm` (one builder,
  `collections/iface_tagged.py`, like union's) declare an interface over its closed set of implementations at once,
  `iface.declare{methods: {m: ret}, impls: {A: {self, methods: {m: f}}}}`; its value is by value, the target's
  tuple `(i32 tag, s_A, s_B, ...)` (the held implementation's value in its component, zeros elsewhere) viewed as the
  interface type, which a value of an implementation's type converts to (`a as S`, or as an argument); `S.m` is a
  method reference (`S.m((x))`, the receiver converted to the interface) calling the method's dispatch function, a
  dependency comparing the tag with each implementation's index and returning that implementation's function on its
  component. The kit (`kit_native`) makes each implementation a named record (`record_declare`, so `A` and `B` over
  the same inner type stay distinct) holding `inner`, with function dependencies for `A.new` and each method (over
  the record), then the interface over them at the module's top. iface-wasm (the pointer + vtable interface over
  owned objects in linear memory, called on the value, `x.m(..)`) stays as it is for its users (closure-wasm): it is
  a different, open-world type, not a second form of this one.
- js: a binding's read is a place (`set` assigns its `var`); `and`/`or` short-circuit; `to_number`/`to_bigint`
  replaced by `wrap`/`to_float`/`trunc`; `func_declare`/`func_impl` (a declared function is defined in a module on
  first use; a use before its body is an error); the `if`/`match` hook types its result by the declaration's named
  type; per-check exclusions (`CHECK_EXCLUSIONS`), used for `ushr` on bigint. Then the data cases (2026-11-07,
  closing D5, D6, D7, O1, X10, X11 on js): `js.tagged{k: T, ...}` is a tagged union, one representation, the
  object `{tag, value}` (the tag the variant's name, a variant without a payload holding `undefined`, so its
  constructor takes `()`), made by `js.variant{ty, name}` constructors, matched through `eval.aspect_union` (the
  compiler's match checks variants and exhaustiveness); an option is the tagged union of `some` and `none` (the
  kit's glue), not a union with `undefined`. The untagged `js.union` stays: WebIDL unions (`h_union`) are host
  values told apart by their runtime tags. An interface is a `js.object` with methods; `js.method_ref{object,
  name}` is `S.m`, called with the receiver first (`S.m((x))` is `x.m()`); `js.impl{name, object, inner,
  methods}` implements it over an inner value, each method a staged body over `inner` compiled to a function
  dependency, its value the object literal `{inner$: v, m() { return f(this.inner$); }}` (made by
  `js.impl_new{ty}`), converting to the interface as is. D5 needed nothing: a tuple literal of js values is the
  language's tuple, its components read directly.
- recursive types (D8, D9; 2026-11-07): a struct is declared by name before its fields are given (Standard forms),
  the cases' declarations ordered so the options naming the structs come first. dynamic (compiler): `d.record(name)`
  in a definition set declares a record type (`TypeSourceRecordDynamic`: nominal, typed by its identity aspect)
  whose fields `impl{..}` gives later; its value is one JVM reference, the instance of the structural record's
  class (`TypeCompositeDynamic`'s), made by casting a record literal to it, its fields read through the structural
  record's field aspect; an option of it is the usual `Opt` reference, so `Node = {v: t, next: option(Node)}` and
  the mutually recursive pair need no boxing. The kit makes every struct such a record (D1 to D4, X8, X9 included).
  js: the kit declares every struct's `js.object` first and gives its fields (`js.members`) in order; js.py already
  had the pair (objects are references; the `js.tagged` option names the declared object). wat and llvm exclude
  D8/D9: their records are by value, a recursive one needs heap allocation (Principles).
- glsl: labeled exits and loops per the design below (`glsl_flow.py`: `break`/`continue`/`return` when they map
  directly, else the block outlined into a synthetic function with `in`/`inout` parameters; the two-label path
  exists but no case exercises it); `return` goes through the exit path and is cast to the return type (rejects
  X7); `ushr` as `int(uint(a) >> b)`; int/uint constants range-checked; `main`'s body is labeled so a failed check
  leaves the shader. Then structs (2026-11-07, closing D1 to D4, X8, X9): `glsl.struct{name, fields}` is a nominal
  struct type (its identity minted at the declaration, its fields in the order given); a module declares it on
  first use, `struct <name> { .. };` at the top of the shader under a name minted from the hint, its field types
  first (so a nested struct's declaration precedes it): every type's spelling now goes through the module
  (`gmod.ir`). A record with exactly its fields converts to it, each field converted to its type, as the
  constructor call `S(a, b)` (a missing or unknown field doesn't convert, a wrongly typed one is the field's
  conversion error); `s.f` reads a field as a place (`set s.f` assigns `t.f = v;`, writing `t`), an unknown field
  is a captured error; a struct value binds, passes and returns by value like a scalar, so the outlined blocks of
  the labeled-exit lowering take struct locals as `in`/`inout` parameters unchanged. The kit makes every struct a
  `glsl.struct`. The remaining glsl gaps became exclusions (the target implements its base functionality): D6,
  X10, X11 (GLSL has no tagged unions), D7 (no option type), O1 (no interfaces or function values), D8, D9 (no
  recursive data types: no heap, no recursion).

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

- llvm: passing an `llvm.struct` (the memory/initializer struct) to a function raises `ClassCastException`
  (`Opt$None` to `Opt$Some`) in the compiler instead of an error.
- dynamic: a declared record's type exports (`source_record_dynamic`, independently, so a cycle through its fields
  resolves), but its values have no artifact or lift aspect yet: a module can't export a `Node` value, nor a
  staged body capture one from an earlier stage. The structural record has both; the declared one would delegate
  to it with its identity kept.
- Strings are not in the matrix: a string const, a concatenation and an equality would be a case over the targets
  with a string type (js, dynamic, wat's text-wasm), a gap elsewhere; decide whether that belongs here.
