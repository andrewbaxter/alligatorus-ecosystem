"""crt_browser.atz: the browser's C runtime, the libc_core.atz contract a browser module links (allocation, memory and
string functions, `strtod`, libm) with no import at all, as the files its objects are built from.
platform_browser.atz builds them beside the app's IR. The module is composed (`Crt`): crt_browser_heap_check.atz
(crt_browser_heap_check.py) is the same runtime with the heap balance check's counting added.

What LLVM lowers to wasm instructions is llvm code (the module `ir`, its own translation unit: libc_core.atz's
externs are declared in the app's): `memcpy`, `memmove` and `memset` (LLVM's memory intrinsics: wasm's bulk
memory), `memcmp` and `strlen` (byte loops), `sqrt`, `floor`, `ceil`, `fabs` (f64 and the f32 ones libc_core
declares), `fmin` and `fmax` (`llvm.minimumnum`/`maximumnum`: the operand that is not a NaN, -0 below +0, as musl's;
`llvm.minnum` would lower to a call of `fmin` itself), `sbrk` (over `memory.grow` in whole 64 KiB pages: the heap is
the memory past its initial size, which `sbrk(0)` yields; it cannot shrink) and musl's `___errno_location`. Every
one has the `no-builtins` attribute, so LLVM does not turn its body into a call of itself.

The rest is upstream C, fetched at pinned versions: Doug Lea's dlmalloc (malloc.c 2.8.6, configured by its macros
for `sbrk` alone: no mmap, no trimming, 64 KiB pages, no stats, no locks, `ABORT` a trap), musl's (v1.2.5) libm
functions LLVM lowers to library calls, its `strtod` and what they use, and compiler-rt's builtins (compiler_rt.py:
LLVM's runtime functions for `i128` and f128 arithmetic, compiled here, under the module's ABI, rather than linked
from the toolchain's archive, which is compiled under the default one). musl has no wasm32 architecture: its
architecture headers are generated here for wasm32's ILP32 (the floating types from the compiler's own predefined
macros), `bits/alltypes.h` by musl's own `tools/mkalltypes.sed` in the build, and the system call headers declare no
call (the browser has none); compiler-rt's sources include musl's freestanding headers.

`files` maps each path under `crt/` to its bytes: the sources and headers, the generated headers and `crt/build.sh`,
which (run as `sh crt/build.sh CC ABI TARGET...` in the build's directory after `ir`, under the triple, is written
to `crt/crt.ll`) leaves every object in `crt/obj/`: crt.ll stripped of its debug info (its line table would name the
app's frame sidecar) through `opt` and `llc`, the C files through `CC`. `ABI` is the wasm ABI the whole module is
compiled under (platform_browser.atz `MULTIVALUE_ABI`, the multivalue one; the app's IR is compiled under it too): `llc`
gets it as `-target-abi`, `CC` as the cc1 option `-target-abi` through `-Xclang`, so the runtime's objects and the
app's are one ABI, and the link takes nothing from outside the build.

The module is wasm32's alone (the browser's), so it hard-codes ILP32 (`BITS`: `long`, `size_t` and pointers 32 bits
wide, `long long` 64) in the generated musl headers and in the llvm code (the memory intrinsics' length type)."""

from .. import target_builder
from ..source_builder import entry
from ..libc import libc_core
from ..llvm.extern import Extern
from ..llvm.kit import Kit
from . import compiler_rt

FILE = "crt_browser.atz"

MUSL_REPO = "https://git.musl-libc.org/git/musl"
# v1.2.5
MUSL_COMMIT = "0784374d561435f7c787a555aeab8ede699ed298"
DLMALLOC_URL = "https://gee.cs.oswego.edu/pub/misc/malloc-2.8.6.c"
DLMALLOC_SHA256 = "103602c3fcbe200d5e257cdd7353d84bcc033d887bea3b245321319bf5401f47"

