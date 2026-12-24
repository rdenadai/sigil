#ifndef SIGIL_LISTS_INTERNAL_H
#define SIGIL_LISTS_INTERNAL_H

#include "runtime_internal.h"

/* Sets, strings, std.net and std.fs read list storage directly; no other runtime file should. */
struct sigil_list {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    uint64_t mutation_version;
    uint8_t frozen;
    uint32_t held;
    sigil_type_ops ops;
    uint8_t *data;
};

/* The runtime can call a method that the program wrote for an element, such as `to_string`. That method can change or
 * drop the list that the runtime is reading, so a held list stays alive, and a change to it traps. */
static inline void sigil_list_hold(const sigil_list *list) {
    sigil_list *held = (sigil_list *)list;
    ++held->refcount;
    ++held->held;
}

static inline void sigil_list_drop(const sigil_list *list) {
    sigil_list *held = (sigil_list *)list;
    --held->held;
    sigil_list_release(held);
}

static inline uint8_t *sigil_list_at(const sigil_list *list, uint64_t index) {
    return list->data + index * list->ops.size;
}

static inline uint8_t sigil_value_equals(const sigil_type_ops *ops, const void *left, const void *right) {
    return ops->equals != NULL ? ops->equals(left, right) : memcmp(left, right, (size_t)ops->size) == 0;
}

#endif
