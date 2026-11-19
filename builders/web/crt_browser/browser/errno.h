/* The browser C runtime's errno.h, in place of musl's (whose values are WASI's in wasi-libc's copy): the codes the
 * runtime sets (the allocator's ENOMEM and EINVAL, strtod's ERANGE, as Linux numbers them) and errno, a plain
 * global (errno.c: the module has one thread). */

#ifndef _ERRNO_H
#define _ERRNO_H

#define ENOMEM 12
#define EINVAL 22
#define ERANGE 34

extern int errno;

#endif
