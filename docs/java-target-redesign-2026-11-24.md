# Java target redesign (2026-11-24)

The review of the `java` branch (compiler 886bfee5, ecosystem a91c33a4) found the target to be a port of the js
target's object model onto bytecode. The user decided: keep the class file, jar and assembler layers and the
compiler-facing hook plumbing; redo the target's declaration layer and host surface so each declaration lowers to
what the JVM natively has. This document is the contract for that work. The project rules apply throughout: no
placeholders, no fallbacks, one type has one representation, errors are panics (caller bugs) or captured
`eresult`s (anything a user program can cause), reverse-specificity names, `merman-tool dups --budget` at zero; the `.atz` modules are the source, edited with
`merman-tool`.

## Layer 1: jvm-classfile.atz (fixes)

- `attr_decode`/`attr_encode` total: `Other` carries `{name_index, info}`; no panic arm.
- Modified UTF-8 decode: the surrogate-pair branch checks the low half's lead bytes (`ED`, `(b4 & F0) == B0`);
  anything else in the `ED A0..BF` range is a lone surrogate and panics as the docstring says; drop the no-op
  `& 0xFF`.
- Manifest: lines longer than 72 bytes are continued (`\r\n` + space), per the JAR spec.
- Reserved frame tags 128..246 are rejected on read (a `check` node); `invokeinterface.zero`/`invokedynamic.zero`
  are `const_` 0 like `magic`.
- Naming: `CodeAttr` -> `AttrCode`, `RecordAttr` -> `AttrRecord`, `WideInsn` -> `InsnWide`, `WideIinc` ->
  `InsnWideIinc`, `newarray_index` -> `newarray_type`, `short_frame` -> `same_frame` (the 0..127 variant).
- Dedupe: `u`/`fields`/`_n` live once (in `iby_mirror` or a shared helper used by classfile, jar and
  postgres/proto); `run_multi` and `run_parts` share one implementation; the bytes->list(ubyte) loop and the
  tests' exec/check helpers exist once (one module in `code/jvm` the tests import).
- Test fixture extended so every modeled attribute round-trips (`throws`, a generic local and `Signature`, a
  `record`, a nested class with `NestHost`/`NestMembers`/`InnerClasses`/`EnclosingMethod`, `sealed`/
  `PermittedSubclasses`, `-parameters`/`MethodParameters`, an annotation -> `Other`), still byte-identical.
- Doc lists what is not modeled (annotations, modules) as `Other`.

## Layer 2: jvm-asm.atz (fixes and additions)

Fixes:
- Frames at an offset shared by several marks: the frame emitted is the frame of the first real instruction at
  that offset (the join of every incoming edge), not the first mark's.
- Every real instruction that no path reaches is an error (not only branch targets).
- A label jumped to, used in a handler or in a switch but never marked is an error; a label marked after the last
  instruction is an error (as is a `line` there); a handler needs `start < end`.
- `lookupswitch` matches must be strictly increasing (error otherwise).
- `invokespecial <init>` on `uninitialized(offset)` yields the class named by that `new` (the `uninit` variant
  carries the class name).