MATH = (
    "sin cos tan sinf cosf tanf exp exp2 expf exp2f log logf pow powf fmod fmodf atan2 atan hypot __sin __cos __tan"
    " __rem_pio2 __rem_pio2_large __sindf __cosdf __tandf __rem_pio2f exp_data exp2f_data log_data logf_data pow_data"
    " powf_data __math_oflow __math_uflow __math_xflow __math_invalid __math_divzero __math_oflowf __math_uflowf"
    " __math_xflowf __math_invalidf __math_divzerof scalbn scalbnl fmodl copysignl fabsl __fpclassifyl"
).split()
# musl's translation units: the libm functions, strtod and its scanner (over a string as a FILE)
MUSL_SOURCES = [f"src/math/{function_name}.c" for function_name in MATH] + [
    "src/stdlib/strtod.c",
    "src/internal/floatscan.c",
    "src/internal/shgetc.c",
    "src/stdio/__uflow.c",
    "src/stdio/__toread.c",
]
# the headers they and dlmalloc include, and what bits/alltypes.h is made from
MUSL_HEADERS = [
    "arch/generic/bits/errno.h",
    "arch/generic/bits/limits.h",
    "arch/generic/fp_arch.h",
    *[
        f"include/{header}.h"
        for header in "alloca ctype endian errno features float limits math stdint stdio stdlib".split()
    ],
    *[f"include/{header}.h" for header in "stdbool string strings unistd sys/syscall sys/types sys/select".split()],
    *[f"src/include/{header}.h" for header in "errno features stdio stdlib string unistd".split()],
    *[f"src/internal/{header}.h" for header in "floatscan libm shgetc stdio_impl syscall".split()],
    *[f"src/math/{header}.h" for header in "exp2f_data exp_data log_data logf_data pow_data powf_data".split()],
    "tools/mkalltypes.sed",
    "include/alltypes.h.in",
]

GENERATED = "crt/gen"
COMPILER_RT = "crt/compiler-rt"
# musl's installed headers, in musl's include order: the architecture's, the generic ones, the generated and the
# installed (compiler-rt's sources include them too)
INCLUDES = [f"-I{GENERATED}/arch", "-Icrt/musl/arch/generic", f"-I{GENERATED}/obj/include", "-Icrt/musl/include"]
# musl's flags for clang (its configure's), its include order: the installed headers after the internal ones
CFLAGS = [
    "-std=c99",
    "-nostdinc",
    "-ffreestanding",
    "-fno-strict-aliasing",
    "-D_XOPEN_SOURCE=700",
    *INCLUDES[:2],
    "-Icrt/musl/src/include",
    "-Icrt/musl/src/internal",
    *INCLUDES[2:],
    "-w",
    "-Qunused-arguments",
    "-Wno-pointer-to-int-cast",
    *[
        "-Werror=" + warning
        for warning in "implicit-function-declaration implicit-int pointer-sign pointer-arith int-conversion".split()
        + ["incompatible-pointer-types"]
    ],
]
# dlmalloc's configuration (its documented macros; sbrk is a BSD interface in musl's unistd.h)
DLMALLOC_FLAGS = [
    "-D_BSD_SOURCE",
    "-DHAVE_MMAP=0",
    "-DHAVE_MREMAP=0",
    "-DMORECORE_CANNOT_TRIM",
    "-DNO_MALLOC_STATS=1",
    "-DLACKS_TIME_H",
    "-DLACKS_SYS_PARAM_H",
    "-Dmalloc_getpagesize=65536",
    "-DABORT=__builtin_trap()",
]
PAGE = 65536
ENOMEM = 12
# wasm32's address width (the module's doc): `long`, `size_t` and a pointer.
BITS = 32


