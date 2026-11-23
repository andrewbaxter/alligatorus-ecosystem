"""crt-browser.atz: the browser's C runtime, the libc-core.atz contract a browser module links (allocation, memory and
string functions, `strtod`, libm) with no import at all, as the files its objects are built from.
platform-browser.atz builds them beside the app's IR. The module is composed (`Crt`): crt-browser-heapcheck.atz
(crt_browser_heapcheck.py) is the same runtime with the heap balance check's counting added.

What LLVM lowers to wasm instructions is llvm code (the module `ir`, its own translation unit: libc-core.atz's
externs are declared in the app's): `memcpy`, `memmove` and `memset` (LLVM's memory intrinsics: wasm's bulk
memory), `memcmp` and `strlen` (byte loops), `sqrt`, `floor`, `ceil`, `fabs` (f64 and the f32 ones libc-core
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
compiled under (platform-browser.atz `MV_ABI`, the multivalue one; the app's IR is compiled under it too): `llc`
gets it as `-target-abi`, `CC` as the cc1 option `-target-abi` through `-Xclang`, so the runtime's objects and the
app's are one ABI, and the link takes nothing from outside the build.

The module is wasm32's alone (the browser's), so it hard-codes ILP32 (`BITS`: `long`, `size_t` and pointers 32 bits
wide, `long long` 64) in the generated musl headers and in the llvm code (the memory intrinsics' length type)."""

from .. import target_mb as tm
from ..eco_mb import entry
from ..libc import libc_core
from ..llvm.extern import Extern
from ..llvm.kit import Kit
from . import compiler_rt

FILE = "crt-browser.atz"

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
MUSL_SOURCES = [f"src/math/{f}.c" for f in MATH] + [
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
    *[f"include/{h}.h" for h in "alloca ctype endian errno features float limits math stdint stdio stdlib".split()],
    *[f"include/{h}.h" for h in "stdbool string strings unistd sys/syscall sys/types sys/select".split()],
    *[f"src/include/{h}.h" for h in "errno features stdio stdlib string unistd".split()],
    *[f"src/internal/{h}.h" for h in "floatscan libm shgetc stdio_impl syscall".split()],
    *[f"src/math/{h}.h" for h in "exp2f_data exp_data log_data logf_data pow_data powf_data".split()],
    "tools/mkalltypes.sed",
    "include/alltypes.h.in",
]

GEN = "crt/gen"
RT = "crt/compiler-rt"
# musl's installed headers, in musl's include order: the architecture's, the generic ones, the generated and the
# installed (compiler-rt's sources include them too)
INCLUDES = [f"-I{GEN}/arch", "-Icrt/musl/arch/generic", f"-I{GEN}/obj/include", "-Icrt/musl/include"]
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
        "-Werror=" + w
        for w in "implicit-function-declaration implicit-int pointer-sign pointer-arith int-conversion".split()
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

    def q(arg):
        return "'" + arg + "'"

    lines = [
        "set -eu",
        'cc="$1"',
        'abi="$2"',
        "shift 2",
        f"mkdir -p crt/obj {GEN}/obj/include/bits",
        f"sed -f crt/musl/tools/mkalltypes.sed {GEN}/arch/bits/alltypes.h.in crt/musl/include/alltypes.h.in"
        f" > {GEN}/obj/include/bits/alltypes.h",
        "opt -O2 --strip-debug crt/crt.ll -o crt/obj/crt.bc",
        'llc -O2 -filetype=obj -target-abi="$abi" crt/obj/crt.bc -o crt/obj/crt.o',
    ]
    abi = '-Xclang -target-abi -Xclang "$abi"'
    flags = abi + " " + " ".join(q(f) for f in CFLAGS)
    for src in MUSL_SOURCES:
        obj = "musl-" + src.removeprefix("src/").replace("/", "-").removesuffix(".c") + ".o"
        lines.append(f'"$cc" "$@" {flags} -c {q("crt/musl/" + src)} -o {q("crt/obj/" + obj)}')
    dl = DLMALLOC_FLAGS + dlmalloc_flags
    lines.append(f'"$cc" "$@" {flags} {" ".join(q(f) for f in dl)} -c crt/dlmalloc/malloc.c -o crt/obj/dlmalloc.o')
    rt_flags = abi + " " + " ".join(q(f) for f in compiler_rt.CFLAGS + INCLUDES)
    for src in compiler_rt.SOURCES:
        lines.append(
            f'"$cc" "$@" {rt_flags} -c {q(RT + "/" + src)} -o {q("crt/obj/rt-" + src.removesuffix(".c") + ".o")}'
        )
    return "\n".join(lines) + "\n"


