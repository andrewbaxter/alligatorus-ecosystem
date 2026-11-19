/* sbrk over the module's one memory (wasi-libc's libc-bottom-half/sources/sbrk.c without WASI): sbrk(0) is the end
 * of memory; a positive whole number of pages grows it (memory.grow), returning the old end; any other increment
 * traps (wasm memory never shrinks). */

#include <stddef.h>
#include <stdint.h>
#include <errno.h>

#define PAGESIZE 65536

void *sbrk(ptrdiff_t increment)
{
	if (increment == 0)
		return (void *)(__builtin_wasm_memory_size(0) * PAGESIZE);
	if (increment < 0 || increment % PAGESIZE != 0)
		__builtin_trap();
	size_t old = __builtin_wasm_memory_grow(0, (size_t)increment / PAGESIZE);
	if (old == SIZE_MAX) {
		errno = ENOMEM;
		return (void *)-1;
	}
	return (void *)(old * PAGESIZE);
}
