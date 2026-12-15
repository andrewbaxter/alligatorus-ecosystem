# JVM class files, an assembler and a java target

Three layers, all in the ecosystem project `jvm` (`code/jvm/`, `tests/jvm/`), bottom up. Each
layer is a dynamic-target library: it runs inside the compiler, as the llvm and js targets' rendering does, so
the java target can emit class files at compile time, and a self-hosted compiler running on the JVM can reuse the
same code for its own dynamic target (a class loader's `defineClass` host API is the one addition that needs).

## jvm_jar.atz

A jar writer as an inarybay schema with a write-only scope: local headers and data in order, the central
directory, the end record. Offsets and sizes are computed by `jar_bytes({main_class, entries})` from the entries'
lengths before the model value is written (inarybay places `at` regions by positions the caller supplies, so a
sequential write-only layout is simpler and reads nothing). An entry is `{name, method, crc, csize, usize, data}` and
is written verbatim: `data` is the bytes as they sit in an archive, stored (`method` 0) or deflated (`method` 8), with
the CRC-32 and both sizes the caller states, so an entry read out of another archive is re-emitted without inflating
it (the writer never compresses); `stored_entry((name, data))` is the uncompressed entry of `data` with its CRC and
sizes computed, `class_entry` the stored entry of a class. CRC-32 is crc32.atz's (the compress project,
docs/compress.md), re-exported. Reading a jar is zip_reader.atz's (the same project: the central directory, each
entry's raw or decoded data, inflate.atz for the deflated ones); the writer reads nothing. The jar holds
`META-INF/MANIFEST.MF` naming the main class (header lines continued every 72 bytes, as the JAR specification
requires), then every class by its internal name plus `.class`. A jar with bytes prepended is still a jar (readers
find the central directory from the end and rebase the offsets), so `app_bytes` is
`#!/bin/sh\nexec java -jar "$0" "$@"\n` + the jar and `app` the `builtins.app` of it, with no executor: `at run`
executes it directly.

## jvm_class_file.atz

The class file format (JVMS chapter 4) as a themodel model plus inarybay schemas, read and written byte for byte.

- `ClassFile {minor, major, constant_pool: list(CpEntry), access_flags, this_class, super_class, interfaces:
  list(u16), fields: list(Member), methods: list(Member), attributes: list(Attribute)}`; `Member {access_flags,
  name_index, descriptor_index, attributes}`; `Attribute {name_index, info: bytes}`.
- `CpEntry` is a union on the tag byte: `Utf8 {bytes}` (Modified UTF-8 stays bytes here; `mutf8.encode(text)` /
  `mutf8.decode(bytes)` are plain functions), `Integer`, `Float {bits}`, `Long`, `Double {bits}`, `Class`,
  `String`, `Fieldref`, `Methodref`, `InterfaceMethodref`, `NameAndType`, `MethodHandle`, `MethodType`, `Dynamic`,
  `InvokeDynamic`, `Module`, `Package`.
- The pool count counts slots and a `Long` or `Double` takes two. The pool is a `serial_custom` node whose
  functions loop over the slots calling the entry scope's generated reader and writer (a separate codec, built
  first, over the same model): the entries stay declarative, the slot rule is ten lines.
- Attributes are typed by their name, looked up in the pool, so the file-level schema keeps `info` as bytes and
  each attribute body is its own top-level scope (`code`, `stack_map_table`, `bootstrap_methods`, `exceptions`,
  `line_number_table`, `source_file`, `constant_value`, `inner_classes`, `signature`, `nest_host`,
  `nest_members`, `local_variable_table`, `method_parameters`, `enclosing_method`, `permitted_subclasses`,
  `record`); `attributes.decode(pool, attribute)` and `attributes.encode(pool, body)` convert.
