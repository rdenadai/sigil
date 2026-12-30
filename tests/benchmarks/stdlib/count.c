/* Count what a program allocates, with `LD_PRELOAD` and glibc: the calls, and the bytes that they ask for. */
#include <errno.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void *__libc_memalign(size_t, size_t);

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

/* The runtime allocates an aligned payload with aligned_alloc when its alignment is over max_align_t, and
 * posix_memalign and memalign are the other doors to the same memory. A count that misses them undercounts. */
void *memalign(size_t alignment, size_t size) {
    counted(size);
    return __libc_memalign(alignment, size);
}

void *aligned_alloc(size_t alignment, size_t size) {
    counted(size);
    return __libc_memalign(alignment, size);
}

int posix_memalign(void **block, size_t alignment, size_t size) {
    void *memory = __libc_memalign(alignment, size);
    if (memory == NULL) return ENOMEM;
    *block = memory;
    counted(size);
    return 0;
}

__attribute__((destructor)) static void report(void) {
    fprintf(stderr, "sigil allocations %llu %llu\n", atomic_load(&calls), atomic_load(&bytes));
}
