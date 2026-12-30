/* Count what a program allocates, with `LD_PRELOAD` and glibc: the calls, and the bytes that they ask for. */
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);

static atomic_ullong calls, bytes;

static void counted(size_t size) {
    ++calls;
    bytes += size;
}

void *malloc(size_t size) {
    counted(size);
    return __libc_malloc(size);
}

void *calloc(size_t count, size_t size) {
    counted(count * size);
    return __libc_calloc(count, size);
}

void *realloc(void *block, size_t size) {
    counted(size);
    return __libc_realloc(block, size);
}

__attribute__((destructor)) static void report(void) {
    fprintf(stderr, "%llu %llu\n", atomic_load(&calls), atomic_load(&bytes));
}
