# aargvark

Started 2026-11-13 (reworked 2026-11-14 as generated Python builders), ported to master's module conventions
2026-12-22: the modules are the source (`code/aargvark/*.atz`, edited with `merman-tool`), tests in
`tests/aargvark/`. The same day the data types became themodel's, in both directions.

The Rust crate aargvark derives a command-line syntax from a data type. This library does both directions, and the data
types are always a themodel model (`../model/themodel.atz`):

- **Syntax -> types.** A syntax is written with its documentation through a builder; `finish({root, model})` checks
  that it parses unambiguously and declares the types it yields into the model: a struct per level, a union per
  subcommands node, a union of payload-less variants per enum shape, and aargvark's own types (`aargvark_result`,
  `aargvark_help` and the rest, `aargvark_mode`, `aargvark_line`).
- **Types -> syntax.** `derive({model, root, name})` builds a syntax from a struct of a model (the crate's derive
  conventions, below) with every level, node, subcommand and enum bound to the model's types; `finish` then checks
  the bindings instead of declaring (and still declares aargvark's own types into the model). A hand-written syntax
  can be bound to an existing model the same way (`syntax.bind_level`, `bind_node`, `bind_choice`, `bind_enum`).

Either way the caller owns the model: it may hold other types, and the caller finishes it after `finish`, then builds
the target's graph (`themodel_js.build(model)`, `themodel_llvm.build(model)`, `themodel_java.build(model)`) and hands it to the layer
(`build({spec, graph})`). The parser writes values of those types as that graph lays them out, so a parsed command
line is an ordinary value of the model on its target: `model_json` serializes it, other code built over the same graph
reads it. One syntax per model (aargvark's own type names are fixed). Nothing prints or exits in the core: every
outcome is a value of `aargvark_result`; the environment (arguments, printing, exit statuses) is each layer's `main`.

## Derive conventions (`derive`)

A struct's fields, in order:

- `bool` -> a flag without a value (`--name`). A `bool` positional is written by hand (`shape.bool`).
- `option(T)` -> an optional flag `--name <T>`.
- `map(K, V)` -> a repeated flag `--name K=V` (keys are strings, ints, floats or bools).
- `list(T)` -> a positional space list of `T`.
- a struct -> a positional group (a level named `<level>_<field>`).
- a union whose variants carry nothing -> a positional enum (`a|b|c`).
- a union with payloads -> subcommands (the struct's last positional): one level per variant, named after it, bound
  to the variant's struct; a variant without a payload is a subcommand without arguments (its level has no struct).
- `string`, ints, floats -> positionals of those shapes; `bytes` and anything nested otherwise are a `derive` error.

Flags are `scope: level` (the crate's: a flag belongs to its struct). `derive` returns `{syntax, root}`, so the syntax
can be adjusted (short flags, help breaks, subcommand tokens) before `finish`.

## Modules

- `aargvark.atz`: the core, no target. The builder (levels, positionals, flags, subcommands, shapes, a level's
  subcommand token, the `bind_*` bindings), `derive`, `finish` (the checks, the model's types or the bindings' checks,
  per-level sites with help as host data), the spec (the model and which type, field or variant each level, node and
  shape is), the generator (`gen_parse`: constant functions composing the parse over a layer's ops), and `op_field`
  (reading one op out of a layer's ops record, shared by the layers).
- `aargvark_line.atz`: a typed line split into tokens (spaces, `'...'`, `"..."` with `\"`/`\\`, backslash outside
  quotes) with the cursor mapped to the completion mode, so a readline app feeds `parse` directly.
- `aargvark_text.atz`: help as text laid out like the Rust crate's (usage, description, aligned entries,
  `Subcommands:`, sections; optionally styled with ANSI from `../term/ansi.atz`), the error report, completion
  candidates one per line (shell-quoted), and `gen_debug`: any value as text from its themodel type (the cross-target
  tests compare it).
- `../term/ansi.atz` (project `term`, no target): SGR escape strings, a reusable library.
- The layers, each `build({spec, graph})` -> `{graph, parser, parse, line, help, error, complete, debug, debug_line,
  main}`:
  - `aargvark_js.atz` over `../javascript/js_es2020.atz` and a `themodel_js` graph: the graph's js objects, tagged
    unions, arrays and `Map`s; `main` is node's (`process.argv`).
  - `aargvark_llvm.atz`: the generic native layer, `of({llvm, vec, slice, lifetimes, destructor, themodel_llvm,
    libc})`; `aargvark_llvm_x86_64_unknown_linux_gnu.atz` and `aargvark_llvm_wasm32_unknown_wasi.atz` give it the
    triple's modules (`llvm_ir_22_<arch>`, the `*_llvm_<arch>` collections, `themodel_llvm_<triple>`,
    `libc_hosted_<triple>`). Values are the `themodel_llvm` graph's: records, the collections' vecs, options and
    unions, `map_llvm` hash maps, boxes for recursive types; strings are owned byte vecs. `main(argc, argv)` over libc
    (`getenv`, `isatty`, `write`, `exit`, `strtod`, `snprintf`). The module also exports its `strings` (type, new,
    `str_of`) for apps. The wasm32 variant is llvm over wasi-libc.
  - `aargvark_java.atz` over `../jvm/java.atz` and a `themodel_java` graph (`../model/themodel_java.atz`): `build`
    also returns `tokens_new` (an empty token list: the tests push tokens). The graph's java records and tagged
    unions; a `list(T)` is a java object `{push, size, get}` over a record of an array and a count, a `map(K, V)` an
    object `{put, has, get, size, key(i), value(i)}` over parallel arrays (insertion order, keys compared with `eq`:
    bools, ints, floats and strings only), an `option(T)` a tagged `{some: T, none}`; ints 8/16/32/64 are
    byte/short/int/long (unsigned ones the same width, Java's convention), floats float/double, strings
    `java/lang/String`. `parse_int` range-checks through `java.math.BigInteger` and narrows with its
    `byteValue`/`shortValue`/`intValue`/`longValue`; `num_text` prints unsigned values through
    `Integer`/`Long.toUnsignedString` and floats like js `String(n)` (`Double.toString` without a trailing `.0`).
    `main(arguments: String[])` is the crate's `vark()` (`System.getenv`, stdout a terminal when
    `/proc/self/fd/1` links to `/dev/pts/*` or `/dev/tty*`, `System.exit`). Every op and every `themodel_java`
    helper (`type_of`, `list_of`, `option_of`, `map_of`, `function_type`, `evaluated*`) returns an `eresult` and
    declares no exception (the core calls ops from functions without one); the java library's throwing
    `implementation_method`/`function_implementation` are caught there into the result's errors.
- Program arguments per platform, `aargvark_arguments_<triple>.atz` (`aargvark_arguments_linux.atz`,
  `aargvark_arguments_wasi.atz` over `{llvm, platform[, libc, wasm32, wasi]}`): `main({module, body})` declares the
  program entry so that `body` runs with `argc` (i32) and `argv` (ptr(ptr(u8))) bound. On linux the entry is libc's
  `main(argc, argv)`; on wasi the entry takes no arguments (`platform_wasi`'s `__main_void`), fetches them with
  `args_sizes_get`/`args_get` into libc-allocated memory and calls `body` as an internal function.
- Each `main` is the crate's `vark()`: with `AARGVARK_COMPLETE=empty|partial` the arguments after the first are
  completed and printed (exit 0; another value is an error, exit 1); else they are parsed: the root's value is
  returned, help printed to stdout (styled on a terminal without `NO_COLOR`) with exit 0, an error reported on stderr
  with exit 1.

## Tests (`at test tests/aargvark tests/term`)

- `aargvark_test_syntax.atz`: the shared syntaxes, each `{model, spec, <level>...}`: `ultrathon`, `tool` and `chat`
  written with the builder (their types declared by `finish`), and `derived`, derived from a hand-written themodel
  model (a struct with a bool, a map, an enum union and a union of subcommands, one of them without payload; a group
  list; an option of a float).
- `aargvark_test` logs each model (`themodel.model_text`) and help; twelve `aargvark_test_error_*` syntaxes must fail
  to build (the syntax rules, a bound level with a field no node fills, a node whose shape is not its bound field's
  type, `derive` of a union with payloads as a flag's value).
- `aargvark_js_test`, `aargvark_java_test`, `aargvark_llvm_test_<triple>` (x86_64, and wasm32 run by wasmtime
  through `platform_wasi`): the same parse and line cases on each target, each value's debug text (the java test's
  stdout is the js test's: both maps keep insertion order). The text is the same on every target except a
  map's entry order, which is the target map's (insertion order of a js `Map`, slot order of `map_llvm`). On js each
  case also prints the text layer's output for a help, error or completion result (`show_<syntax>` functions), and one
  case prints styled help.
- `aargvark_js_model_json_test`: values parsed by the derived syntax's parser written as JSON by `model_json_js` over
  the same graph (a command line straight into the rest of the themodel ecosystem), and an `aargvark_result` error.
- `aargvark_js_argv`, `aargvark_java_argv`, `aargvark_llvm_argv_<triple>`: each target's built app run with real
  command lines (values, help, errors, completion; styling on a pty and `NO_COLOR` on the node, jar and native x86_64
  apps; the wasm32 app under `wasmtime run --env`). The java app is a jar (`sh app.jar ARGS`).
- `../model/themodel_java_test` (project `model`): `themodel_java` alone (structs, unions, lists, options, maps,
  `make`).

## How the generated parser works

One parse state value holds everything (`spec.state()`: the index `i`, the cursor `cur`, the `end` of the tokens
parsed, each level's next positional, each node's value so far), so nested levels and inherited flags write the same
state with no variables passed between generated pieces; the tokens are passed alongside. A level's code is a loop:
at the cursor it stops with the candidates for its next positional; past `end` it leaves; `-h`/`--help` stops with
its help; an accepted flag takes its value; anything else goes to the next positional. Subcommands and groups run
their level's code inside the parent's loop. Help, completion and errors leave the parse by returning to its
outermost block: no exceptions on any target. A level's struct is assembled by taking each field out of the state
(the field assigned its first value again, so the state stays whole on every path).

## Rules

- A token equal to an accepted flag is that flag; anything else is a value. No `--` convention: `-5` is a value.
- Flags default to `scope: inherited`: accepted anywhere below their level, binding their level's field. `scope:
  level` stops at the level's subcommand. A group's content is its parent's for scope.
- A flag name in scope twice along a path is a `finish` error naming both; there is no shadowing.
- Space lists are greedy; `finish` rejects one whose element class overlaps what may follow it.
- `-h`/`--help` are reserved in every level. Help expands like the crate's (each level below it through groups and
  subcommands is a section); `level.break_help(())` cuts that, as the crate's `#[vark(break_help)]`.
- A level's subcommand token is its name unless set (`level.token_set("/join")`, a chat's commands).

## Design notes

- **Flag `count`** (`optional | required | repeated`) instead of a repeat switch: a required flag is the crate's
  `#[vark(flag)]` on a non-optional field (bound by hand; `derive` makes positionals of required fields).
- **A map's debug text is in the target map's order**: the native layer's maps are `map_llvm` hash maps (walked by
  slot), the js layer's are `Map`s (insertion order).
- **Help breaks per level**; **the help result carries the help document** (an app renders help at run time).
- **Mode without a cursor index**: `run | complete_empty | complete_partial`, the crate's `CompleteCursorPosition`.
- **Each level has one place in the syntax**: one site, one help, one set of state fields.
- **Group flags start after the group's first positional**; a group has no subcommands.
- **Pairs are only map entries**; keys are strings, ints, floats or bools, compared by value.
- **Value-less flags are optional only** (no counting flags).
- **Strings on the native targets are bytes**: a line's cursor index is a byte index there (UTF-16 code units on js).
- **Users**: adastra's CLI (`../adastra/adastra_app_cli.atz`, derived from the Rust app's `Command` types, parsed by
  aargvark_java in `adastra_app`).
- **16-bit ints are `i16`/`u16`** (themodel_llvm's layout); **the layer's integer is i32**; the collections index by
  `usize`, so lengths read from vecs and slices are cast to i32 at the boundary and indices cast back
  (`numeric_cast`), and pointer-sized values (`isatty`/`getenv` null checks, libc byte counts) are `usize`.

## Owned values in the generated code (the native layer)

- A value read where it is goes through the layer's `borrow`: a string, list, map or option holding one becomes
  its shared borrow (binding a place moves it out; matching an option place moves its payload into the case, which
  then drops it while its holder still owns it). A plain value (bool, int, float, a named type, an option of a
  plain value) is read as it is: master's lifetimes refuse a borrow of a plain value. A temporary or a borrow stays
  as it is. `each` binds its list this way, the help text matches an entry's `origin` this way, and `gen_debug`
  binds a string, list or map once and matches an option this way.
- A struct is never bound to be read: a binding of a borrowed record is a copy of its parts (lifetimes' plain
  reference), and a union field read through that copy moves. `gen_debug` reads a struct field by field where it is,
  and binds a list's or map's element once where it reads it (the element is a borrow: binding it copies the borrow).
  A union is matched as it is: its payloads are structs, which have no borrow here, and every union `debug` matches
  is a part of the value it owns.
- An op's operand is spliced into the op's code once (it is bound first when read more than once: `num_text`'s
  sign and digits): a code value spliced twice runs its code twice, and on llvm defines the same SSA names twice.
- A labeled return of an owned binding takes it (`take`; `main` casts the root's value to its type).
- Owned constructors (`new`) yield owned values: there is no adopt cast (`own`) any more.

## Library changes made for this project

- `libc_hosted.atz`: `isatty` (2026-12-22, master).
- `llvm_ir_22_types.atz`: a composite without parts (`{}`, a struct of no fields) materializes as its type's
  `zeroinitializer` instead of panicking; the hash of a 64-bit integer that is not `i64` (`u64`, `usize` on x86_64)
  wraps it to `i64` for siphash (it was a type error: a `u64` map key could not be hashed).
- `js_es2020_types.atz`: the export hook's artifact id comes from `ix.artifact_id_next(())` (the compiler's
  per-compile counter of ec8008d6 removed `artifacts.reserve_id`; master's js target did not build before this).
- `hash_table_llvm.atz` / `map_llvm.atz`: a slot cursor, `m.slot_next(i)` (the first occupied slot at or after `i`,
  `m.cap` when none), `m.slot_key(i)` and `m.slot_value(i)` (borrows like `get`'s; a slot out of range or empty
  traps): a map can be walked (entries in slot order). `hashmap_test` walks one.
- `vec_llvm_sys.atz`: a vec hashes and compares by content (length and elements) when its element does: map and set
  keys of owned strings (byte vecs) were compared by pointer, so equal strings were different keys. `hashmap_test`
  has string keys built apart.
- `themodel_llvm.atz`: an option's `some`/`none` constructors are kept as values (`builtins.eval.value`), not lowering
  wrappers: the option module's constructors of a plain element (an option of an int) are no wrappers, so
  `option_of` of one panicked. `inarybay_llvm.atz`'s per-net option information follows.
- Not reproduced from the 2026-11-14 branch: the `tagged.py`/`destructor.py` assignment-in-loop fix (master's
  union/option libraries were rewritten since; the aargvark tests, which exercise assignment in loops, pass) and the
  WAT renderer fixes (the WAT target is gone).

## Shared pieces (the `merman-tool dups --budget` gate)

- Core generators take `(parser, ops, ...)` and begin with `gen_arguments` (the argument tuple and the generator
  context `g`: parser, target, spec, the fixed types, variants and refs, every op), then read `g.op_*`. Shared
  generators: `gen_initial` (a state field's first value), `gen_error` (an error result at the state's index),
  `gen_expected_value` (the expected-value payload). Repeated type expressions are bound once per module
  (`type_eresult_code_value`, `type_list_string`, ...), lowered once per stage level at a use.
- Text: `gen_entries_text` (an entry list, the level's and each section's), `gen_entry_label` (an entry's label,
  plain when the colour is false, styled otherwise; the shape part is computed once), `gen_style` (an ANSI code when
  colour is on).
- Line: `gen_take_char` (one character of the text appended to the current token).
- Layers: `op_args` decodes an op's tuple, graph, ref and, on llvm, its string operands (`str_operand`: owned as is,
  else the string borrow); `parse_int` has one body on llvm (the ref's width and signedness set the bounds: a leading
  `-` is only within bounds for a signed int) and two on js (bigint-valued 64-bit, number-valued narrower); llvm's
  `num_text` has one body per signedness, the string ops one body each, `bytes_run_equal` compares a byte run.
- Tests: the core test loops over syntaxes and levels; the llvm test prints through one function; js cases go through
  `show_<syntax>`; `ansi_test` loops over the codes; variants are looked up by name (`spec.fixed_variant`).
- A module-level binding read inside a `graft` argument nested in two stages is not lowered (it is written inline):
  `lower lower X` there compiles but misbehaves.

## Open

- The `dups --budget` gate still flags the tiny `aargvark_test_error_*` modules (a shared `finish` line is a fifth of a
  90-node module), as it does master's own `*_test_error_*` modules; the library and test-app modules pass it.
- Completion does not leave out a once-flag already given (the candidates are static per position).