- `second` is not a verification type: locals are `vt` entries where a long/double occupies its slot and the next
  slot is implied (`top` in the model's own bookkeeping or a width-aware local list), never a union variant.
- Dead `cell` record removed; `m.jump`/`m.local`/`m.field`/`m.type_op`/`m.invoke` check the opcode family at the
  call; `invokeinterface` and handle kind 9 imply `itf`.
- Limits are captured errors, not wraps: code length, `max_stack`, `max_locals`, pool slots, interface/field/
  method counts, parameter slots (255), `iinc` delta i16, exception table and line entries all checked;
  `c.bytes(())` returns `eresult(list(ubyte))` with error type `asm.error_type` (one record `{message}`), the
  codec's error folded into it. Caller bugs (stack underflow, unmarked labels, dead code, wrong opcode family)
  stay panics.

Additions the target needs:
- `class_new({name, super_name, interfaces, flags, major, supers})`: `supers` is `map(str, str)` from a class name
  to its superclass for every class the caller knows; `vt_merge` of two object types walks both chains to the
  nearest common superclass (unknown names have `java/lang/Object` as super); array types join by element
  (reference elements: `[` + join; otherwise `java/lang/Object`); `null` joins with anything to that type.
- `m.throws(name)`: the method's `Exceptions` attribute (one entry per call).
- `c.permitted(name)`: the class's `PermittedSubclasses` attribute.
- `m.ldc(c_handle(...))` already pushes a `MethodHandle`; `m.invoke` of `java/lang/invoke/MethodHandle.invokeExact`
  with an arbitrary descriptor is an ordinary `invokevirtual` (the effect follows the descriptor).
- Stats: `c.pool_slots(())` -> int (the slots used so far), for the target's holder packing check.

Tests (`jvm_assembler_test.atz`, run by the JVM verifier): a constructor (`uninitializedThis`), `new`+`<init>` of another
class, two classes merging to a declared common superclass through `supers`, two marks at one offset with
different incoming frames, a local index > 255 (`wide`), an interface method call, nested handlers, every `dup*`/
`swap`/`pop2` form, arrays (`newarray`, `anewarray`, `aaload`, `arraylength`), `checkcast`/`instanceof`, double
constants, `MethodHandle.invokeExact` through an `ldc` handle, `throws`, `permitted`; plus expected-failure
cases through `at test` `build_fail` where a limit is exceeded (code length) and through panics for caller bugs
(unmarked label, dead code), each exercised in a small module of its own.

## Layer 3: java.atz (the target, redone)

### Representation

- `vunit {sym, spec: vclass (symbolic), needs, loc}`: a class *specification*, not bytes. Every class is
  assembled at `app` time, once the whole program is known: the hierarchy map for frames comes from the units'
  `super_name`s, function symbols are relocated into holder classes, and assembly errors (limits) are reported at
  the unit's `loc` as compile errors.
- `vclass` gains `permitted: list(str)`; `vmethod` gains `throws: list(str)`.
- `vinsn` gains `call_fn {sym, desc}` (resolved to `invokestatic Holder.method`) and `push_fn {sym, desc}`
  (resolved to `ldc MethodHandle(REF_invokeStatic Holder.method desc)`); `try_catch.catch` is a *landing key*
  whose class is resolved at the end of the function (see Exceptions). `vsrc` keeps `sym` (a function symbol) and
  `smethod` (a JDK static method); loading either pushes a `MethodHandle` constant.
- Every value still lives in a local between statements (verifier-simple); unchanged hooks for blocks, exits,
  landings, loops, if/match arms.

### Types

- Numeric: `byte`, `short`, `char` (new: `C`, 0..65535, narrows with `i2c`), `int`, `long`, `float`, `double`.
  `lt`/`le` on floats use `fcmpg`/`dcmpg`, `gt`/`ge` use `fcmpl`/`dcmpl` (NaN false both ways). `bool`,
  `string` (concat, equals, compareTo, length), `unit` (payload-less variants; `()`), `void` (results only:
  rejected as a field, parameter, variant or array element type with a compile error).
- `fn{params, ret}` / `fn_throws{params, ret, throws}`: JVM type `Ljava/lang/invoke/MethodHandle;`. A call of a
  value whose source is a symbol is `invokestatic` (direct); of any other source is `aload; args;
  invokevirtual MethodHandle.invokeExact(desc)`. Binding, passing, storing fn values all work (they are values).
- `array{elem}` (new): `[` + elem desc; `a.length` (int, `arrayarraylength`), `a.at(i)` a place (`*aload`/`*astore`
  by elem sort), `java.array_new{elem}(len)`; a tuple literal converts to an array literal. `main`'s `args` is
  bound in the body as `array{string}`.
- `null_of{ty}` (new): the null of a reference type (a const fn yielding a value; `aconst_null`).
- `is{ty}(v)` -> bool (`instanceof`), `cast{ty}(v)` -> `ty` (`checkcast`) (new), on reference types.

### Declarations

- Records: `record_declare{name}` / `record_impl{rec, fields}` (and anonymous `record{fields}`): a `public final
  class <name>$<id>` with a **named** public field per key (a str key whose text has none of `. ; [ /` is the field
  name; any other key is `k_` + `ident_of(canonical text)`), a canonical constructor `<init>(fields...)V`
  assigning them, and `equals`/`hashCode`/`toString` through `invokedynamic`
  `java/lang/runtime/ObjectMethods.bootstrap` (args: the class, the field names joined by `;`, one
  `REF_getField` handle per field). Fields stay non-final because the language assigns record fields (`r.k = v`
  is a place). A record literal converts field by field: loads then `new; dup; loads; invokespecial <init>`. `==`
  / `!=` on records are `equals`.
- Exceptions: `exception_declare{name}` / `exception_impl{exc, fields}` (new): the same shape as a record but
  `extends java/lang/Exception` (the constructor calls `Exception.<init>()V` first). Any reference type whose class
  is a `Throwable` may be an exception type (`fn_throws.throws`): a declared exception or a `host_class`
  (`java/io/IOException`). The JVM verifier is the check that a host class is throwable.
- Tagged unions / options: `tagged_declare{name}` / `tagged_impl{ty, variants}`: a `public abstract class U`
  with `PermittedSubclasses` naming every variant class, and one `public final class U$<variant>` per variant
  (`extends U`) holding `public final <T> value` for a payload other than `unit` and a constructor `(T)V` (or
  `()V`). `variant{ty, key}` constructs; `match` tests with `instanceof U$V` and extracts with `checkcast U$V;
  getfield value` (a `unit` payload extracts to `0`). The union's units are the base plus one per variant.
- Interfaces: `object{name}` / `members{object, methods}` -> a JVM interface (unchanged). `method_ref{object,
  name}` unchanged; `o.m(args)` is `invokeinterface`.
- Implementations: `impl{name, object, inner, methods}`: `public final class <name>$<id> implements I` with a
  `public final <inner> inner` field, a constructor `(inner)V`, and **each method compiled as an instance method
  of the class**: `this` in local 0, the parameters from local 1, `inner` loaded from the field into the slot
  after them at entry (the body binds `inner` and the parameter names); a `fn_throws` method gets `throws`. Method bodies compile when `impl` is evaluated; their errors
  are `impl`'s. `impl_new{ty}(inner)` is `new; dup; load; invokespecial <init>(inner)V`.
- Functions: `func_declare{name, params, ty}` / `func_impl{dep, body}`: a static method `<name>$<id>` with the
  fn descriptor, compiled at `func_impl` into a `vunit` whose spec is a *method* (the `vfunc` unit kind: `{sym,
  method: vmethod, needs, loc}`); `app` packs function methods into holder classes `Fn$0`, `Fn$1`, ... while the
  sum of each method's pool upper bound (6 slots per pool-referencing instruction, 2 for a long/double constant)
  stays under 60000 slots; `call_fn`/`push_fn` are relocated to `Holder.sym` before assembly. Function values are
  method handles (above).
- Statics: `static_fn{owner, name, ty}` (a `MethodHandle` constant / direct `invokestatic`), `static_field{owner,
  name, ty}` (a place) unchanged.
- Host: `host_class{name}` / `host_interface{name}` (new) both `vt_obj` (`host` true, `itf` by kind); `members
  {object, methods, fields}` (`fields` new: instance fields as places, `getfield`/`putfield`); `host_new{cls,
  params}` (new): a constructor callable (`new; dup; args; invokespecial <init>`); methods on a host interface
  are `invokeinterface`, on a host class `invokevirtual`.

### Exceptions and control

- `throw(v)`: `v` converted to the function's current exception type (a class), then `goto` the landing (the
  exception on the stack) or `athrow`. `panic(msg)`: `new java/lang/Error(msg); athrow`. No runtime classes:
  `AtThrown` and `AtPanic` are gone.
