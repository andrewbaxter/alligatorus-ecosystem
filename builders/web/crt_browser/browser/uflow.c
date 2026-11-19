/* __uflow of a string pseudo-FILE (stdio_impl.h): its bytes are all in its buffer, so past them is the end. */

#include "stdio_impl.h"

int __uflow(FILE *f)
{
	return EOF;
}
