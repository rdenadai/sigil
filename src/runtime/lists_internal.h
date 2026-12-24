#ifndef SIGIL_LISTS_INTERNAL_H
#define SIGIL_LISTS_INTERNAL_H

#include "runtime_internal.h"

/* Sets, strings, matrices, std.net and std.fs read list storage directly; no other runtime file should. */
struct sigil_list {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    uint64_t mutation_version;
    uint8_t frozen;
    sigil_type_ops ops;
    uint8_t *data;
};

static inline uint8_t *sigil_list_at(const sigil_list *list, uint64_t index) {
    return list->data + index * list->ops.size;
}

static inline uint8_t sigil_value_equals(const sigil_type_ops *ops, const void *left, const void *right) {
    return ops->equals != NULL ? ops->equals(left, right) : memcmp(left, right, (size_t)ops->size) == 0;
}

#endif
