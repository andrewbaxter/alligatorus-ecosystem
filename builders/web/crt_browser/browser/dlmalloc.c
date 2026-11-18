/* The browser C runtime's allocator: dlmalloc (dlmalloc/malloc.c, wasi-libc's copy), configured as wasi-libc
 * configures it (wasi-libc's dlmalloc/src/dlmalloc.c) for a module with no imports: no mmap, the heap grown by
 * sbrk (sbrk.c: memory.grow) in whole wasm pages (dlmalloc's page size the wasm page, as wasi-libc's unistd.h
 * stub makes it) and never trimmed, the initial heap the space wasm-ld leaves between __heap_base and
 * __heap_end, no stdio, time or locks, and a failed check traps. */

#include <stddef.h>
#include <errno.h>

#define HAVE_MMAP 0
#define MORECORE_CANNOT_TRIM 1
#define malloc_getpagesize ((size_t)65536U)
#define ABORT __builtin_trap()
#define LACKS_TIME_H 1
#define LACKS_STDLIB_H 1
#define LACKS_UNISTD_H 1
#define LACKS_SYS_PARAM_H 1
#define LACKS_SYS_TYPES_H 1
#define LACKS_SCHED_H 1
#define NO_MALLINFO 1
#define NO_MALLOC_STATS 1
#define MALLOC_ALIGNMENT 16
#define USE_DL_PREFIX 1
#define DLMALLOC_EXPORT static inline

static size_t dlmalloc_usable_size(void *);

#include "malloc.c"

void *malloc(size_t size)
{
	return dlmalloc(size);
}

void free(void *ptr)
{
	dlfree(ptr);
}

void *calloc(size_t nmemb, size_t size)
{
	return dlcalloc(nmemb, size);
}

void *realloc(void *ptr, size_t size)
{
	return dlrealloc(ptr, size);
}
