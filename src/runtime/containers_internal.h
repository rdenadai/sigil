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
    uint32_t held; /* See sigil_list_hold. */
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
    uint32_t held; /* See sigil_list_hold. */
    sigil_type_ops ops;
    uint8_t *data;
};

/* An enum value is one pointer to a cell. The cell starts like a class object, with a count and a table whose
 * first entry destroys it, so the last release of a long chain goes through the same list and does not recurse.
 * A variant without fields is one static cell with the count 0, which never changes and is never freed. */
typedef struct {
    uint64_t count;
    const void *const *table;
    uint64_t tag;
    unsigned char fields[];
} sigil_enum;

static inline const sigil_type_ops *sigil_enum_fields(const sigil_enum *value) {
    return value->table == NULL ? NULL : value->table[1];
}

#endif