- The `Code` attribute keeps its bytecode as bytes; `instructions.decode(bytes)` / `encode(list)` run the
  `instructions` scope over the code bytes alone: a `remaining_array` of `Instruction`, a union on the opcode (every
  JVMS opcode, with its operand record; `wide` is a variant holding its own opcode union). `tableswitch` and
  `lookupswitch` pad to 4 bytes from the start of the code, not of the instruction, so their operand bodies are
  `serial_custom` nodes padding by the reader's or writer's position (which is the offset in the code, as the
  code is decoded on its own).
- `StackMapTable` frames: the exact tags (247 to 255) are variants; the default variant takes the tag's value
  and reads one verification type when it is 64 to 127 (an `option` whose presence is derived from the tag).

Tested by compiling Java sources with `javac` (through `builtins.exec`), reading the class files, logging a
summary (pool size, members, attribute names, instruction counts, frame counts) and writing them back
byte-identical.

## jvm_assembler.atz

What ASM does for the compiler today, over the class file model:

- a class builder (`class_new({name, super_name, interfaces, flags, major, supers})`; `c.field`, `c.method`,
  `c.source`, `c.permitted` for a PermittedSubclasses attribute, `c.pool_slots(())` the slots interned so far; a
  method's instruction list with labels, exception table entries, line numbers and `m.throws` for an Exceptions
  attribute), constant pool interning by canonical key (a `Long`/`Double` takes two slots), `BootstrapMethods` built
  from the invokedynamic sites; `invokeinterface` and method handle kind 9 imply an InterfaceMethodref;
- label resolution in two passes, widening `goto` to `goto_w` and inverting conditional jumps around a `goto_w` when
  a branch leaves the 16-bit range (iterated until stable);
- `max_stack`/`max_locals` and `StackMapTable` frames by a worklist fixpoint over the control-flow graph: every
  instruction's effect on its incoming frame flows to its successors (the next instruction, jump and switch targets,
  the handlers covering it with the exception on an empty stack) and an instruction whose frame changed is revisited
  until nothing changes; verification types `top`, `int`, `float`, `long`, `double`, `null`, `uninitialized_this`,
  `uninitialized(offset, class)`, `object(class)`; a long or double local holds its slot and the next (`top` in the
  locals list, implied in the written frame); two object types join to their nearest common superclass through
  `supers` (a class name -> its superclass for every class the caller knows; an unknown name, an interface among
  them, has `java/lang/Object` as its superclass, as the JVM verifier treats interfaces), arrays join by element
  (`[` + the join of reference elements, `java/lang/Object` otherwise), `null` joins to the other type, different
  kinds to `top`; a `full_frame` at every branch target, handler start and widened-jump fall-through, from the frame
  of the first real instruction at that offset (the join of every edge into any label there);
- `c.bytes(())` -> the class file bytes, throwing `error_type` (`{message}`) when the class exceeds a class file
  limit (code length, `max_stack`, `max_locals`, exception table and line entries, pool slots, interfaces, fields,
  methods, parameter slots, a local index, an `iinc` delta, a line number), the class file codec's own refusal
  folded in; caller bugs panic (stack underflow, a local read before written, an opcode outside the call's family,
  `<init>` on an initialized value, unmarked or twice-marked labels, a label or `line` after the last instruction, an
  empty handler range, unreachable code, unsorted `lookupswitch` matches, instructions on an abstract or native
  method, `jsr`/`ret`, a class version below 50).

Tested by assembling classes and running them with `java` (whose verifier checks frames, stack depth and locals):
straight-line arithmetic, branches and loops, exception handlers (nested too), switches, a method with a jump past
32 KB, long and double constants and wide locals across a branch, invokedynamic through `StringConcatFactory`,
constructors (`uninitializedThis`, `new` + `<init>`), a join of two classes to a declared superclass through
`supers`, two labels at one offset with different incoming locals, a `wide` local index, an interface call, every
`dup*`/`swap`/`pop2` form, arrays, `checkcast`/`instanceof`, `MethodHandle.invokeExact` through an `ldc` handle,
`throws` and `permitted`; and by `build_fail` modules (`jvm-asm-fail-limit`, `-unmarked`, `-dead`) for a code length
past the limit (the captured error), an unmarked label and unreachable code (panics).

