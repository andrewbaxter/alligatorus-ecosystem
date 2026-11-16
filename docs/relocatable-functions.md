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
  it (`target_mb.sym_of`: `<name hint>.<unique canonical>`, `$` separators on js), so symbols are globally unique
  without a module-wide counter. A builder's own items (globals, cstrs, js function names) are named by `mint`:
  the same symbol over the builder's identity plus a per-builder counter.
- `lines`: the body **rendered** when the unit is made (as much work as possible is done up front, like a
  definition set's), as primitive lists: the text; the location (`QExprId`) each line is annotated with, run-length
  encoded (`locs` + `runs`: a run is a signed count of consecutive lines, positive at the next location, negative
  structural, so a location is stored once per instruction); and on wasm the relocations (`rel_at`/`rel_kind`/
  `rel_sym`: the lines whose immediate awaits a data address or table index). What a library cannot
  know is left to the assembler, and is link data, not text to cut: debug node numbers and frame indices (llvm's
  `, !dbg !N` suffix, wasm's `;;@ frames.json:` annotation line), data addresses and table indices (wasm's
  `i32.const` immediates). Callees are named by dependency identity, structs by struct identity, globals/constants/
  data items by item identity, labels/slots/registers by function-local names, so the text is final. Strings,
  locations and options export inline: a unit's lists are a few artifacts whatever the body's size (instruction
  records were one artifact each, with their operands: a library of a few thousand functions took minutes and
  tens of GB to import).
- `needs`: the dependencies it calls or references (by identity, with their values), the structs it uses, the
  globals/constants/data/alloc/cstr items it defines (with contents, size, alignment, no address), the externs/libs
  it imports (meta deps), the frame entries its locations need.
- per-function state that today lives on the module while a body compiles (`n`, `slots`, `labels`, `exc_slots`,
  `suspends`, `sp`, `strict`, coroutine state) lives on the unit's compile context instead: nested compiles are
  impossible by construction (a dependency used inside a body already has its unit).

The target record in the body's `ExprContext` (`ltarget{mod, fret}` / wasm's) points at the unit under
construction; the 190-odd `_xmod` sites keep their calls, the receiver changes type. A function body compiles in a
scope of its own, and the lifetimes tracker keys its generation cursor by that scope's body (`eval.scope_body`), so
"the current generation" is per function body (module-level code has its own).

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

A dependency value carries its cell, the cell its unit, instead of an expression. The unit, needs and cell types
form a cycle (unit → needs → uses → cell → unit), and the builders' `define` facility defines an object type in one
step (declare + impl), so a field that refers to a type defined after its record is typed `eval.value` and holds
the object as a constant object value (`target_mb.obj_value`: `value_object_const`; read back by `value_obj`:
`must_reinterpret`). Everything else in a unit is records, strings, ints, lists and locations; the record types get
exporters like every other value, and a dependency's `needs` reference other dependencies' cells, which export by
their own identity (artifact dedup by id). `types_expr` export stays for what genuinely is an expression (staged
bodies of const functions), never for target functions.

