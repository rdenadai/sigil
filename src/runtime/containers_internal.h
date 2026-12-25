#ifndef SIGIL_CONTAINERS_INTERNAL_H
#define SIGIL_CONTAINERS_INTERNAL_H

#include "lists_internal.h"

/* Where the bytes of a text are: a constant of the program, behind the handle, or an allocation of their own. */
typedef enum { SIGIL_BYTES_STATIC, SIGIL_BYTES_INSIDE, SIGIL_BYTES_APART } sigil_bytes_storage;

/* The storage of each container, for its own file and for workers/transfer.c, which copies it. */
struct sigil_string {
    uint8_t *bytes;
    uint64_t byte_length;
    uint64_t scalar_length;
    uint64_t refcount;
    uint8_t storage;
};

/* A removal leaves a hole in the entries, so that it does not move the ones after it. `count` holes are among the
 * positions of the container, and the first `first` positions are holes. See hash_index.h. */
typedef struct {
    uint8_t *marks; /* One byte for each of `room` positions: whether it is a hole. */
    uint64_t room;
    uint64_t count;
    uint64_t first;
    uint64_t leaving; /* The position plus one of the entry that a removal takes out now, or zero. */
    /* Where the last read by number ended, so that a loop goes on from there: `rank` entries are before `position`. */
    uint64_t position;
    uint64_t rank;
    uint64_t walked; /* The positions that these reads passed since the holes closed. */
} sigil_holes;

/* The length of the list counts the holes. */
struct sigil_set {
    uint64_t refcount;
    sigil_list *list;
    sigil_holes holes;
    uint64_t *index;
    uint64_t index_capacity;
};

struct sigil_map {
    uint64_t refcount;
    uint64_t length; /* With the holes. */
    sigil_holes holes;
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

/* Close the holes, for the code that reads every entry by its position. */
void sigil_set_close(const sigil_set *set);
void sigil_map_close(const sigil_map *map);

/* Compiled code reads this storage for plain elements. A new state that refuses an access must also be checked in
 * src/codegen/element_access.py. */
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