## java.atz

An output target over jvm-asm (`code/jvm/java_types.atz`: the target's types, hooks and declaration functions, as
its `inner_level`; `java.atz`: the target over it at host level), structured as js_es2020.atz: every value has one JVM type, declarations are the target's own classes,
function dependencies are static methods, host APIs (JDK classes, interfaces, methods, fields, constructors, statics)
are declared with their types. The value model applies (borrows are not materialized, as on js). Its matrix tests
(`code/matrix/matrix_java_*.atz` over `matrix.atz`) are the definition of done; the app is the jar described above.

### Representation

- `vunit {symbol, spec, needs, loc}`: a class specification, not bytes: `spec` is `cls{cls: vclass}` for a declared type's
  class or `fn{method: vmethod}` for a function's static method. Every class is assembled at `app`, once the whole
  program is known: the hierarchy map (`supers`) for frames comes from the class units' `super_name`s, function methods
  are packed into holder classes `Fn$0`, `Fn$1`, ... while each holder's pool upper bound (6 slots per
  pool-referencing instruction, 6 more per `invokedynamic` argument, 2 per long/double constant) stays under 60000 slots, and
  `call_function`/`push_function` are relocated to the holder before assembly; assembly errors (class file limits) are compile
  errors at the unit's `loc`.
- `vclass {name, super_name, interfaces, flags, fields, methods, permitted}`; `vmethod {name, descriptor, flags, insns,
  throws}`; `vinsn` the symbolic instructions (`no_operand`, `local`, `iinc`, `push_*`, `field`, `invoke`, `call_function`, `push_function`,
  `push_handle`, `invokedynamic {name, descriptor, handle: vconst, arguments: list(vconst)}`, `type_operation`, `newarray`, `jump`, `mark`,
  `guard`, `try_catch`, `line`); `vconst` is `class{name} | string{value} | handle{kind, owner, name, descriptor, interface}`; `vsrc` is
  where a value lives: `local | cint | clong | cfloat | cdouble | cstr | cnull | sfield | field{object_local, owner, name, descriptor}
  | elem | symbol | smethod`.
- Every value lives in a local between statements (the operand stack is empty at every landing and handler, so the
  frames the assembler computes are consistent); a `field` or `elem` source is a place (`getfield`/`putfield`,
  `*aload`/`*astore` by sort).
- The function-body builder (a `java_module` object, `new_module`) is one per function body (`child(id)`), with its locals counter, labels, exits, landings
  (`landing_classes`, `landing_parents`, `dest_used`, `catch_of`, `resolve_guards`), the function's exception class, the function
  units it holds (`funcs`), the type class units it uses (`type_units`, `use_unit`) and the dependency cells it uses
  (`uses`); `needs(())` is the record of the three, gathered transitively at `app`.

### Types

- Numeric `byte`, `short`, `char`, `int`, `long`, `float`, `double` (`lt`/`le` on floats use `fcmpg`/`dcmpg`, `gt`/`ge`
  `fcmpl`/`dcmpl`: NaN compares false both ways), `bool`, `string` (concat, equals, compareTo, length), `unit` (an int
  0: payload-less variants, `()`), `void` (results only; rejected as a parameter, member, field, variant or array
  element type).
- `function{parameters, return_type}` / `function_throws{parameters, return_type, throws}`: JVM type `Ljava/lang/invoke/MethodHandle;`. A call of a value
  whose source is a symbol or a JDK static is `invokestatic`; of any other value `invokevirtual
  MethodHandle.invokeExact(desc)`. `throws` is any throwable type (below).
- `array{elem}`: `a.length`, `a.at(i)` a place, `java.array_new{elem}(len)`; `main`'s `args` is `array{string}`.
- `null_of{type}` (`aconst_null`), `is{type}(v)` (`instanceof`), `cast{type}(v)` (`checkcast`) on reference types.

### Declarations and their JVM shapes