def _script(dlmalloc_flags):
    """crt/build.sh (the module's doc); `dlmalloc_flags` are the flags dlmalloc is compiled with besides its
    configuration (`DLMALLOC_FLAGS`)."""

    def quote(text):
        return "'" + text + "'"

    lines = [
        "set -eu",
        'cc="$1"',
        'abi="$2"',
        "shift 2",
        f"mkdir -p crt/obj {GENERATED}/obj/include/bits",
        f"sed -f crt/musl/tools/mkalltypes.sed {GENERATED}/arch/bits/alltypes.h.in crt/musl/include/alltypes.h.in"
        f" > {GENERATED}/obj/include/bits/alltypes.h",
        "opt -O2 --strip-debug crt/crt.ll -o crt/obj/crt.bc",
        'llc -O2 -filetype=obj -target-abi="$abi" crt/obj/crt.bc -o crt/obj/crt.o',
    ]
    abi = '-Xclang -target-abi -Xclang "$abi"'
    flags = abi + " " + " ".join(quote(flag) for flag in CFLAGS)
    for source in MUSL_SOURCES:
        object_name = "musl-" + source.removeprefix("src/").replace("/", "-").removesuffix(".c") + ".o"
        lines.append(f'"$cc" "$@" {flags} -c {quote("crt/musl/" + source)} -o {quote("crt/obj/" + object_name)}')
    dlmalloc_all_flags = DLMALLOC_FLAGS + dlmalloc_flags
    lines.append(
        f'"$cc" "$@" {flags} {" ".join(quote(flag) for flag in dlmalloc_all_flags)}'
        " -c crt/dlmalloc/malloc.c -o crt/obj/dlmalloc.o"
    )
    compiler_rt_flags = abi + " " + " ".join(quote(flag) for flag in compiler_rt.CFLAGS + INCLUDES)
    for source in compiler_rt.SOURCES:
        lines.append(
            f'"$cc" "$@" {compiler_rt_flags} -c {quote(COMPILER_RT + "/" + source)}'
            f' -o {quote("crt/obj/rt-" + source.removesuffix(".c") + ".o")}'
        )
    return "\n".join(lines) + "\n"


def _headers():
    """The generated architecture headers, (path under crt/gen, text)."""
    # the address-sized integer is `long`, as clang's size_t
    alltypes = (
        "#define _Addr long\n#define _Int64 long long\n#define _Reg long\n\n#define __BYTE_ORDER 1234\n"
        f"#define __LONG_MAX 0x{2 ** (BITS - 1) - 1:X}L\n\n"
        "#ifndef __cplusplus\nTYPEDEF __WCHAR_TYPE__ wchar_t;\n#endif\n\n"
        "TYPEDEF float float_t;\nTYPEDEF double double_t;\n\n"
        "TYPEDEF struct { long long __ll; long double __ld; } max_align_t;\n"
    )
    float_header = "".join(
        f"#define {macro} __{builtin_macro}__\n"
        for macro, builtin_macro in [
            ("FLT_EVAL_METHOD", "FLT_EVAL_METHOD"),
            ("LDBL_TRUE_MIN", "LDBL_DENORM_MIN"),
            *[
                (f"LDBL_{suffix}", f"LDBL_{suffix}")
                for suffix in "MIN MAX EPSILON MANT_DIG MIN_EXP MAX_EXP DIG MIN_10_EXP".split()
            ],
            ("LDBL_MAX_10_EXP", "LDBL_MAX_10_EXP"),
            ("DECIMAL_DIG", "DECIMAL_DIG"),
        ]
    )
    fast = "".join(
        f"typedef {sign}int32_t {sign}int_fast{number}_t;\n" for sign in ["", "u"] for number in [16, 32]
    ) + "".join(
        f"#define {sign}INT_FAST{number}_{limit} {sign}INT32_{limit}\n"
        for sign, limit in [("", "MIN"), ("", "MAX"), ("U", "MAX")]
        for number in [16, 32]
    )
    limits = [("INTPTR_MIN", "INT", "MIN"), ("INTPTR_MAX", "INT", "MAX"), ("UINTPTR_MAX", "UINT", "MAX")]
    limits += [("PTRDIFF_MIN", "INT", "MIN"), ("PTRDIFF_MAX", "INT", "MAX"), ("SIZE_MAX", "UINT", "MAX")]
    stdint = fast + "".join(f"#define {macro} {type_prefix}{BITS}_{limit}\n" for macro, type_prefix, limit in limits)
    # the programming environment: ILP32
    posix = "#define _POSIX_V6_ILP32_OFFBIG 1\n#define _POSIX_V7_ILP32_OFFBIG 1\n"
    syscalls = "".join(f"long __syscall{number}(long{', long' * number});\n" for number in range(7))
    return [
        ("arch/bits/alltypes.h.in", alltypes),
        ("arch/bits/float.h", float_header),
        ("arch/bits/stdint.h", stdint),
        ("arch/bits/posix.h", posix),
        ("arch/syscall_arch.h", syscalls),
        ("obj/include/bits/syscall.h", ""),
    ]


