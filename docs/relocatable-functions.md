# Relocatable target functions

2026-11-13. Target functions (`func_dep` on llvm, wasm, js) are compiled in the compile that defines them, into
structured, module-free records, and an application assembles the records it uses. Libraries export code, never
expression trees. This mirrors definition sets: finished in the defining compile, included by the user.

## Today

A dependency is a type carrying its staged body (`body: option(expr)`). `h_funcdep_define` compiles the body on
first use into the *importer's* module object: the module mints a module-local symbol (`mint` counter), the body's
imports, data items and frames are registered on that module, `render_insts` turns the instructions into text at
once and pushes it on `funcs`. A library has no module object, so nothing of it is compiled before an importer
calls it; every dependency body of the ecosystem is exported as an expression tree and compiled lazily, in the
middle of the caller's body (the lifetimes tracker's single `cur` generation then leaks between the two bodies).

## Design

### Unit: a function compiles to a record, with no module

`func_dep` compiles its body when the dependency is made, in the defining compile, into a **unit**:

- `id`: the dependency's identity (the fresh unique the dependency constructor mints); the symbol is derived from
  it (`<name hint>.<unique canonical>`), so symbols are globally unique and no counter exists.
- `insts`: the instruction records as they are (`linst` list; wasm's instruction union), **not text**. A record
  refers to: callees by dependency identity (and the dependency value, which carries the callee's unit), structs by
  struct identity, globals/constants/data items by item identity, labels/slots/registers by function-local names,
  locations as `QExprId` (debug nodes are resolved at render).
- `needs`: the dependencies it calls or references (by identity, with their values), the structs it uses, the
  globals/constants/data/alloc/cstr items it defines (with contents, size, alignment, no address), the externs/libs
  it imports (meta deps), the frame entries its locations need.
- per-function state that today lives on the module while a body compiles (`n`, `slots`, `labels`, `exc_slots`,
  `suspends`, `sp`, `strict`, coroutine state) lives on the unit's compile context instead: nested compiles are
  impossible by construction (a dependency used inside a body already has its unit).

The target record in the body's `ExprContext` (`ltarget{mod, fret}` / wasm's) points at the unit under
construction; the 190-odd `_xmod` sites keep their calls, the receiver changes type. Every unit builder implements
a target-independent `fn_id` (the unit's identity) that the lifetimes tracker keys its generation cursor by, so
"the current generation" is per function body (module-level code has its own key).

### Assembler: the module collects units and renders once

`llvm.new()`/`wasm.new()` is only the assembler. The application's own functions (`func`, `main`) are units too.
`render` walks the app's units and, transitively, every unit reachable through `needs` (deduplicated by identity),
then:

- llvm: declares structs (by identity, once), emits globals/constants (by identity, once; `internal` linkage keeps
  symbols private to the one module), externs/libs (union by key), builds the debug node table (one subprogram per
  unit, one location node per (frame, subprogram); `!N` numbered here), and renders each unit's instructions.
- wasm: imports (union by key), types/signatures, the single data layout pass (each data/alloc/cstr item gets its
  address now; instruction records referencing an item by identity get the immediate at render — no relocation, no
  globals), the function table for function references, the frame table (`;;@ frames.json:` annotations resolved
  at render), memory/stack, then the functions.
- js: declarations by identity, rendered once.

Unused units are not included: inclusion is by reference from the app, transitively.

### Exports

A dependency value carries its unit (plain data: records, strings, ints, lists) instead of an expression. The unit's
record types get exporters like every other value; a dependency's `needs` reference other dependency values, which
export by their own identity (artifact dedup by id). `types_expr` export stays for what genuinely is an expression
(staged bodies of const functions), never for target functions.

### Tracker

lifetimes.atz keys `cur` and the fork/merge burst state by the function compile (`fn_id` of `xx.target`, else the
module key). `ConstEval` skips control-ended branches in match/if/try merges (landed, compiler); exited forks no
longer need merging for bookkeeping because a body's generations are its own.

## llvm (landed 2026-11-13, uncommitted)

- `lfunc`: the unit `{sym, name, public, ret, sig, insts, allocas, loc, strict, needs}`; `lneeds` `{id, structs,
  globals, constants, meta, funcs, uses}` shares the builder's lists (plain data: a dependency exports it with
  its unit). `lcell` `{id, name, unit, errs}` is a dependency's cell: made at declaration, filled by the compile
  (the unit, or the body's compile errors); `lfdep` carries its cell.
- `lmod` is both the per-function builder (`child(id)`: own counters, slots, labels, exception slots, suspends,
  context) and, for `llvm.new()`, the assembler. `func`/`coro_fn` compile into a child builder and take its units
  (a public name given twice is `func`'s error). `define_fn` records a unit; `render` gathers the needs closure
  (`lneeds.gather`: a unit is taken when its own needs are gathered, so each is included once by identity; needs by
  id; dependency cells read for their units; a dependency used but never implemented is a panic naming it: a
  library author's mistake that only an application's assembly can find, and an object method declares no
  exception), merges structs through `use_struct`, globals/constants by symbol, externs by key, then renders every
  unit under its own subprogram.
- `func_dep`/`func_declare`+`func_impl` compile the body when it is given, into a builder of the dependency's
  identity (`_dep_compile`); the body's errors go to the cell (on both paths) and the dependency's first use
  (`h_funcdep_call`, a failing host function) fails with them, so every existing call site keeps its shape. The
  dependency value carries no body (`lfdep{id, name, params, ty, strict, cell, sip}`: a second `func_impl` is found by
  the cell). `h_funcdep_call` records the cell in the builder's `uses` and calls `@<sym_of(name, id)>`.
- Symbols: `target_mb.sym_of(hint, id)` = `<ident(hint)>.<ident(canonical unique)>`; `mint` = that over the
  builder's identity plus a counter (globals, cstrs); structs are named by identity at `llvm.struct`/`struct_tail`.
- SipHash is a dependency like any other: `c_sip_dep` compiles its body once, when llvm-ir-22.atz itself
  compiles, into the module's one cell (`sip_cell`, bound after the definitions block). The definitions block
  cannot see values bound after it, so the module's exported entry points hand the cell to every builder they
  make: `new` (the assembler), `func_dep`/`func_dep_strict`/`func_declare` (wrappers over the host functions,
  `SIP_FACTORIES`; a dependency carries the cell as `sip`, so `func_impl` compiles with it), and `child` copies
  its parent's. A builder's `sip_cell` is that cell; a hash calls the dependency by `sip_fn_id`.
- `module_defs`/`def_once` are no longer used by llvm, wasm or js (glsl only).

## wasm (landed 2026-11-13, uncommitted)

- `wfunc`: the unit `{sym, name, public, sig, insts, locals, frame, fp, loc, needs}`; `wneeds` `{id, data, meta,
  funcs, uses, stack}` shares the builder's lists. `wcell` `{id, name, unit, errs}` as llvm's; `wfdep` carries its
  cell (`c_func_dep` compiles at definition, `func_impl` on `set_body`; `h_funcdep_call` records the cell in the
  builder's `uses` and calls `$<sym_of(name, id)>`; `h_key_index` yields the symbol the same way for references).
- Data items have no addresses until assembly: `wdata` `{name, bytes, size, align, relocs}` (`data_at` adds an item
  once by name; `data_once`/`alloc_once` name a dependency's item by identity, `mint` names the builder's). A
  value's address is a `wsrc` `addr` source over the item name (`_gval`), a function reference a `tbl` source over the
  symbol (`fn_ref`); both render to `i32.const` from the assembler's layout and table. A segment holding function
  references (`fnref_dep`) or addresses (`data_fn{..., relocs: [{index, decl}]}`) stores zero bytes plus `wreloc`
  `{at, kind: table|addr, sym}`, patched at render. `mod.addr(decl)` is gone.
- `wmod` is the per-function builder (`child(id)`, own counters, labels, locals, frame, `uses_stack`) and, for
  `wasm.new()`, the assembler: `render` (its layout state is the render's own) gathers the needs closure
  (`wneeds.gather`, as llvm's), merges imports by key, lays out every item once (by name, at its
  alignment), places the shadow stack after the data when any unit uses it, renders each unit (`render_insts` over
  the unit's locals; frames resolved against the assembler's table), then the data segments (relocations patched),
  the table, the functions and the public units' exports.
- A `wtarget`'s function compile is its builder's (`fn_id` = `mod.id`) for module code and the function compiled
  in it alike (as llvm's), so a parameter's binding and the body's events share one tracker key: raster-brush's
  `br_step` held `mut(job.strokes)` across `br_dab(job)` and was accepted only because wasm keyed the two apart;
  fixed to copy the dab out first.
- `wfdep{id, name, params, ty, cell, sip}` carries no body; SipHash as llvm's (`c_sip_dep`, the cell handed
  through `new`/`func_dep`/`func_declare`).

## js (landed 2026-11-13, uncommitted)

- `jfunc`: the unit `{sym, name, lines, needs}`; lines are `jline{text, loc}` (locations, not frame indices: the
  assembler's frame table resolves them at render); `jneeds` `{id, funcs, stmts, uses}`; `jcell` as the others;
  `jfdep` carries its cell (`func_impl` compiles on `set_body`; an `impl`'s methods are dependencies compiled when the
  impl is made). Using a dependency (`jfdep`'s cast to its function type) records the cell and names the symbol
  `<name>$<identity>` (`_sym_of`: `$` separators, a valid js identifier); `mint` is that over the builder plus a
  counter.
- `jmod` is the per-function builder (`child(id)`; `func`/`func_gen` compile into one and take its unit) and, for
  `js()`, the assembler: `render` gathers the needs closure, emits every unit's
  lines, then the other builders' module statements (declared variables), the module's own statements and exports.
  `jtarget{mod}` implements `fn_id_i` by its builder's id. `jfdep{id, name, params, ty, cell}` carries no body.
- `target_mb.def_func_once` is deleted; `module_defs`/`def_once` remain for glsl only.

## Tracker and import (landed with llvm)

- values.atz `fn_id_i`: a target context names the function compile it stands for (`ltarget`: its builder's id;
  `wtarget`/`jtarget`: the builder's id) and `no_fn_key` for contexts without one.
  lifetimes.atz keeps `cur` per key, each generation's owner key (`copy_gen{src, key}` sets it; `cur_gen(key)`
  starts a function's first generation from the empty one) and the fork/merge bursts per key; `event`/`fork_gen`/
  `merge_gen` find the key from the generation (a merge of generations of different keys is a panic), `cur_gen`
  from `key_of(xx, loc)` (borrows.py; tagged.py's union bindings too). ConstEval skips control-ended branches in
  match/if/try merges (compiler).
- Compiler: an object instance with an artifact id is imported in two phases (`sourceObjectConstructorEmpty`,
  registered early, data imported, `sourceObjectInstanceAdopt`), so a dependency's cell → unit → needs → cell cycle
  imports.

## Migration

1. llvm: unit record + compile context (`_fn_method` fills a unit; `render_insts` moves to the assembler; debug
   nodes numbered at render), identity symbols, items by identity. Behaviour-preserving within one compile: all
   llvm groups green.
2. llvm: dependencies compile at definition (`func_dep` makes the unit; `h_funcdep_define` only records the need),
   unit export, importer assembly. Acceptance: tests/llvm, tests/net, tests/sqlite, tests/model (inarybay-llvm),
   tests/postgres, tests/matrix.
3. wasm: the same two steps; data layout at assembly. Acceptance: tests/wasm, tests/editor, tests/collections,
   tests/memory, tests/matrix, calligraphy.
4. js. 5. Tracker cursor per function compile; ended-branch merge semantics on for good; postgres test green.