- Records: `record{fields}` (anonymous, `R$<id>`), `record_declare{name}` / `record_implementation{record, fields}` (`<name>$<id>`):
  `public final class` extending `java/lang/Object` with a **named** public field per key: a str key whose text is not
  empty and has none of `. ; [ /` is the field name as it is; any other key is `k_` + the identifier of its canonical
  text (`h_field_name`, one host function). A canonical constructor `<init>(fields...)V` (in canonical key order)
  assigns the fields; `equals(Ljava/lang/Object;)Z`, `hashCode()I` and `toString()Ljava/lang/String;` are
  `invokedynamic` sites bootstrapped by `java/lang/runtime/ObjectMethods.bootstrap` with the class, the field names
  joined by `;` and one `REF_getField` handle per field (the JVM accepts the bootstrap for a non-record class: no
  hand-written methods). Fields are not final: `r.k` is a place. A record literal converts field by field, then `new;
  dup; loads; invokespecial <init>`. `==` / `!=` on records are `equals` (`!=` negates with `iconst_1; ixor`).
- Exceptions: `exception_declare{name}` / `exception_implementation{exception, fields}`: the record machinery with `super_name`
  `java/lang/Exception` (the constructor calls `Exception.<init>()V` first). A throwable type is a declared exception
  or any `host_class` (the verifier is the check that a host class is a `Throwable`); `function_throws.throws` and `throw`
  require one. An exception is constructed from a record literal, thrown, caught by `try` into a slot of its type, and
  its fields read from the caught value.
- Tagged unions and options: `tagged_declare{name}` / `tagged_implementation{type, variants}` (`unit` for a payload-less variant):
  `public abstract class U` (flags public|abstract|super) whose `PermittedSubclasses` names every variant class, and
  per variant `public final class U$<field name of the key> extends U` holding `public final <T> value` (none for
  `unit`) with the constructor `(T)V` or `()V`. `variant{type, key}(v)` is `new U$V; dup; [load]; invokespecial
  <init>`; `match` tests with `aload; instanceof U$V` and extracts with `checkcast U$V; astore` then the `value` field
  of that local (a `unit` payload extracts to the constant `0`). The union's units are the base plus one per variant,
  all recorded by a use.
- Interfaces: `object{name}` / `members{object, methods, fields}` (`fields` must be empty for an interface) -> a JVM
  interface (`<name>$<id>`, public|interface|abstract, each method abstract with its `Exceptions`); `method_ref{object,
  name}` is the method called with the receiver first; `o.m(args)` is `invokeinterface`.
- Implementations: `implementation{name, object, inner, methods}`: `public final class <name>$<id> implements I` with a `public
  final <inner> inner` field and the constructor `(inner)V`; **each method is an instance method of the class**
  compiled when `implementation` is evaluated from its staged body in a builder of its own: `this` in local 0, the parameters
  from local 1, `inner` in the slot after them (loaded from the field at entry; the body binds `inner` and the
  parameter names); a `function_throws` method declares `Exceptions`; body errors are `implementation`'s. The class unit's needs are
  the methods' builders' merged. `impl_new{type}(inner)` is `new; dup; load; invokespecial <init>(inner)V`; the
  implementation converts to its interface type.
- Functions: `function_declare{name, parameters, type}` / `function_implementation{dependency, body}`: a static method `<name>$<id>` compiled at
  `function_implementation` into a `function` unit; packed into holders at `app`; as a value a method handle.
