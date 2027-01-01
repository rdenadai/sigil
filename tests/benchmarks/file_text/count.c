/* Optional Linux/glibc probe. Count process allocation calls outside timed runs. */
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);

static atomic_ulong calls;

void *malloc(size_t n) {
    ++calls;
    return __libc_malloc(n);
}

void *calloc(size_t n, size_t size) {
    ++calls;
    return __libc_calloc(n, size);
}

void *realloc(void *ptr, size_t size) {
    ++calls;
    return __libc_realloc(ptr, size);
}

__attribute__((destructor)) static void report(void) {
    fprintf(stderr, "%lu\n", atomic_load(&calls));
}
