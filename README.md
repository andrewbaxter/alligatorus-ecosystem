# alligatorus-ecosystem

Modules for the [alligatorus](https://github.com/andrewbaxter/alligatorus) compiler: targets (llvm
ir, wat, js, glsl), bindings (libc, wasi, pipewire, webidl, the merman editor), memory and collection
libraries, and apps built on them.

- `code/<project>/*.atz` are the modules, zstd-compressed compact SourceModule JSON, and they are the source:
  edited with `merman-tool` (below), never generated. Each is a root `at build` or `at run` takes; modules
  import each other by relative path.
- `tests/<project>/*.att` are the tests `at test tests` runs, in parallel in one compiler process. Each is JSON
  naming a `module` (relative to the file) and a `mode`: `run` runs the app with `stdin` and compares its exact
  `stdout` and exit `status` (0 when absent); `build_fail` expects the build to fail (the error's text is for
  humans and is never checked; a test that needs the error's kind triggers the failure in its own code and matches
  the result there); `build` expects it to succeed, writes the export paths in `files` (`{"name": [segment, ...]}`) and the
  root's compile log (`log`, a file name) into a directory, and then runs the `check` command (from the test's
  directory, with that directory in `OUT`), which must exit 0. `exclusive` names resources the test's processes hold
  alone (`chromium`), `timeout` bounds them in seconds (300 when absent). Shared check helpers are in
  `tests/tools/`. The browser checks need node, chromium (`CHROMIUM`) and binaryen's `wasm-as`.

CI builds the compiler from the alligatorus repository (from the branch named like the one under
test when it exists, else master) and merman-tool from its merman submodule, checks the modules
(`merman-tool check code`, `merman-tool dups --budget code`) and runs the tests.


## Modules are the source