def _bytes_type(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _read(builder, file):
    """The bytes of the imported file `file` (opened and read in one expression)."""
    return builder.sequence(
        builder.let("file", file),
        builder.return_(
            builder.module_builder.as_(
                builder.call_method(
                    builder.use("file"),
                    "read",
                    builder.record(
                        entry("offset", builder.int_of(0)), entry("len", builder.field(builder.use("file"), "len"))
                    ),
                ),
                _bytes_type(builder),
            )
        ),
    )


class Crt:
    """The runtime's module under composition: the llvm code's externs (`extern`), globals (`global_`) and exported
    functions (`function`, each `no-builtins`), the functions exported to the host (`host_function`) and dlmalloc's
    extra flags (`dlmalloc_flags`), the module's own (the module's doc) added first; `finish` is the module's
    expressions."""

    def __init__(self, builder):
        self.builder = builder
        kit = self.kit = Kit(builder)
        top = self.top = []
        kit.bind(top)
        top.append(builder.let("wasm32", builder.import_local("wasm32", "llvm_wasm32.atz")))
        top.append(builder.let("type_pointer_i32", kit.pointer_type("type_i32")))
        top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
        self.externs = []
        self.globals = []
        self.functions = []
        self.host_functions = []
        self.dlmalloc_flags = []
        self.types = {extern.name: extern for extern in libc_core.EXTERNS}
        self.types["sbrk"] = Extern("sbrk", ["isize"], "pointer_void", False)
        self.types["___errno_location"] = Extern("___errno_location", [], "pointer_i32", False)
        self.extern(
            "intrinsic_memcpy", f"llvm.memcpy.p0.p0.i{BITS}", ["pointer_void", "pointer_void", "usize", "i1"], "void"
        )
        self.extern(
            "intrinsic_memmove", f"llvm.memmove.p0.p0.i{BITS}", ["pointer_void", "pointer_void", "usize", "i1"], "void"
        )
        self.extern("intrinsic_memset", f"llvm.memset.p0.i{BITS}", ["pointer_void", "i8", "usize", "i1"], "void")
        self.extern("intrinsic_fmin", "llvm.minimumnum.f64", ["f64", "f64"], "f64")
        self.extern("intrinsic_fmax", "llvm.maximumnum.f64", ["f64", "f64"], "f64")
        for operation in ["sqrt", "floor", "ceil", "fabs"]:
            for float_type in ["f64", "f32"]:
                self.extern(
                    f"intrinsic_{operation}_{float_type}", f"llvm.{operation}.{float_type}", [float_type], float_type
                )
        self.global_zeroed("errno", "type_i32")
        self._own_functions()

    def extern(self, name, symbol, parameters, return_type):
        """The extern `symbol` (an intrinsic, or a function of the C objects) bound under `name`."""
        self.externs.append((name, symbol, parameters, return_type))

    def global_zeroed(self, name, type_):
        """A zeroed global of the type binding `type_`, bound under `name` (`Kit.global_pointer` its address)."""
        self.globals.append((name, type_))

    def function(self, name, parameters, statements):
        """The exported function `name` of the libc_core.atz contract (`types`), its parameter names and its body's
        statements (`Kit.return_` returns)."""
        self.functions.append((name, parameters, statements))

    def host_function(self, name, type_, statements):
        """The function `name` exported to the host, of the function type `type_`, with the body `statements`."""
        self.host_functions.append((name, type_, statements))

    def _own_functions(self):
        builder = self.builder
        kit = self.kit
        use = builder.use
        not_volatile = kit.boolean(False)
        i, size = use("i"), use("size")

        def byte_loop(label, *body):
            """`i` (usize) from 0 while the loop runs: `body` per byte, then the next."""
            return [
                builder.let("i", kit.number(0, "type_usize")),
                kit.loop(label, *body, kit.set(i, kit.add(i, builder.number(1)))),
            ]

        def minus_one():
            return target_builder.convert(
                builder,
                kit.lower_field("llvm", "integer_to_pointer"),
                kit.number(-1, "type_isize"),
                kit.lower_use("type_pointer_void"),
            )

        self.function(
            "memcpy",
            ["destination", "source", "size"],
            [
                kit.call("intrinsic_memcpy", use("destination"), use("source"), size, not_volatile),
                kit.return_(use("destination")),
            ],
        )
        self.function(
            "memmove",
            ["destination", "source", "size"],
            [
                kit.call("intrinsic_memmove", use("destination"), use("source"), size, not_volatile),
                kit.return_(use("destination")),
            ],
        )
        self.function(
            "memset",
            ["destination", "value", "size"],
            [
                kit.call("intrinsic_memset", use("destination"), kit.wrap(use("value"), "type_i8"), size, not_volatile),
                kit.return_(use("destination")),
            ],
        )
        self.function(
            "memcmp",
            ["left", "right", "size"],
            [
                builder.let("left_bytes", kit.cast(use("left"), "type_pointer_u8")),
                builder.let("right_bytes", kit.cast(use("right"), "type_pointer_u8")),
                *byte_loop(
                    "each_byte",
                    kit.if_(kit.greater_equal(i, size), kit.break_("each_byte")),
                    builder.let("left_byte", kit.numeric_cast(kit.at(use("left_bytes"), i), "type_i32")),
                    builder.let("right_byte", kit.numeric_cast(kit.at(use("right_bytes"), i), "type_i32")),
                    kit.if_(
                        kit.not_equal(use("left_byte"), use("right_byte")),
                        kit.return_(kit.subtract(use("left_byte"), use("right_byte"))),
                    ),
                ),
                kit.return_(kit.i32(0)),
            ],
        )
        self.function(
            "strlen",
            ["string"],
            byte_loop("each_byte", kit.if_(kit.equal(kit.at(use("string"), i), builder.number(0)), kit.return_(i))),
        )
        self.function("fmin", ["left", "right"], [kit.return_(kit.call("intrinsic_fmin", use("left"), use("right")))])
        self.function("fmax", ["left", "right"], [kit.return_(kit.call("intrinsic_fmax", use("left"), use("right")))])
        for operation in ["sqrt", "floor", "ceil", "fabs"]:
            for float_type, suffix in [("f64", ""), ("f32", "f")]:
                if any(extern.name == operation + suffix for extern in libc_core.EXTERNS):
                    self.function(
                        operation + suffix,
                        ["value"],
                        [kit.return_(kit.call(f"intrinsic_{operation}_{float_type}", use("value")))],
                    )
        self.function(
            "sbrk",
            ["size"],
            [
                kit.if_(kit.less(size, builder.number(0)), kit.return_(minus_one())),
                kit.if_(kit.not_equal(kit.remainder(size, builder.number(PAGE)), builder.number(0)), kit.trap()),
                builder.let(
                    "previous_pages",
                    builder.call(
                        kit.lower_field("wasm32", "memory_grow"),
                        builder.tuple(kit.i32(0), kit.divide(size, builder.number(PAGE))),
                    ),
                ),
                kit.if_(
                    kit.equal(use("previous_pages"), kit.number(-1, "type_isize")),
                    kit.set(kit.at(kit.global_pointer("errno")), kit.i32(ENOMEM)),
                    kit.return_(minus_one()),
                ),
                kit.return_(
                    target_builder.convert(
                        builder,
                        kit.lower_field("llvm", "integer_to_pointer"),
                        kit.multiply(use("previous_pages"), builder.number(PAGE)),
                        kit.lower_use("type_pointer_void"),
                    )
                ),
            ],
        )
        self.function("___errno_location", [], [kit.return_(kit.global_pointer("errno"))])

    def finish(self):
        """The module's expressions: the llvm code (`ir`) and the files its objects are built from (`files`)."""
        builder = self.builder
        kit = self.kit
        top = self.top
        use = builder.use
        for name, symbol, parameters, return_type in self.externs:
            top.append(
                builder.let(
                    name,
                    builder.call(
                        kit.llvm("extern_function"),
                        builder.record(
                            entry("name", builder.string(symbol)),
                            entry(
                                "type",
                                kit.function_type(
                                    ["type_" + type_name for type_name in parameters], "type_" + return_type
                                ),
                            ),
                            entry("libraries", builder.tuple()),
                        ),
                    ),
                )
            )
        for name, type_ in self.globals:
            kit.global_zeroed(top, name, type_)
        for name, parameters, body in self.functions:
            extern = self.types[name]
            top.append(
                builder.let(
                    "definition_" + name,
                    builder.call(
                        kit.llvm("export_attributes_function"),
                        builder.record(
                            entry("module", use("llvm_module")),
                            entry("name", builder.string(name)),
                            entry(
                                "parameters",
                                builder.list_new(
                                    builder.module_builder.types_string(),
                                    *[builder.string(parameter_name) for parameter_name in parameters],
                                ),
                            ),
                            entry(
                                "type",
                                kit.function_type(
                                    ["type_" + type_name for type_name in extern.parameters], "type_" + extern.result
                                ),
                            ),
                            entry("body", builder.stage(kit.function_body(body))),
                            entry("attributes", builder.string('"no-builtins"')),
                        ),
                    ),
                )
            )
        for name, type_, body in self.host_functions:
            top.append(
                builder.let(
                    "definition_" + name,
                    builder.call(
                        builder.field(use("wasm32"), "export_host_function"),
                        builder.record(
                            entry("module", use("llvm_module")),
                            entry("name", builder.string(name)),
                            entry("parameters", builder.list_new(builder.module_builder.types_string())),
                            entry("type", type_),
                            entry("body", builder.stage(kit.function_body(body))),
                        ),
                    ),
                )
            )
        top.append(
            builder.let(
                "render",
                target_builder.module_must(builder, builder.call_method_no_argument(use("llvm_module"), "render")),
            )
        )
        utf8 = builder.module_builder.eval_str_utf8()
        entries = [entry("crt/build.sh", builder.call(utf8, builder.string(_script(self.dlmalloc_flags))))]
        entries += [entry(f"{GENERATED}/{path}", builder.call(utf8, builder.string(text))) for path, text in _headers()]
        musl = builder.import_git("musl", MUSL_REPO, MUSL_COMMIT)
        for path in MUSL_SOURCES + MUSL_HEADERS:
            entries.append(entry("crt/musl/" + path, _read(builder, builder.field(musl, *path.split("/")))))
        entries.append(
            entry(
                "crt/dlmalloc/malloc.c", _read(builder, builder.import_http("dlmalloc", DLMALLOC_URL, DLMALLOC_SHA256))
            )
        )
        for name, sha256 in {**compiler_rt.HEADERS, **compiler_rt.SOURCES}.items():
            entries.append(
                entry(
                    f"{COMPILER_RT}/{name}", _read(builder, builder.import_http(name, compiler_rt.URL + name, sha256))
                )
            )
        top.append(
            builder.return_(
                builder.record(
                    entry("ir", builder.field(use("render"), "ir")),
                    entry(
                        "files", builder.map_new(builder.module_builder.types_string(), _bytes_type(builder), *entries)
                    ),
                )
            )
        )
        return top


def module(builder):
    return Crt(builder).finish()
