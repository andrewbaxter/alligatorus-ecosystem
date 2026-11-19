/* The browser C runtime's stdio.h: the runtime has no streams (a browser module has no files), so FILE is only the
 * string pseudo-FILE musl's scan helpers read (stdio_impl.h), and EOF the end of one. It stands in for musl's
 * stdio.h, whose stream API is WASI's in wasi-libc's copy. */

#ifndef _STDIO_H
#define _STDIO_H

typedef struct _IO_FILE FILE;

#define EOF (-1)

#endif