- Statics: `static_function{owner, name, type}` (`invokestatic` directly, a method handle constant as a value),
  `static_interface_function{owner, name, type}` (the same for a static method declared on an interface, `java/util/List.of`: its
  `invokestatic` and `REF_invokeStatic` handle hold an `InterfaceMethodref`, JVMS 6.5, which the class file's
  `ACC_INTERFACE` flag demands; the internal `vstatic` carries `is_iface`), `static_field{owner, name, type}` (a place:
  `getstatic`/`putstatic`; an interface's constant needs no flag, a `Fieldref` is a `Fieldref`).
- Host: `host_class{name}` and `host_interface{name}` are JDK types (`members{object, methods, fields}` declares their
  instance methods and instance fields: `o.f` is a `getfield`/`putfield` place; a method on a host interface is
  `invokeinterface`, on a host class `invokevirtual`); `host_new{cls, params}` is a constructor callable (`new; dup;
  loads; invokespecial <init>(params)V`). Declared record/exception/union classes cannot be viewed as host classes
  (their symbols are not exposed).

### Exceptions and control

- `throw(v)`: `v` converted to the function's current exception type (a throwable type), then `goto` the landing
  (the exception on the stack) or `athrow`. `panic(msg)`: `new java/lang/Error(msg); athrow`. No runtime classes.
- `guarded{inner, dest}` emits a `guard` whose catch class is the class of landing `dest`, resolved at the end of the
  function (`resolve_guards`) from the landings the hooks recorded: `cast_exception` records the callee's class,
  `try_catch_finally` the catch slot's type, `exc_cleanup` its parent's (or the function's exception type). Nothing
  else is caught: a JDK `RuntimeException` inside a guarded region propagates as in Java. A `try`'s catch landing
  stores the exception straight into the catch slot. A conversion between distinct exception classes is a compile
  error. Functions declare their exception class in `Exceptions`.

### Dependencies (jars)

In `java_types.atz` (`jar`, `maven_url`, `maven`). A jar on the class path of the application is a value made from the archive's bytes;
nothing is resolved, fetched or scanned by the target itself.

- How the bytes arrive: the compiler's `open` takes a source spec and yields a file handle (`.len`, `.read{offset,
  len}`), never interpreting the content: `open(source.remote.http((url, source.sha256(digest))))` for a jar at a URL
  (fetched once, hash-verified, cached as imports are), `open(java.maven{group, artifact, version, sha256})` for the
  same over the repo1 Maven layout, or `open` of a local spec for a jar in the tree. The handle's bytes
  (`h.read{offset: 0, len: h.len}`) go to `java.jar{bytes}`.
- `java.jar{bytes}` is a host function (it throws `java.jar_error`, zip-read's error, `java.jar_error_text(err)` its
  text) yielding the jar as a constant of its own type (`vt_jar`, an object that is its own type: it answers the
  `field` and `bind` aspects at compile time); called inside a lowered block its result is that constant, one value
  per archive. It reads the central directory only: a class is decoded at its first use and memoized.
- `deps."fixture/Base"` (a string key: the JVM internal name) -> the class view, a constant of its own type with three
  fields. `.type` -> the host type of the class: a `host_class`, or a `host_interface` when the class file is an
  interface, usable wherever a hand-declared one is (`cast`, `is`, exception types, parameters). `.new."(I)V"` -> the
  constructor of that descriptor, a `host_new` (a missing descriptor is a compile error listing the constructors'
  keys). `.static.twice` / `.static."twice(I)I"` / `.static."TOTAL:I"` -> a static method or static field of the class
  (`static_function` / `static_field`; a static method of an interface is a `static_interface_function`, `deps."fixture/Greeter".static.of`,
  its constants `static_field`), by its key. A class the jar has not, a key that is not a string, or a field of the
  view other than `type`/`new`/`static` is a compile error naming what was asked.
- Instance members: public methods and fields only (protected, private, package-private, synthetic and bridge members
  and `<clinit>` are skipped: the target cannot extend a host class, so application code could never legally reach a
  protected member, and the JVM would refuse the call with `IllegalAccessError`; `java_jar_fail_protected.att` asks
  for one by its qualified key and is refused at compile time). Every member is keyed by its qualified key, a method by name and descriptor
  (`b."add(I)I"(3)`, `b."add(II)I"(1, 2)`), a field by `name:desc` (`count:I`), and by its plain name too when it is
  the only member of that name among the type's methods and fields (`b.count`, `b.greet("z")`); statics are keyed the
  same way among themselves. A plain name shared by overloads is a compile error naming the qualified keys to use
  (`java_jar_fail_overload.att`).
- Inheritance: a class's view merges the instance members its superclasses and interfaces within the jar declare
  (`sub.add(4)` where `Sub extends Base`), invoked through the type's own class as Java does; supers and interfaces
  named in a class resolve through the jar when present and feed the application's class hierarchy (frame joins,
  `is`/`cast`). Members inherited from classes outside the jar (the JDK) are not reachable through the jar's type:
  `cast` to a hand-declared host type for those.
- Types in descriptors: primitives map to the target's, `java/lang/String` to `string`, arrays to `array`, classes of
  the jar are decoded recursively, any other class is a member-less host class memoized per jar; generics are erased
  (the `Signature` attribute is not read). A method's `Exceptions` attribute makes it `function_throws` (one exception: that
  class; several: `java/lang/Throwable`).
- Packaging: the jar is one unit, recorded by the uses of its members, constructors, statics, `is` and `cast`; `app`
  ships a jar only when something reached it, as a fat jar: the reached jars' entries are copied into the app jar
  verbatim (deflated stays deflated, with the original CRC and sizes), directories, `META-INF/MANIFEST.MF` and
  signature files (`META-INF/*.SF`, `*.RSA`, `*.DSA`, `*.EC`) left out. No tree-shaking: resources, `ServiceLoader`
  files and reflection keep working. Any other path present in two jars, or a jar entry named like a class of the
  application, is a compile error (`java_jar_fail_duplicate.att`), never first-wins.
- `java.maven_url{group, artifact, version}` -> the string
  `https://repo1.maven.org/maven2/<group with / for .>/<artifact>/<version>/<artifact>-<version>.jar`;
  `java.maven{group, artifact, version, sha256}` -> the `source.remote.http` spec of that URL with the hex digest (64
  digits, either case; another text is a compile error). It is a URL formatter: the transitive closure and the hashes
  come from outside (a lockfile of coordinates), one `maven`/`open`/`jar` per artifact.
- Tests: `tests/jvm/java_jar_test.att` (statics, constructors by descriptor, overloads by key, fields, interface and
  base casts, `is`, inherited members, a declared exception caught, an interface's static method and constant, a
  hand-declared `static_interface_function` over `java/util/List.of`, `maven_url` printed), `java_jar_app_test.att` (the fat jar
  listed: fixture resources present, no directories, one manifest; then run), `java_jar_fail_overload.att`,
  `java_jar_fail_protected.att` and `java_jar_fail_duplicate.att`; the fixture `tests/jvm/jar_fixture.jar` is built from `tests/jvm/jar-fixture/`.

Not done: no Maven resolution (no POM reading, no transitive dependencies, no version ranges: the lockfile is
external); the JDK is not imported from a jar or `jmod` (its classes stay hand-declared with `host_class` and
`members`); generics are erased; signed jars lose their signatures (the signature files are dropped, the fat jar is
unsigned); only public members are imported (protected members return when the target can extend host classes); a
jar's `java/lang/Object` and other foreign names are distinct types from a hand-declared `host_class` of the same name; no `java.maven` for other repositories
or classifiers (`-sources`, `-tests`) and no snapshot versions.

### Module and app

`java.new(())` -> module; `m.run(staged)` compiles `main` (`args` bound) into `Main`; `m.app(())` gathers every unit
reachable (functions, type classes, variant classes, implementations, exceptions), packs functions into holders,
relocates, assembles each class with the hierarchy map, and yields the jar app.

### Limits and what is not done

- Host views: `members` describes instance methods and fields by name; two overloads of one name cannot both be
  declared (the map is keyed by name). Static fields and methods go through `static_field`/`static_function`. Members
  imported from a jar are keyed by their qualified key as well (`add(I)I`), so overloads coexist there.
- Jars (the section above): no dependency resolution, the JDK is not imported, generics erased, signatures dropped,
  only public members imported (protected ones return when the target can extend host classes), members inherited
  from outside the jar not reachable.
- A host class used as an exception type is checked by the JVM verifier, not by the compiler.
- An implementation has no other fields than `inner`; a method cannot be `static`; records cannot implement interfaces.
- Nothing is cached across compiles beyond the compiler's own module cache; every class is re-assembled per `app`.
- Not done: `jsr`/`ret`, class versions below 50, `Module` attributes, a `defineClass` host API for a self-hosted
  dynamic target.

## Status 2026-11-24

All four layers landed on the `java` branches (compiler worktree `.work/compiler-java`, nested ecosystem worktree),
project `jvm`:

| module | what | test |
|---|---|---|
| `jvm_class_file.atz` | the class file model and codecs (pool, members, every attribute body, every instruction) | `tests/jvm/jvm_class_file_test.att`: a javac-built class parsed, each attribute and method body re-encoded, the class written back byte-identical |
| `jvm_jar.atz` | jar writer (write-only inarybay scope) and the executable stub | `jvm_jar_test.att`: a javac class packed, run with `java -jar`, exported as the module's app |
| `jvm_assembler.atz` | the assembler (pool interning, labels and `goto_w`, max stack/locals, frames by worklist fixpoint, class file limits as captured errors) | `jvm_assembler_test.att`: four classes (constructors, a sealed hierarchy, a `supers` join, loops, both switches, nested handlers, a 34 KB jump, longs/doubles, dup forms, arrays, casts, invokedynamic, `invokeExact`), run by the JVM's verifier; `jvm_assembler_fail_*.att` build_fail modules |
| `java.atz` | the target (`java_types.atz` beneath it) | `java_test.att`, and the matrix modules `code/matrix/matrix_java_*.atz`: 108 `matrix-java-*` tests, no exclusions, no gaps |
| `java.atz` jar dependencies | `java_types.atz`: `jar` (the constant's fields `."pkg/Cls".type`/`.new."desc"`/`.static.key`), the fat jar in `app`, `maven_url`/`maven` | `java_jar_test.att`, `java_jar_app_test.att`, `java_jar_fail_overload.att`, `java_jar_fail_protected.att`, `java_jar_fail_duplicate.att` over `tests/jvm/jar_fixture.jar` |

`java_test.att` covers: arithmetic, a recursive function, function values (bound, passed, called through the handle),
`Integer.parseInt` through `function_throws` caught and rethrown, NaN comparisons, `args`, an int array, `char`,
`null_of`/`is`/`cast`, a declared record (`toString` through `Object`, `equals` as `==`/`!=`, a field assigned and
re-read), a declared exception thrown with a payload and caught (its field read), a `java/util/List` host interface
over a `host_new` `ArrayList`, `java/awt/Point`'s instance fields through `members`, a tagged union matched through
its variants, an implementation method over `inner` and a parameter.

Shared with the js target: `code/matrix/matrix.atz` is the matrix program over a per-target spec, imported by
every matrix module together with its target (`matrix_java_*` with `../jvm/java.atz`, `matrix_js_*` with
`../javascript/js_es2020.atz`). `java_types.atz` builds on the lower layers through imports (`jvm_class_file.atz` as
`class_file`, `jvm_assembler.atz` as `assembler`, `jvm_jar.atz` as `jar`, `../compress/zip_reader.atz`).

Compiler change: `eval.bytes_from_list` / `eval.bytes_to_list` (list(byte) <-> array(byte)), SCHEMA_VERSION 126. The
inarybay mirror gained `run_multi` (several schemas over one model). The assembler emits no Code attribute for
abstract methods.

Design decisions taken while building: every value lives in a local (the operand stack is empty between
statements, so landings and handlers are consistent for the verifier); `unit` is an int type for payload-less
variants; units of declared types are gathered through a `type_units` list beside the function-body builder's function units (`funcs`); the
switch `pad` field is read from the stream and written as given (an assembler sets it from the offset); record
fields keep the language's key names (the `k_` form only for keys that are not plain identifiers); the
`ObjectMethods` bootstrap is used on plain final classes (it does not require `Record`).
