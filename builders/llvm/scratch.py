"""Call-local scratch memory for the C calls of an llvm library's function bodies (staged one level below the module),
without raw allocation: a fixed-size out-parameter block is a zeroed stack local (a struct holding an `llvm.array` of
i64, so any slot in it is 8-byte aligned; a struct has a zero, an array alone does not) whose address `llvm.address_of`
gives, gone when the function returns; a NUL-terminated copy of
bytes is an owned byte vec (vec-llvm.atz), freed when its binding drops, whichever way the function leaves; its
storage is read through vec-llvm-sys's `data_key` (the modules built over this prelude are sys layers:
registry.py `SYS_IMPORTERS`).

`prelude(e, out, raw_name, raw_file, sizes)` is the module-level start of a typed layer over a C library's raw
layer (sqlite.atz, socket.atz): the target, libc (`heap`), slice and vec, values.atz, the raw layer as `raw`
(imported under `raw_name`), destructor.atz, the llvm types (`t_*`), the conversions and libc's `strlen`/`memcpy`,
the byte slice (`bytes`, `bytes_of`) and what the scratch bodies use: `scratch_vec` (the byte vec type's record) and
an array type per block size in `sizes` (bytes). It returns the accessor over `llvm`. `owned(e, out, name, under,
destroy)` binds the destructor type `name` (`<name>`, `own_<name>`, `<name>_ref`, `<name>_mut`) over `under` (a type
binding) with the staged statement `destroy()` over `self`.
"""

from ..collections import vec
from ..core import values
from ..eco_mb import entry
from ..memory import destructor
from ..target_mb import TargetLlvm, convert
from .kit import Kit
from .extern import bind_types, llvm_field_accessor

SLOT = 8


def _lowered_use(builder, name):
    return builder.lower(builder.use(name))


def _words(size):
    return (size + SLOT - 1) // SLOT


def prelude(builder, out, raw_name, raw_file, sizes):
    TargetLlvm().imports(builder, out, heap=True, libraries=("slice", "vec"))
    out.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    out.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("raw", builder.import_local(raw_name, raw_file)))
    out.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    llvm = llvm_field_accessor(builder)
    out.append(builder.let("llvm", builder.use("lib")))
    bind_types(builder, out, llvm)
    # TargetLlvm's helpers read these names
    out.append(builder.let("i64", builder.use("type_i64")))
    out.append(builder.let("pointer_void", builder.use("type_pointer_void")))
    for name in ["pointer_cast", "pointer_to_integer", "integer_to_pointer"]:
        out.append(builder.let(name, llvm(name)))
    for name in ["strlen", "memcpy"]:
        out.append(builder.let(name, builder.field(builder.use("heap"), name)))
    out.append(
        builder.let("bytes_slice", builder.call(builder.field(builder.use("slice"), "type"), builder.use("type_u8")))
    )
    out.append(builder.let("bytes", builder.field(builder.use("bytes_slice"), "type")))
    out.append(builder.let("bytes_of", builder.field(builder.use("bytes_slice"), "of")))
    _lets(builder, out, sizes)
    return llvm


def owned(builder, out, name, under, destroy):
    out.append(
        builder.let(
            name + "_r",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use(under)), entry("destroy", builder.stage(builder.sequence(destroy())))
                ),
            ),
        )
    )
    out.append(builder.let(name, builder.field(builder.use(name + "_r"), "type")))
    for part in ["own", "ref", "mut"]:
        out.append(
            builder.let(
                part + "_" + name if part == "own" else name + "_" + part, builder.field(builder.use(name + "_r"), part)
            )
        )


def _lets(builder, out, sizes):
    out.append(
        builder.let("scratch_vec", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_u8")))
    )
    for words in sorted({_words(size) for size in sizes}):
        out.append(
            builder.let(
                f"type_scratch_a{words}",
                builder.call(
                    builder.field(builder.use("llvm"), "array"),
                    builder.record(entry("element", builder.use("type_i64")), entry("count", builder.number(words))),
                ),
            )
        )
        out.append(
            builder.let(
                f"type_scratch_{words}", Kit(builder).struct_type(f"scratch.{words}", [("w", f"type_scratch_a{words}")])
            )
        )


def block(builder, name, size):
    """Statements binding `name` to a zeroed stack block of at least `size` bytes and `<name>_p` to its address
    (`ptr(void)`), valid until the function returns."""
    return [
        builder.let(
            name,
            builder.call(
                builder.lower(builder.field(builder.use("values"), "zero")),
                _lowered_use(builder, f"type_scratch_{_words(size)}"),
            ),
        ),
        builder.let(
            name + "_p",
            builder.call(
                builder.lower(builder.field(builder.use("llvm"), "address_of")),
                builder.record(
                    entry("value", builder.use(name)), entry("to", _lowered_use(builder, "type_pointer_void"))
                ),
            ),
        ),
    ]


def c_string_copy(builder, name, bytes_name):
    """Statements binding `name` to a NUL-terminated copy (a `ptr(u8)` into the owned byte vec `<name>_v`, alive as
    long as that binding) of the bound bytes `bytes_name`, and `<name>_whole` to whether the copy reads as all of them
    (no NUL byte among them)."""
    length = builder.field(builder.use(bytes_name), "len")
    vector_name = name + "_v"
    return [
        builder.let(
            vector_name, builder.call(builder.lower(builder.field(builder.use("scratch_vec"), "new")), builder.tuple())
        ),
        # the bytes and the NUL after them, all zero
        builder.call(
            builder.field(builder.use(vector_name), "zeroed"),
            builder.module_builder.operator_add(length, builder.number(1)),
        ),
        builder.let(
            name,
            convert(
                builder,
                _lowered_use(builder, "pointer_cast"),
                builder.module_builder.field(builder.use(vector_name), _lowered_use(builder, "vec_data_key")),
                _lowered_use(builder, "type_pointer_u8"),
            ),
        ),
        # an empty slice may have no data pointer, which memcpy must not be given
        builder.if_only(
            builder.not_(builder.equal(length, builder.number(0))),
            builder.sequence(
                builder.let(
                    name + "_c",
                    builder.call(
                        _lowered_use(builder, "memcpy"),
                        builder.tuple(
                            convert(
                                builder,
                                _lowered_use(builder, "pointer_cast"),
                                builder.use(name),
                                _lowered_use(builder, "type_pointer_void"),
                            ),
                            convert(
                                builder,
                                _lowered_use(builder, "pointer_cast"),
                                builder.field(builder.use(bytes_name), "data"),
                                _lowered_use(builder, "type_pointer_void"),
                            ),
                            length,
                        ),
                    ),
                )
            ),
        ),
        builder.let(
            name + "_whole",
            builder.equal(builder.call(_lowered_use(builder, "strlen"), builder.use(name)), length),
        ),
    ]
