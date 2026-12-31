#ifndef SIGIL_LISTS_INTERNAL_H
#define SIGIL_LISTS_INTERNAL_H

#include "runtime_internal.h"

/* Sets, strings, matrices, std.network.net and std.files.fs read list storage directly; no other runtime file
   should. */
/* Compiled code reads this storage for plain elements. A new state that refuses an access must also be checked in
 * src/codegen/element_access.py. */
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

/* Grow the storage to hold at least `required` elements; a runtime file that builds many elements in a row uses it
   before appending them. */
uint8_t sigil_list_reserve(sigil_list *list, uint64_t required);
/* Append an element whose ownership the list takes over: no copy, retain or release callback runs. */
uint8_t sigil_list_append_move(sigil_list *list, const void *value);

/* Takes ownership of an already initialized, free-compatible payload. */
sigil_list *sigil_list_adopt(const sigil_type_ops *ops, void *data, uint64_t length, uint64_t capacity);

/* The runtime can call a method that the program wrote for an element, such as `to_string` or `equals`. That method can change or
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

#endif
