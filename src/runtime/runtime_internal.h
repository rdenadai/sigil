#ifndef SIGIL_RUNTIME_INTERNAL_H
#define SIGIL_RUNTIME_INTERNAL_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static inline int sigil_allocation_fits(uint64_t count, size_t element_size) {
    return count <= SIZE_MAX / element_size;
}

static inline int sigil_next_capacity(uint64_t capacity, uint64_t *next) {
    if (capacity > SIZE_MAX / 2) {
        return 0;
    }
    *next = capacity == 0 ? 4 : capacity * 2;
    return 1;
}

static inline void sigil_abort_oom(void) {
    abort();
}

char *sigil_string_alloc(size_t size);
char *sigil_string_realloc(char *value, size_t size);

#endif