def _headers():
    """The generated architecture headers, (path under crt/gen, text)."""
    # the address-sized integer is `long`, as clang's size_t
    alltypes = (
        "#define _Addr long\n#define _Int64 long long\n#define _Reg long\n\n#define __BYTE_ORDER 1234\n"
        f"#define __LONG_MAX 0x{2 ** (BITS - 1) - 1:X}L\n\n#ifndef __cplusplus\nTYPEDEF __WCHAR_TYPE__ wchar_t;\n#endif\n\n"
        "TYPEDEF float float_t;\nTYPEDEF double double_t;\n\n"
        "TYPEDEF struct { long long __ll; long double __ld; } max_align_t;\n"
    )
    float_h = "".join(
        f"#define {m} __{c}__\n"
        for m, c in [
            ("FLT_EVAL_METHOD", "FLT_EVAL_METHOD"),
            ("LDBL_TRUE_MIN", "LDBL_DENORM_MIN"),
            *[(f"LDBL_{x}", f"LDBL_{x}") for x in "MIN MAX EPSILON MANT_DIG MIN_EXP MAX_EXP DIG MIN_10_EXP".split()],
            ("LDBL_MAX_10_EXP", "LDBL_MAX_10_EXP"),
            ("DECIMAL_DIG", "DECIMAL_DIG"),
        ]
    )
    fast = "".join(f"typedef {s}int32_t {s}int_fast{n}_t;\n" for s in ["", "u"] for n in [16, 32]) + "".join(
        f"#define {s}INT_FAST{n}_{lim} {s}INT32_{lim}\n"
        for s, lim in [("", "MIN"), ("", "MAX"), ("U", "MAX")]
        for n in [16, 32]
    )
    limits = [("INTPTR_MIN", "INT", "MIN"), ("INTPTR_MAX", "INT", "MAX"), ("UINTPTR_MAX", "UINT", "MAX")]
    limits += [("PTRDIFF_MIN", "INT", "MIN"), ("PTRDIFF_MAX", "INT", "MAX"), ("SIZE_MAX", "UINT", "MAX")]
    stdint = fast + "".join(f"#define {m} {t}{BITS}_{lim}\n" for m, t, lim in limits)
    # the programming environment: ILP32
    posix = "#define _POSIX_V6_ILP32_OFFBIG 1\n#define _POSIX_V7_ILP32_OFFBIG 1\n"
    syscalls = "".join(f"long __syscall{n}(long{', long' * n});\n" for n in range(7))
    return [
        ("arch/bits/alltypes.h.in", alltypes),
        ("arch/bits/float.h", float_h),
        ("arch/bits/stdint.h", stdint),
        ("arch/bits/posix.h", posix),
        ("arch/syscall_arch.h", syscalls),
        ("obj/include/bits/syscall.h", ""),
    ]


