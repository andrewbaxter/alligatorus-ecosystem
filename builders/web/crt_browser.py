"""crt-browser.atz: the browser's C runtime as sources, the libc-core.atz contract a browser module links (its
allocator, memory and string functions, `strtod` and libm) with no import at all: dlmalloc, its heap grown by
`memory.grow`, and musl's string, `strtod` and math functions, vendored from wasi-libc with their license notices
(crt_browser/NOTICE). platform-browser.atz compiles them in its build step, beside the app's IR. Constants:

- `files`: every file of the runtime by its path (under `crt/`), as its text: the translation units, the headers
  they include and the license notices.
- `sources`: the translation units: every C file but dlmalloc's `malloc.c`, which the allocator's configuration
  (`crt/browser/dlmalloc.c`) includes.
- `cflags`: what the sources are compiled with beyond the target: C99 under musl's feature macros, freestanding
  (no host header but the compiler's own), wasi-libc's bulk-memory threshold, and the include path: the runtime's
  own headers first (they stand in for musl's and wasi-libc's stdio and errno, which are WASI's), then the installed
  headers, dlmalloc, and musl's internal and wasm32 ones."""

import pathlib

from ..eco_mb import p

FILE = "crt-browser.atz"

# The vendored tree (crt_browser/NOTICE), and its root in the build's directory.
ROOT = pathlib.Path(__file__).resolve().parent / "crt_browser"
DIR = "crt"

# The C file the allocator's configuration includes rather than compiling it.
INCLUDED = "dlmalloc/src/malloc.c"

MUSL = DIR + "/libc-top-half/musl"
CFLAGS = [
    "-std=c99",
    "-D_XOPEN_SOURCE=700",
    "-DBULK_MEMORY_THRESHOLD=32",
    "-ffreestanding",
    "-nostdlibinc",
    "-I" + DIR + "/browser",
    "-isystem",
    DIR + "/include",
    "-I" + DIR + "/dlmalloc/src",
    "-I" + MUSL + "/src/include",
    "-I" + MUSL + "/src/internal",
    "-I" + MUSL + "/arch/wasm32",
    "-I" + DIR + "/libc-top-half/headers/private",
    # musl's style, as musl and wasi-libc compile it
    "-Wno-parentheses",
    "-Wno-shift-op-parentheses",
    "-Wno-bitwise-op-parentheses",
    "-Wno-logical-op-parentheses",
    "-Wno-dangling-else",
]


def _files():
    """The vendored files' paths (relative to `ROOT`), sorted."""
    return sorted(f.relative_to(ROOT).as_posix() for f in ROOT.rglob("*") if f.is_file())


def _text(f):
    """The text of the vendored file `f`."""
    return (ROOT / f).read_text(encoding="utf-8")


def module(e):
    files = _files()
    sources = [f for f in files if f.endswith(".c") and f != INCLUDED]
    return [
        e.ret(
            e.rec(
                p(
                    "files",
                    e.map_new(
                        e.mb.types_string(),
                        e.mb.types_string(),
                        *[p(DIR + "/" + f, e.s(_text(f))) for f in files],
                    ),
                ),
                p("sources", e.str_list(*[e.s(DIR + "/" + f) for f in sources])),
                p("cflags", e.str_list(*[e.s(flag) for flag in CFLAGS])),
            )
        )
    ]