- `guarded{inner, dest}`: an exception table entry whose catch class is the class of landing `dest`, resolved at the
  end of the function from the landings the hooks recorded: `cast_exception{key, callee_exc, ..}` records
  `callee_exc`'s class for `key`; `try_catch_finally` records the catch slot's type for `catch_handler`;
  `exc_cleanup{key, parent}` records "same as `parent`" (or the function's exception type when there is none).
  Nothing else is caught: a JDK `RuntimeException` inside a guarded region propagates as in Java.
- `cast_exception` converts through the type aspects (identical classes: no code, no landing); a conversion
  between distinct exception classes is a compile error, as in Java's checked exceptions.
- A `try`'s catch landing stores the exception straight into the catch slot (its type is the class).
- Functions declare their exception class in `Exceptions`.

### Module and app

- `java.new(())` -> module; `m.run(staged)` compiles `main` (`args` bound); `m.app(())` gathers every unit
  reachable (functions, type classes, impls, exceptions), packs functions into holders, relocates, assembles each
  class with the hierarchy map, and yields the jar app. Assembly errors are compile errors at the unit's `loc`.

### Matrix kit and tests

- A matrix case's failing exit reads the case's exit argument; no target-name branching.
- Matrix cases unchanged in meaning; the `matrix_java_*.atz` modules updated.
- `java_test.atz` grows into the doc-claimed coverage: strings, throw/try with a declared exception and a host
  exception (`Integer.parseInt` -> `NumberFormatException` via `fn_throws`), function values (bound, passed,
  stored in a record field), NaN comparisons, `args`, arrays, a host interface (`java/util/List` through
  `ArrayList`), `host_new`, instance fields, `null_of`/`is`/`cast`, `char`, records' `equals`/`toString`
  through `println`.

## Order of work

1. Layer 1 and layer 2 in parallel (independent files); each edits its `.atz` modules and passes its tests.
2. Layer 3 on the new assembler API; update `java.atz`, `java_test.atz`, every `matrix_java_*.atz`; run
   `tests/jvm` and `tests/matrix/matrix_java_*`.
3. `merman-tool check` and `merman-tool dups --budget` on every touched module, docs/java-target.md rewritten to
   describe what exists.