def _bytes_t(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _read(builder, file):
    """The bytes of the imported file `file` (opened and read in one expression)."""
    return builder.sequence(
        builder.let("f", file),
        builder.return_(
            builder.module_builder.as_(
                builder.call_method(
                    builder.use("f"),
                    "read",
                    builder.record(
                        entry("offset", builder.int_of(0)), entry("len", builder.field(builder.use("f"), "len"))
                    ),
                ),
                _bytes_t(builder),
            )
        ),
    )


class Crt:
    """The runtime's module under composition: the llvm code's externs (`extern`), globals (`global_`) and exported
    functions (`fn`, each `no-builtins`), the functions exported to the host (`host_fn`) and dlmalloc's extra flags
    (`dlmalloc_flags`), the module's own (the module's doc) added first; `finish` is the module's expressions."""

    def __init__(self, builder):
        self.builder = builder
        k = self.k = Kit(builder)
        top = self.top = []
        k.bind(top)
        top.append(builder.let("wasm32", builder.import_local("wasm32", "llvm-wasm32.atz")))
        top.append(builder.let("t_pi32", k.ptr_t("t_i32")))
        top.append(builder.let("m", builder.call(k.llvm("new"), builder.tuple())))
        self.externs = []
        self.globals = []
        self.fns = []
        self.host_fns = []
        self.dlmalloc_flags = []
        self.types = {x.name: x for x in libc_core.EXTERNS}
        self.types["sbrk"] = Extern("sbrk", ["isize"], "pv", False)
        self.types["___errno_location"] = Extern("___errno_location", [], "pi32", False)
        self.extern("i_memcpy", f"llvm.memcpy.p0.p0.i{BITS}", ["pv", "pv", "usize", "i1"], "void")
        self.extern("i_memmove", f"llvm.memmove.p0.p0.i{BITS}", ["pv", "pv", "usize", "i1"], "void")
        self.extern("i_memset", f"llvm.memset.p0.i{BITS}", ["pv", "i8", "usize", "i1"], "void")
        self.extern("i_fmin", "llvm.minimumnum.f64", ["f64", "f64"], "f64")
        self.extern("i_fmax", "llvm.maximumnum.f64", ["f64", "f64"], "f64")
        for op in ["sqrt", "floor", "ceil", "fabs"]:
            for t in ["f64", "f32"]:
                self.extern(f"i_{op}_{t}", f"llvm.{op}.{t}", [t], t)
        self.global_("errno", "t_i32")
        self._own_fns()

    def extern(self, name, sym, params, ret):
        """The extern `sym` (an intrinsic, or a function of the C objects) bound under `name`."""
        self.externs.append((name, sym, params, ret))

    def global_(self, name, ty):
        """A zeroed global of the type binding `ty`, bound under `name` (`Kit.gptr` its address)."""
        self.globals.append((name, ty))

    def fn(self, name, params, stmts):
        """The exported function `name` of the libc-core.atz contract (`types`), its parameter names and its body's
        statements (`Kit.ret` returns)."""
        self.fns.append((name, params, stmts))

    def host_fn(self, name, ty, stmts):
        """The function `name` exported to the host, of the function type `ty`, with the body `stmts`."""
        self.host_fns.append((name, ty, stmts))

    def _own_fns(self):
        builder = self.builder
        k = self.k
        v = builder.use
        no = k.b(False)
        i, n = v("i"), v("n")

        def byte_loop(label, *body):
            """`i` (usize) from 0 while the loop runs: `body` per byte, then the next."""
            return [
                builder.let("i", k.num(0, "t_usize")),
                k.loop(label, *body, k.set(i, k.add(i, builder.number(1)))),
            ]

        def minus_one():
            return tm.convert(builder, k.lof("llvm", "int_to_ptr"), k.num(-1, "t_isize"), k.lo("t_pv"))

        self.fn("memcpy", ["d", "s", "n"], [k.call("i_memcpy", v("d"), v("s"), n, no), k.ret(v("d"))])
        self.fn("memmove", ["d", "s", "n"], [k.call("i_memmove", v("d"), v("s"), n, no), k.ret(v("d"))])
        self.fn("memset", ["d", "c", "n"], [k.call("i_memset", v("d"), k.wrap(v("c"), "t_i8"), n, no), k.ret(v("d"))])
        self.fn(
            "memcmp",
            ["a", "b", "n"],
            [
                builder.let("pa", k.cast(v("a"), "t_pu8")),
                builder.let("pb", k.cast(v("b"), "t_pu8")),
                *byte_loop(
                    "l",
                    k.if_(k.ge(i, n), k.brk("l")),
                    builder.let("x", k.numc(k.at(v("pa"), i), "t_i32")),
                    builder.let("y", k.numc(k.at(v("pb"), i), "t_i32")),
                    k.if_(k.ne(v("x"), v("y")), k.ret(k.sub(v("x"), v("y")))),
                ),
                k.ret(k.i32(0)),
            ],
        )
        self.fn("strlen", ["s"], byte_loop("l", k.if_(k.eq(k.at(v("s"), i), builder.number(0)), k.ret(i))))
        self.fn("fmin", ["x", "y"], [k.ret(k.call("i_fmin", v("x"), v("y")))])
        self.fn("fmax", ["x", "y"], [k.ret(k.call("i_fmax", v("x"), v("y")))])
        for op in ["sqrt", "floor", "ceil", "fabs"]:
            for t, suffix in [("f64", ""), ("f32", "f")]:
                if any(x.name == op + suffix for x in libc_core.EXTERNS):
                    self.fn(op + suffix, ["x"], [k.ret(k.call(f"i_{op}_{t}", v("x")))])
        self.fn(
            "sbrk",
            ["n"],
            [
                k.if_(k.lt(n, builder.number(0)), k.ret(minus_one())),
                k.if_(k.ne(k.rem(n, builder.number(PAGE)), builder.number(0)), k.trap()),
                builder.let(
                    "old",
                    builder.call(
                        k.lof("wasm32", "memory_grow"), builder.tuple(k.i32(0), k.div(n, builder.number(PAGE)))
                    ),
                ),
                k.if_(
                    k.eq(v("old"), k.num(-1, "t_isize")),
                    k.set(k.at(k.gptr("errno")), k.i32(ENOMEM)),
                    k.ret(minus_one()),
                ),
                k.ret(
                    tm.convert(
                        builder, k.lof("llvm", "int_to_ptr"), k.mul(v("old"), builder.number(PAGE)), k.lo("t_pv")
                    )
                ),
            ],
        )
        self.fn("___errno_location", [], [k.ret(k.gptr("errno"))])

    def finish(self):
        """The module's expressions: the llvm code (`ir`) and the files its objects are built from (`files`)."""
        builder = self.builder
        k = self.k
        top = self.top
        v = builder.use
        for name, sym, params, ret in self.externs:
            top.append(
                builder.let(
                    name,
                    builder.call(
                        k.llvm("extern_fn"),
                        builder.record(
                            entry("name", builder.string(sym)),
                            entry("ty", k.fn_t(["t_" + t for t in params], "t_" + ret)),
                            entry("libs", builder.tuple()),
                        ),
                    ),
                )
            )
        for name, ty in self.globals:
            k.global_(top, name, ty)
        for name, params, body in self.fns:
            ex = self.types[name]
            top.append(
                builder.let(
                    "d_" + name,
                    builder.call(
                        k.llvm("export_attrs_fn"),
                        builder.record(
                            entry("mod", v("m")),
                            entry("name", builder.string(name)),
                            entry(
                                "params",
                                builder.list_new(
                                    builder.module_builder.types_string(), *[builder.string(pn) for pn in params]
                                ),
                            ),
                            entry("ty", k.fn_t(["t_" + t for t in ex.params], "t_" + ex.ret)),
                            entry("body", builder.stage(k.fn_body(body))),
                            entry("attrs", builder.string('"no-builtins"')),
                        ),
                    ),
                )
            )
        for name, ty, body in self.host_fns:
            top.append(
                builder.let(
                    "d_" + name,
                    builder.call(
                        builder.field(v("wasm32"), "export_host_fn"),
                        builder.record(
                            entry("mod", v("m")),
                            entry("name", builder.string(name)),
                            entry("params", builder.list_new(builder.module_builder.types_string())),
                            entry("ty", ty),
                            entry("body", builder.stage(k.fn_body(body))),
                        ),
                    ),
                )
            )
        top.append(builder.let("render", tm.module_must(builder, builder.call_method_no_argument(v("m"), "render"))))
        utf8 = builder.module_builder.eval_str_utf8()
        entries = [entry("crt/build.sh", builder.call(utf8, builder.string(_script(self.dlmalloc_flags))))]
        entries += [entry(f"{GEN}/{path}", builder.call(utf8, builder.string(text))) for path, text in _headers()]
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
                entry(f"{RT}/{name}", _read(builder, builder.import_http(name, compiler_rt.URL + name, sha256)))
            )
        top.append(
            builder.return_(
                builder.record(
                    entry("ir", builder.field(v("render"), "ir")),
                    entry("files", builder.map_new(builder.module_builder.types_string(), _bytes_t(builder), *entries)),
                )
            )
        )
        return top


def module(builder):
    return Crt(builder).finish()