A dependency used but never implemented is found at assembly: `render` fails (`eresult`) with one error per such
use, at the use (`use_cell{cell, loc}` records the first use in each builder). The module object's `render` passes
the builder's `eresult` through unchanged: an object method has no exception channel (`method_impl` declares no
exception type), so it cannot throw; its callers are module-level code (the module's top level, or a definition
function declaring `list(expr_err)` such as web-wasm's `build`), which may, and unwrap it with `target_mb.module_must`
(`root_mode_finish`, `apps`, the matrix kits and every test module do).

### Tracker

lifetimes.atz keys `cur` by the function body (`eval.scope_body`). `ConstEval` skips control-ended branches in
match/if/try merges (landed, compiler); exited forks no longer need merging for bookkeeping because a body's
generations are its own.

## llvm (landed 2026-11-13, uncommitted)

- `lfunc`: the unit `{sym, name, public, head, lines, locs, runs, loc, needs}` (`head` the define line up to its
  `!dbg`: linkage, result, symbol, parameters, attributes incl. `strictfp`; `lines` the allocas then
  `render_insts`'s text, `locs` + `runs` run-length encoded, see Design); `lneeds` `{id, structs,
  globals, constants, meta, funcs, uses}` shares the builder's lists (exported with the unit; `needs` and a cell's
  `unit` are `eval.value`, see Exports). `lcell` `{id, name, unit, errs}` is a dependency's cell
  (`target_mb.dep_cell`): made at declaration, filled by the compile (the unit, or the body's compile errors);
  `lfdep` carries its cell. `uses` is a list of `ldepuse` `{cell, loc}` (`target_mb.dep_use`/`use_cell_method`).
- `lmod` is both the per-function builder (`child(id)`, `target_mb.builder_child`: own counters, slots, labels,
  exception slots, suspends, context) and, for `llvm.new()`, the assembler. `func`/`coro_fn` compile into a child
  builder and take its units (a public name given twice is `func`'s error). `define_fn` records a unit; `render`
  (an `eresult`) gathers the needs closure (`lneeds.gather`, `target_mb.needs_gather`: a unit is taken when its own
  needs are gathered, so each is included once by identity; needs by id; dependency cells read for their units; a
  dependency used but never implemented is an error at its use, every one collected, the render's failure), merges
  structs through `use_struct`, globals/constants by symbol, externs by key, then renders every unit under its own
  subprogram: each line with a location gets `, !dbg !N` of that location's frame (`dbg_of`). `define_fn` renders
  (`render_insts` in the builder that compiled the body, strict as it is). Render-only state (`dbg`, `dbg_keys`,
  `frames`, `sp`, `struct_lines`) still lives on every builder.
- `func_dep`/`func_declare`+`func_impl` compile the body when it is given, into a builder of the dependency's
  identity (`_dep_compile`); the body's errors go to the cell (on both paths) and the dependency's first use
  (`h_funcdep_call`, a failing host function) fails with them, so every existing call site keeps its shape. The
  dependency value carries no body (`lfdep{id, name, params, ty, strict, cell, sip}`: a second `func_impl` is found by
  the cell). `h_funcdep_call` records the cell in the builder's `uses` and calls `@<sym_of(name, id)>`.
  `target_mb.dep_compile` compiles a body into a builder of the dependency's identity and panics unless that
  builder holds exactly one unit.
- Symbols: `target_mb.sym_of(hint, id)` = `<ident(hint)>.<ident(canonical unique)>`; `mint` = that over the
  builder's identity plus a counter (globals, cstrs); structs are named by identity at `llvm.struct`/`struct_tail`.
- SipHash is a dependency like any other, one per target module: its identities (`sip_key_id`, `sip_fn_id`) are
  made in the definitions block; `c_sip_dep`, called once after the block when llvm-ir-22.atz itself compiles,
  makes its cell and compiles the body into it, and the cell is handed to every builder: `new(cell)` (the module
  object's `m`), `child` copies the parent's, and the dependency factories that compile a body (`func_dep`,
  `func_dep_strict`, `func_declare` whose `func_impl` does: `SIP_FACTORIES`, host functions wrapped at the module
  level over `sip_cell`, carried on `lfdep.sip`) give it to the builder the body compiles in. Every hash
  (`target_mb.sip_hash_dep`) reads `sip_cell()` off the builder, calls the dependency by `sip_fn_id` and records
  the cell in the builder's uses. The threading exists because the definitions level cannot hold the cell: a
  definition set's constructor is a type, not a function, until the set is finished (after every host body is
  defined, and a host body lowers the bindings it refers to when it is defined), so no object is constructible
  there; and a builtin container made there (a `list(eval.value)` was tried) is a constant that every lowering
  copies, so `c_sip_dep`'s push never reaches the hash bodies. Only a value passed one stage up is shared.
- `module_defs`/`def_once` are no longer used by llvm, wasm or js (glsl only).

## wasm (landed 2026-11-13, uncommitted)

- `wfunc`: the unit `{sym, name, public, sig, lines, locs, runs, rel_at, rel_kind, rel_sym, loc, needs}` (`lines`
  the used locals' declarations then the body, rendered by `func_at` through `render_insts`; `locs` + `runs`
  run-length encoded; `rel_at`/`rel_kind`/`rel_sym` the relocated lines, `"addr"`/`"table"` over a symbol: the
  assembler appends the immediate); `wneeds`
  `{id, data, meta,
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
  alignment), places the shadow stack after the data when any unit uses it, writes each unit's lines (a frame
  annotation line before each line with a location, resolved against the assembler's table; a relocated line's
  immediate from the layout or the table), then the data segments (relocations patched), the table, the functions
  and the public units' exports.
