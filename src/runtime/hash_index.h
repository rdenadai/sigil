#ifndef SIGIL_HASH_INDEX_H
#define SIGIL_HASH_INDEX_H

#include "runtime_internal.h"

/* The index of a map or a set: each slot holds the position of an entry plus one, or zero. */

/* The hash of a number is its bits, and many numbers share their low bits (1.0, 2.0, 3.0). Every bit of the
   hash takes part in the choice of the slot, so that such keys do not form one long run of full slots. */
static inline uint64_t sigil_hash_slot(uint64_t hash, uint64_t capacity) {
    hash ^= hash >> 32;
    return ((hash * 0x9e3779b97f4a7c15ULL) >> 32) & (capacity - 1);
}

/* Take the entry at `slot` out of the index. Call it while `entries` still holds all `length` entries. */
static inline void sigil_hash_index_remove(
    uint64_t *index, uint64_t capacity, uint64_t slot, const uint8_t *entries, uint64_t length, const sigil_type_ops *ops
) {
    uint64_t removed = index[slot];
    uint64_t mask = capacity - 1;
    /* An entry behind the hole moves into it, unless its own slot comes after the hole. */
    for (uint64_t next = (slot + 1) & mask; index[next] != 0; next = (next + 1) & mask) {
        uint64_t home = sigil_hash_slot(ops->hash(entries + (index[next] - 1) * ops->size), capacity);
        if (((next - home) & mask) >= ((next - slot) & mask)) {
            index[slot] = index[next];
            slot = next;
        }
    }
    index[slot] = 0;
    if (removed == length) return;
    for (uint64_t each = 0; each < capacity; ++each) index[each] -= index[each] > removed;
}

/* Return the first empty slot for an entry that is not in the index. */
static inline uint64_t sigil_hash_index_free(const uint64_t *index, uint64_t capacity, uint64_t hash) {
    uint64_t slot = sigil_hash_slot(hash, capacity);
    while (index[slot] != 0) slot = (slot + 1) & (capacity - 1);
    return slot;
}

/* Index `length` entries again. `hash` can call a method that reads the collection, so its old index stays in place. */
static inline uint64_t *sigil_hash_index_new(
    uint64_t capacity, const uint8_t *entries, uint64_t length, const sigil_type_ops *ops
) {
    uint64_t *index = calloc((size_t)capacity, sizeof(*index));
    if (index == NULL) return NULL;
    for (uint64_t each = 0; each < length; ++each) {
        index[sigil_hash_index_free(index, capacity, ops->hash(entries + each * ops->size))] = each + 1;
    }
    return index;
}

/* Return the capacity that an index needs for one more entry than `length`. */
static inline uint64_t sigil_hash_index_capacity(uint64_t capacity, uint64_t length) {
    if (capacity == 0) return 8;
    return (length + 1) * 10 >= capacity * 7 ? capacity * 2 : capacity;
}

#endif
