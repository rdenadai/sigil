#include "runtime_internal.h"

typedef struct SigilStringAllocation {
    char *value;
    struct SigilStringAllocation *next;
} SigilStringAllocation;

static SigilStringAllocation *allocations;
static int cleanup_registered;

static void cleanup_strings(void) {
    while (allocations != NULL) {
        SigilStringAllocation *allocation = allocations;
        allocations = allocation->next;
        free(allocation->value);
        free(allocation);
    }
}

char *sigil_string_alloc(size_t size) {
    char *value = malloc(size);
    SigilStringAllocation *allocation;
    if (value == NULL) {
        sigil_abort_oom();
    }
    allocation = malloc(sizeof(*allocation));
    if (allocation == NULL) {
        free(value);
        sigil_abort_oom();
    }
    allocation->value = value;
    allocation->next = allocations;
    allocations = allocation;
    if (!cleanup_registered) {
        atexit(cleanup_strings);
        cleanup_registered = 1;
    }
    return value;
}

char *sigil_string_realloc(char *value, size_t size) {
    SigilStringAllocation *allocation = allocations;
    while (allocation != NULL && allocation->value != value) {
        allocation = allocation->next;
    }
    char *grown = realloc(value, size);
    if (grown == NULL) {
        sigil_abort_oom();
    }
    if (allocation != NULL) {
        allocation->value = grown;
    }
    return grown;
}