`code/**/*.atz` are written and changed as module JSON with `merman-tool` (from the merman checkout of the
compiler; the compiler repo's `tools/merman-tool` builds and runs it, `tools/at` runs the compiler). References are
`FILE#ID` (the JSON object whose `id` is ID) followed by an optional jq path (`#16.variant.bind.value`):

- read: `defs FILE` (top-level binds), `get FILE REF [--depth N]`, `context FILE REF` (the enclosing elements and
  their names), `names FILE REF`, `imports FILE|DIR`, `find FILE PATTERN [--within REF]`.
- edit (syntax-checked, ids assigned, one atomic write; `--out COPY` writes a copy instead): `set`, `delete`,
  `insert FILE REF before|after|into`, `replace FILE PATTERN TEMPLATE` (`{"$hole":"name"}` binds and substitutes, `{"$literal":V}` is V uninterpreted, all other JSON structural), `delete-matching`, `copy`,
  `move`, `extract FILE REF NAME [--all]`, and `batch FILE` (a JSON array of those operations on stdin, applied
  together or not at all).
- errors: `at build X.atz | merman-tool errors` prints each error's site chain with the context of every site.
- compare: `diff A B [--expect-same]` (id-insensitive); a refactor that must not change behaviour is checked with
  `--expect-same` against the previous module, and the tests of the modules importing it run.

The gates, run by CI over `code`: `merman-tool check` (every module parses, ids unique and assigned) and
`merman-tool dups --budget` (copied-subtree share <= 15%, no repeated subtree >= 200 nodes, no top-level expression
over 20,000 nodes). The modules must be idiomatic alligatorus: a helper used more than once is one function or bound
constant plus calls, not a pasted copy at every use; a module is many top-level binds, not one expression. A review
that calls ecosystem work idiomatic includes `dups` output for the touched modules and, for a refactor,
`merman-tool diff OLD NEW`. Test expectations (`tests/**`, including the `.att` files and recorded oracle outputs)
are sources too and are edited directly.

## Projects

Platform-specific modules come per architecture (`_x86_64`, `_wasm32`) or per triple
(`_x86_64_unknown_linux_gnu`, `_wasm32_unknown_wasi`); tests are the `*_test*`, `*_error_*`, `*_fail_*` and `*_trap_*`
modules next to what they test, with their `.att` files under `tests/<project>/`.

| project | modules |
|---|---|
| `core` | `values.atz` (the type aspects every library answers: drop, element, the thread aspects `send`/`sync`/`detach`), `errs.atz` (error values), `meta.atz` (code-carried meta), `elem_view.atz` (element views over places), `source_map.atz` / `source_map_wasm.atz` (source maps and the frame table), `const_*_library.atz` (const-evaluation libraries under test) |
| `llvm` | `llvm_ir_22_<arch>.atz` (the LLVM IR 22 output target) over `llvm_ir_22_types_<arch>.atz` and `llvm_arch_<arch>.atz` (`llvm_<arch>.atz` wraps it); `llvm_coroutine_dependency_library_<arch>.atz` (coroutine support); `coroutine_dynamic_llvm_*`, `struct_tail_dynamic_library_*` |
| `javascript` | `js_es2020.atz` (the ES2020 output target) over `js_es2020_types.atz`, with host declarations in `js_es2020_host.atz` |
| `glsl` | `glsl_es_3_00.atz` (the GLSL ES 3.00 target) over `glsl_es_3_00_types.atz`, host table `glsl_es_3_00_host.atz` |
| `jvm` | `jvm_class_file.atz`, `jvm_assembler.atz`, `jvm_jar.atz`, and the java target `java.atz` over `java_types.atz` (docs/java-target.md) |
| `matrix` | `matrix.atz`, the target acceptance program over a per-target spec, and one `matrix_<target>_<case>.atz` per target and case |
| `libc`, `wasi`, `pipewire`, `sqlite`, `net` | sys bindings: `libc_core_<arch>.atz` / `libc_hosted_<triple>.atz` / `libc_linux.atz`; `wasi_0_1.atz`; `pipewire_1_6.atz` and `spa_pod_1_6.atz`; `sqlite_raw_3_51.atz` (externs) under `sqlite_3_51.atz` and `sqlite_rarray_3_51.atz`; `socket_raw.atz` under `socket.atz` |
| `platform` | `platform_linux.atz`, `platform_wasi.atz` and their `_heap_check` variants (per platform: the program entry `main_function` and the app `build`) |
| `memory` | `destructor.atz` / `destructor_sys.atz` (owned types), `lifetimes.atz` / `lifetimes_sys.atz` (the borrow tracker), `readonly.atz`, `box_llvm_<arch>.atz`, `cell_llvm_<arch>.atz`, `shared_llvm_<arch>.atz`, `shared_atomic_llvm_<arch>.atz`, `static_llvm_<arch>.atz` |
| `collections` | llvm collections per arch: `vec_llvm` (over `vec_llvm_sys`), `slice_llvm`, `map_llvm`, `set_llvm`, `idmap_llvm`, `option_llvm`, `record_llvm`, `union_llvm`, `enum_llvm`, `closure_llvm`, `handle_llvm`, `interface_llvm`, `interface_tagged_llvm` |
| `numeric` | `math_llvm_<arch>.atz`, `random_llvm_<arch>.atz`, `text_llvm_<arch>.atz` |
| `compress` | `crc32.atz`, `inflate.atz`, `zip_reader.atz` (docs/compress.md) |
| `model` | `inarybay.atz` (binary format schemas), `inarybay_dynamic.atz` and `inarybay_llvm_<arch>.atz` (their codecs per target), and the format modules `inarybay_llvm_formats_*` |
| `json` | see below |
| `css` | `css.atz` (CSS checked against the spec's definitions, `css_definitions.atz`) and `css_classes.atz` |
| `http` | `http_protocol.atz`, `http.atz`, `http_instrumented.atz` |
| `uv` | see below |
| `postgres` | `postgres_protocol.atz` (the frontend/backend protocol as an inarybay schema), `postgres.atz` (a blocking client over `socket.atz`), `postgres_uv.atz` (the client on the uv executor) |
| `goodormning` | `good_ormning_pg.atz`, `good_ormning_mariadb.atz` `good_ormning_sqlite.atz`: the good-ormning query and migration libraries, with the port's test databases `good_ormning_*_db_*` |
| `jiff` | the jiff port: `jiff_core_*.atz` (civil, duration, span, timestamp, zoned, tz/tzdb/tzif/posix/zic, the formatters) and `jiff_dynamic.atz` |
| `web` | `webidl.atz` (with `_types`, `_host`, `_js`, `_llvm`, `_llvm_types`), `platform_browser.atz`, `crt_browser.atz`, `webgl_uniforms.atz`, and the apps `hello_web.atz`, `web_wiggle.atz` |
| `editor`, `merman` | the calligraphy editor (`calligraphy.atz`, `editor_*`, `raster_*`, `vector_spline_*`, `image_png_*`) and the merman editor bindings (`merman_editor.atz`, `stylus_recorder.atz`) |
| `synth`, `wasm32` | apps: `synth_midi_sine.atz` (a pipewire MIDI synth), `hello_wasm32.atz` |

## json

`json.atz` is the parsing and serializing logic of json, belonging to no target: const functions that stage it
over a record of ops (the event constructors, a reader, the target's int and byte types, and a state value
whose fields are the parser's registers and byte vecs). Nothing in it is staged per use.

`json_llvm_core_<arch>.atz` and `json_llvm_<arch>.atz` (x86_64, wasm32) give that logic a representation on llvm:
`parser({name, read})` yields owned parser handles (destructor.atz) over a constant reader function, and
`writer({name, write})` owned writer handles over a constant sink; their `_new`, `_free`, `_next` and writer
piece functions are dependencies (`func_dep`), defined once per reader or sink however many parsers or writers a
module makes. A parser's `next()` consumes one value or structural token and yields an event of a per-target
union (`end`, `error(code)`, `null`, `bool(v)`, `number(s)`, `string(s)`, `key(s)` and the container events;
`s` a byte slice of the parser's data vec), read with `match`. There is no depth limit. `slice_reader` reads a
document in memory and `vec_writer` collects output in a byte vec.

`json_js.atz` gives it to the js target, and `json_dynamic.atz` gives the same logic to the dynamic target (the one `builtins.define` builds for): a
`bytebuf` object over a `list(ubyte)`, a `reader` over one, a `parser` object whose `next()` yields a source
union event, and a `writer` object collecting compact json.

The apps `json_echo_<triple>.atz` read a document from stdin and write it back out compactly;
`json_two_<triple>.atz` parse two documents at once through one parser definition; `json_echo_dynamic.atz` echoes
`json_echo_dynamic.json` at compile time and prints the result through an llvm app.

## uv

`libuv_1_52.atz` is the sys layer over libuv (externs, the public structs, constants; the thread functions and the
sizes of the opaque thread structs among them). `executor_uv_core.atz` is the scheduler on raw pointers: a group of
libuv loops, each on a thread of its own, tasks that never migrate, inboxes with a cross-thread wake, operations and
channel primitives; it imports no safety library. `executor_uv.atz` is the typed layer apps use: owned streams,
files, buffers, events and pending operations (destructor.atz, lifetimes.atz), coroutine spawns checked at compile
time (`task`: the frame's parameter types pass values.atz's `detach` walk; `task_on`, `spawn_join_on`: `send` too),
`channel(T)` (one receiver, counted senders, a receive awaited like any operation), `spawn_join` (the result through
a channel) and `group(n)`, the executor as a value: loop handles name where tasks run and where resources live;
nothing is global or thread-local. `mutex_uv.atz` is the box's mutex variant (`box_llvm_<arch>.atz`'s shape) (an element behind `uv_mutex_t`, reached
through an owned guard). The thread aspects themselves (`send`, `sync`, `detach`: refusal-style answers, fail-closed
walks over a type's parts, `is_send`/`is_sync`/`is_detach` constants) live in `core/values.atz`; the lifetime library
answers them for borrows, levels and loans, owned types declare theirs (`destructor.type_thread`), and
`memory/shared_atomic_llvm_<arch>.atz` (an atomically counted shared pointer, requiring a `send` and `sync` element) is what threads
share; `memory/static_llvm_<arch>.atz` is the opt-in global: a slot of one `sync` element, initialized once and read through a
handle on any thread (the executor itself imposes no global on anyone). Tests: `tests/uv` (the executor, the threaded run test with its build-fail variants, the static HTTP server
and the threaded echo server), `tests/memory/thread_aspects_test.att`, `tests/llvm/llvm_atomic_test*`.
