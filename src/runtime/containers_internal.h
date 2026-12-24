#ifndef SIGIL_CONTAINERS_INTERNAL_H
#define SIGIL_CONTAINERS_INTERNAL_H

#include "lists_internal.h"

/* The storage of each container, for its own file and for workers/transfer.c, which copies it. */
struct sigil_string {
    uint8_t *bytes;
    uint64_t byte_length;
    uint64_t scalar_length;
    uint64_t refcount;
    uint8_t owns_bytes;
};

struct sigil_set {
    uint64_t refcount;
    sigil_list *list;
    uint64_t *index;
    uint64_t index_capacity;
};

struct sigil_map {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    uint64_t mutation_version;
    uint8_t frozen;
    sigil_type_ops key_ops;
    sigil_type_ops value_ops;
    uint8_t *keys;
    uint8_t *values;
    uint64_t *index;
    uint64_t index_capacity;
};

struct sigil_array {
    uint64_t refcount;
    uint64_t length;
    uint64_t mutation_version;
    uint8_t frozen;
    sigil_type_ops ops;
    uint8_t *data;
};

#endif
