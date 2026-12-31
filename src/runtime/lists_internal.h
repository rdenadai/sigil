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
    uint8_t inside; /* the block of the list also holds its first storage */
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

/* A short list keeps the elements that it is made with in its own block, so that a literal or a copy is one allocation.
 * That storage is never freed or reallocated alone: a list that outgrows it moves to storage of its own. */
#define SIGIL_LIST_INSIDE_BYTES 128
#define SIGIL_LIST_INSIDE_OFFSET \
    ((sizeof(sigil_list) + _Alignof(max_align_t) - 1) / _Alignof(max_align_t) * _Alignof(max_align_t))

static inline int sigil_list_data_inside(const sigil_list *list) {
    return list->inside && list->data == (const uint8_t *)list + SIGIL_LIST_INSIDE_OFFSET;
}

static inline void sigil_list_free_data(sigil_list *list) {
    if (!sigil_list_data_inside(list)) free(list->data);
}

/* An empty list block, with room in it for `length` elements when they are few; `data` points there, or is null. */
static inline sigil_list *sigil_list_block(const sigil_type_ops *ops, uint64_t length) {
    uint8_t inside = length != 0 && ops->alignment <= _Alignof(max_align_t) &&
                     length <= SIGIL_LIST_INSIDE_BYTES / ops->size;
    sigil_list *list = calloc(1, inside ? SIGIL_LIST_INSIDE_OFFSET + (size_t)(length * ops->size) : sizeof(*list));
    if (list == NULL) return NULL;
    list->inside = inside;
    if (inside) list->data = (uint8_t *)list + SIGIL_LIST_INSIDE_OFFSET;
    return list;
}

static inline uint8_t *sigil_list_at(const sigil_list *list, uint64_t index) {
    return list->data + index * list->ops.size;
}

#endif
