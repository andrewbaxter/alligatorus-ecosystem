/* The browser C runtime's stdio_impl.h, in place of musl's src/internal/stdio_impl.h: a FILE is the string
 * pseudo-FILE of musl's scan helpers (shgetc.h, used by strtod through floatscan.c), whose fields are the ones those
 * helpers read; nothing else in the runtime takes a FILE. */

#ifndef _STDIO_IMPL_H
#define _STDIO_IMPL_H

#include <stdio.h>
#include <sys/types.h>
#include <features.h>

struct _IO_FILE {
	unsigned char *rpos, *rend, *buf, *shend;
	off_t shcnt, shlim;
};

hidden int __uflow(FILE *);

#endif
