"""Call-local scratch memory for the C calls of an llvm library's function bodies (staged one level below the module),
without raw allocation: a fixed-size out-parameter block is a zeroed stack local (a struct holding an `llvm.array` of
i64, so any slot in it is 8-byte aligned; a struct has a zero, an array alone does not) whose address `llvm.addr_of`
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
from ..eco_mb import p
from ..memory import destructor
from ..target_mb import TargetLlvm, conv
from .kit import Kit
from .extern import bind_types, llvm_top

SLOT = 8


def _lo(e, name):
    return e.lower(e.v(name))


def _words(size):
    return (size + SLOT - 1) // SLOT


def prelude(e, out, raw_name, raw_file, sizes):
    TargetLlvm().imports(e, out, heap=True, libs=("slice", "vec"))
    out.append(e.let("vec_sys", e.import_local("vec_sys", vec.FILE_SYS)))
    out.append(e.let("vec_data_key", e.fld(e.v("vec_sys"), "data_key")))
    out.append(e.let("values", e.import_local("values", values.FILE)))
    out.append(e.let("raw", e.import_local(raw_name, raw_file)))
    out.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    llvm = llvm_top(e)
    out.append(e.let("llvm", e.v("lib")))
    bind_types(e, out, llvm)
    # TargetLlvm's helpers read these names
    out.append(e.let("i64", e.v("t_i64")))
    out.append(e.let("pv", e.v("t_pv")))
    for name in ["ptr_cast", "ptr_to_int", "int_to_ptr"]:
        out.append(e.let(name, llvm(name)))
    for name in ["strlen", "memcpy"]:
        out.append(e.let(name, e.fld(e.v("heap"), name)))
    out.append(e.let("bytes_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
    out.append(e.let("bytes", e.fld(e.v("bytes_r"), "type")))
    out.append(e.let("bytes_of", e.fld(e.v("bytes_r"), "of")))
    _lets(e, out, sizes)
    return llvm


def owned(e, out, name, under, destroy):
    out.append(
        e.let(
            name + "_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(p("under", e.v(under)), p("destroy", e.stage(e.seq(destroy())))),
            ),
        )
    )
    out.append(e.let(name, e.fld(e.v(name + "_r"), "type")))
    for part in ["own", "ref", "mut"]:
        out.append(e.let(part + "_" + name if part == "own" else name + "_" + part, e.fld(e.v(name + "_r"), part)))


def _lets(e, out, sizes):
    out.append(e.let("scratch_vec", e.call(e.fld(e.v("vec"), "type"), e.v("t_u8"))))
    for words in sorted({_words(size) for size in sizes}):
        out.append(
            e.let(
                f"t_scratch_a{words}",
                e.call(e.fld(e.v("llvm"), "array"), e.rec(p("elem", e.v("t_i64")), p("count", e.n(words)))),
            )
        )
        out.append(e.let(f"t_scratch_{words}", Kit(e).struct_t(f"scratch.{words}", [("w", f"t_scratch_a{words}")])))


def block(e, name, size):
    """Statements binding `name` to a zeroed stack block of at least `size` bytes and `<name>_p` to its address
    (`ptr(void)`), valid until the function returns."""
    return [
        e.let(name, e.call(e.lower(e.fld(e.v("values"), "zero")), _lo(e, f"t_scratch_{_words(size)}"))),
        e.let(
            name + "_p",
            e.call(e.lower(e.fld(e.v("llvm"), "addr_of")), e.rec(p("value", e.v(name)), p("to", _lo(e, "t_pv")))),
        ),
    ]


def cstr_copy(e, name, b):
    """Statements binding `name` to a NUL-terminated copy (a `ptr(u8)` into the owned byte vec `<name>_v`, alive as
    long as that binding) of the bound bytes `b`, and `<name>_whole` to whether the copy reads as all of them (no NUL
    byte among them)."""
    n = e.fld(e.v(b), "len")
    vec = name + "_v"
    return [
        e.let(vec, e.call(e.lower(e.fld(e.v("scratch_vec"), "new")), e.tup())),
        # the bytes and the NUL after them, all zero
        e.call(e.fld(e.v(vec), "zeroed"), e.mb.operator_add(n, e.n(1))),
        e.let(name, conv(e, _lo(e, "ptr_cast"), e.mb.field(e.v(vec), _lo(e, "vec_data_key")), _lo(e, "t_pu8"))),
        # an empty slice may have no data pointer, which memcpy must not be given
        e.if_only(
            e.not_(e.eq(n, e.n(0))),
            e.seq(
                e.let(
                    name + "_c",
                    e.call(
                        _lo(e, "memcpy"),
                        e.tup(
                            conv(e, _lo(e, "ptr_cast"), e.v(name), _lo(e, "t_pv")),
                            conv(e, _lo(e, "ptr_cast"), e.fld(e.v(b), "data"), _lo(e, "t_pv")),
                            n,
                        ),
                    ),
                )
            ),
        ),
        e.let(
            name + "_whole",
            e.eq(e.call(_lo(e, "strlen"), e.v(name)), n),
        ),
    ]