- A function's body compiles in a scope of its own, so a parameter's binding and the body's events share one tracker
  key (`eval.scope_body`): raster-brush's `br_step` held `mut(job.strokes)` across `br_dab(job)` and was accepted
  only because wasm once keyed the two apart; fixed to copy the dab out first.
- `wfdep{id, name, params, ty, cell, sip}` carries no body; SipHash as llvm's (the cell made and compiled by
  `c_sip_dep`, threaded through `new(cell)`, `child` and the factories). `wcell`/`wdepuse`/`use_cell`/`child`/
  `wneeds.gather` are the target_mb helpers; `render` is an `eresult` as llvm's. Render-only state (`addrs`, `data_end`, `table`, `stack`, `frames`) still lives on
  every builder.

## js (landed 2026-11-13, uncommitted)

- `jfunc`: the unit `{sym, name, text, needs}`; `text` is a `jtext` `{lines, locs}` (the lines and, parallel, the
  locations they map to, not frame indices: the assembler's frame table resolves them at render; two primitive
  lists, as llvm's and wasm's); `jneeds` `{id, funcs, stmts: jtext, uses}`; `jcell` as the others;
  `jfdep` carries its cell (`func_impl` compiles on `set_body`; an `impl`'s methods are dependencies compiled when the
  impl is made). Using a dependency (`jfdep`'s cast to its function type) records the cell and names the symbol
  `<name>$<identity>` (`target_mb.sym_of` with `$` separators, a valid js identifier); `mint` is that over the
  builder plus a counter.
- `jmod` is the per-function builder (`child(id)`; `func`/`func_gen` compile into one and take its unit) and, for
  `js()`, the assembler: `render` (an `eresult`, as llvm's) gathers the needs closure, emits every unit's
  lines, then the other builders' module statements (declared variables), the module's own statements and exports.
  `jfdep{id, name, params, ty, cell}` carries no body. js functions have no public name (`func` always mints;
  `export{name, as}` names the module's exports) so `func` has no duplicate-name error; `export` is a method with
  no location to report a duplicate `as` at (open).
- `target_mb.def_func_once` is deleted; `module_defs`/`def_once` remain for glsl only.

## Tracker and import (landed with llvm)

- lifetimes.atz keeps `cur` per function body: master's `eval.scope_body` (the unique of the scope a body compiles
  in, kept by its nested scopes and branches) keys the generation cursor (`cur_gen(body)`, `curs`/`gen_body`);
  the per-target `fn_id_i` of the first version was dropped in favour of it when the branches merged. ConstEval skips
  control-ended branches in match/if/try merges (compiler).
- Compiler: an object instance with an artifact id is imported in two phases (`sourceObjectConstructorEmpty`,
  registered early, data imported, `sourceObjectInstanceAdopt`), so a dependency's cell → unit → needs → cell cycle
  imports.

## Migration

1. llvm: unit record + compile context (`_fn_method` fills a unit; debug nodes numbered at render), identity
   symbols, items by identity. Behaviour-preserving within one compile: all llvm groups green. (2026-11-16: units
   carry rendered lines; the first version kept instruction records and rendered in the assembler, which made every
   record an artifact.)
2. llvm: dependencies compile at definition (`func_dep` makes the unit; `h_funcdep_define` only records the need),
   unit export, importer assembly. Acceptance: tests/llvm, tests/net, tests/sqlite, tests/model (inarybay-llvm),
   tests/postgres, tests/matrix.
3. wasm: the same two steps; data layout at assembly. Acceptance: tests/wasm, tests/editor, tests/collections,
   tests/memory, tests/matrix, calligraphy.
4. js. 5. Tracker cursor per function body (master's `scope_body`); ended-branch merge semantics on for good;
   postgres test green.
