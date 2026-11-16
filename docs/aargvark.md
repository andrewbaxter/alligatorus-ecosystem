# aargvark

Started 2026-11-13, reworked 2026-11-14. Builders in `builders/aargvark/`, modules in `code/aargvark/`, tests in
`tests/aargvark/`. The contract is the module docstrings (`aargvark.py`, `types.py`, `aargvark_line.py`,
`aargvark_text.py`, `aargvark_js.py`, `aargvark_native.py`).

The Rust crate aargvark derives a command-line syntax from a data type. This library goes the other way: a syntax is
written with its documentation through a builder, `finish` checks it parses unambiguously and derives the data types
it yields, and each target's layer lays those types out as its own and generates the functions that parse, complete
and yield help. Nothing prints or exits in the core: every outcome is a value of `aargvark_result`. The environment
(arguments, printing, exit statuses) is each layer's `main`.

## Structure

- `aargvark.atz`: the core, no target. The builder (`syntax.py`: levels, positionals, flags, subcommands, shapes,
  a level's subcommand token), `finish` (the checks, the declared types, per-level sites with help as host data),
  the type description (`types.py`: `decl` structs, unions and enums over value types `vt`), and the generator
  (`parser.py`): constant functions composing the parse over a layer's ops, as model-json.atz composes its readers.
- `aargvark-line.atz`: a typed line split into tokens (spaces, `'...'`, `"..."` with `\"`/`\\`, backslash outside
  quotes) with the cursor mapped to the completion mode, so a readline app feeds `parse` directly.
- `aargvark-text.atz`: help as text laid out like the Rust crate's (usage, description, aligned entries,
  `Subcommands:`, sections; optionally styled with ANSI from `ansi.atz`), the error report (`Error parsing
  arguments.`, the reason, the command line with a `^` under the token at fault), completion candidates one per line
  (shell-quoted), and `gen_debug`: any value as text from its declared type (the cross-target tests compare it).
- `ansi.atz` (project `term`, no target): SGR escape strings, a reusable library.
- The layers, each `build({spec})` -> `{layout, parser, parse, line, help, error, complete, debug, debug_line, main}`:
  - `aargvark-js.atz`: js objects, tagged unions, arrays and `Map`s; `main` is node's (`process.argv`).
  - `aargvark-wasm.atz` / `aargvark-llvm.atz` (`aargvark_native.py`): owned byte-vec strings, vecs, records,
    options, unions and enums of the collections libraries, maps as vecs of `{key, value}`; `main` is WASI's
    (`args_get`, `environ_get`, `fd_fdstat_get` for a terminal, `fd_write`, `proc_exit`) or libc's (`main`'s
    `argc`/`argv`, `getenv`, `isatty`, `write`, `exit`). The module also exports its `strings` (type, own, new,
    `str_of`) for apps.
- Each `main` is the crate's `vark()`: with `AARGVARK_COMPLETE=empty|partial` the arguments after the first are
  completed and printed (exit 0; another value is an error, exit 1); else they are parsed: the root's value is
  returned, help printed to stdout (styled on a terminal without `NO_COLOR`) with exit 0, an error reported on stderr
  with exit 1.

## Tests (`at test tests/aargvark`)

- `aargvark-test` logs the declared types and help of the shared syntaxes; nine `aargvark-err-*` syntaxes must fail
  to build.
- `aargvark-js-test`, `aargvark-wasm-test`, `aargvark-llvm-test`: the same parse and line cases (`cases.py`) on each
  target, the same expected text (each value's debug text).
- `aargvark-js-text-test`: help, error and completion text on js.
- `aargvark-js-argv`, `aargvark-wasm-argv`, `aargvark-llvm-argv`: each target's built app run with real command lines
  (values, help, errors, completion, styling on a pty and `NO_COLOR`).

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

- **Flag `count`** (`optional | required | repeated`) instead of a repeat switch: a required flag is what the phase-2
  connector needs for `#[vark(flag)]` on a non-optional field.
- **Help breaks per level**; **the help result carries the help document** (an app renders help at run time).
- **Mode without a cursor index**: `run | complete_empty | complete_partial`, the crate's `CompleteCursorPosition`.
- **Each level has one place in the syntax**: one site, one help, one set of state fields.
- **Group flags start after the group's first positional**; a group has no subcommands.
- **Pairs are only map entries**; keys are strings, ints, floats or bools, compared by value.
- **Value-less flags are optional only** (no counting flags).
- **Strings on the native targets are bytes**: a line's cursor index is a byte index there (UTF-16 code units on js).

## Owned values in the generated code (the native layers)

- A value read where it is goes through the layer's `borrow`: a string, list, map or option that is a place becomes
  its shared borrow (binding a place moves it out; matching an option place moves its payload into the case, which
  then drops it while its holder still owns it). A temporary or a borrow stays as it is. `each` binds its list this
  way, the help text matches an entry's `origin` this way, and `gen_debug` binds a string, list or map once and
  matches an option this way.
- A struct is never bound to be read: a binding of a borrowed record is a copy of its parts (lifetimes' plain
  reference), and a union field read through that copy moves. `gen_debug` reads a struct field by field where it is,
  and binds a list's or map's element once where it reads it (the element is a borrow: binding it copies the borrow).
  A union is matched as it is: its payloads are structs, which have no borrow here, and every union `debug` matches
  is a part of the value it owns.
- An op's operand is spliced into the op's code once (it is bound first when read more than once: `num_text`'s
  sign and digits): a code value spliced twice runs its code twice, and on llvm defines the same SSA names twice.
- A labeled return of an owned binding takes it (`take`; `main` casts the root's value to its type).

## Compiler and library changes made for the native layers (2026-11-14)

- Compiler `ConstEval`: a branch whose control ended (a return to an enclosing block) is left out of an if's or a
  match's merge (its state is the jump's); a match's fallback over a union without variant sets binds the value as it
  is (there is no narrower type to convert it to). The cache schema is 83.
- `tagged.py` (unions, options): assignment stores in place into the binding's parts instead of binding the new value
  into fresh slots (a value assigned in a loop was lost: the loop's later rounds read the slots the first one did): a
  part that drops goes through the member's `set` when the old tag is the part's variant, else the member's `put`; a
  union reference has the element aspect (`put` stores into the binding). `destructor.py`: a reference to a bound
  owned value has the element aspect (`put` stores into the binding without destroying). orec-test's `oloop` step
  covers assignment in a loop.
- `wat-2.0`: a tuple's zero retags each component's zero to the component type (an owned component's zero is its
  under's); a function whose frame holds only empty structs declares its frame pointer; the renderer's local use
  counts and declared locals are maps and flushed pending values are dropped (rendering a large function was
  cubic: the cases test went from over 25 minutes to under one).
- `llvm-ir-22`: a composite without parts (an empty struct) is `zeroinitializer` of its type.
- `libc-2.42`: `strtod`, `write`, `isatty`.

## Phase 2 (not started)

A themodel -> aargvark connector reproducing the derive conventions (required field -> positional, option -> flag,
`Option<()>` -> value-less flag, Vec -> list, enum -> subcommands, nested struct -> group, map -> repeated `K=V`
flag). The node -> field table (`spec.field(node)`) is explicit for that.

## Not done

- Completion does not leave out a once-flag already given (the candidates are static per position).
