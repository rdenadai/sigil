#ifndef SIGIL_HASH_INDEX_H
#define SIGIL_HASH_INDEX_H

#include "containers_internal.h"
#include "hash.h"

/* The index of a map or a set: each slot holds the position of an entry plus one, or zero. */

/* The hash that chooses the slot of an entry. See hash.h. */
static inline uint64_t sigil_index_hash(const sigil_type_ops *ops, const void *value) {
    uint8_t before = sigil_hash_secret_on;
    sigil_hash_secret_on = 1;
    uint64_t hash = ops->hash(value);
    sigil_hash_secret_on = before;
    return hash;
}

/* The hash of a number is its bits, and many numbers share their low bits (1.0, 2.0, 3.0). Every bit of the
   hash takes part in the choice of the slot, so that such keys do not form one long run of full slots, and so does
   the secret, so that nobody can choose numbers that do. */
static inline uint64_t sigil_hash_slot(uint64_t hash, uint64_t capacity) {
    return sigil_hash_mix(hash, sigil_hash_secret[4], sigil_hash_secret[5]) & (capacity - 1);
}

/* The bytes of an entry while a method of the program reads them. That method can read the collection, too, which
 * closes the holes and moves the entries. Without holes nothing moves: the caller holds the collection. */
typedef struct {
    SIGIL_ALIGNAS(16) uint8_t small[64];
    uint8_t *large;
} sigil_entry_copy;

static inline const void *sigil_entry_keep(
    sigil_entry_copy *copy, const sigil_holes *holes, const sigil_type_ops *ops, const void *entry
) {
    if (holes->count == 0) return entry;
    uint8_t *bytes = copy->small;
    if (ops->size > sizeof(copy->small) || ops->alignment > 16) {
        if (copy->large == NULL) copy->large = sigil_alloc_payload(1, (size_t)ops->size, ops->alignment);
        if (copy->large == NULL) sigil_abort_oom();
        bytes = copy->large;
    }
    memcpy(bytes, entry, (size_t)ops->size);
    return bytes;
}

/* Take the entry at `slot` out of the index, and return its position. The entry itself stays. */
static inline uint64_t sigil_hash_index_remove(
    uint64_t *index, uint64_t capacity, uint64_t slot, const uint8_t *entries, sigil_holes *holes,
    const sigil_type_ops *ops
) {
    sigil_entry_copy copy = {.large = NULL};
    uint64_t mask = capacity - 1;
    holes->leaving = index[slot];
    /* An entry behind the hole moves into it, unless its own slot comes after the hole. */
    for (uint64_t next = (slot + 1) & mask; index[next] != 0; next = (next + 1) & mask) {
        const void *entry = sigil_entry_keep(&copy, holes, ops, entries + (index[next] - 1) * ops->size);
        uint64_t home = sigil_hash_slot(sigil_index_hash(ops, entry), capacity);
        if (((next - home) & mask) >= ((next - slot) & mask)) {
            index[slot] = index[next];
            slot = next;
        }
    }
    index[slot] = 0;
    free(copy.large);
    uint64_t removed = holes->leaving - 1;
    holes->leaving = 0;
    return removed;
}

/* Make a hole of a position whose entry was moved out, and return the new length. */
static inline uint64_t sigil_holes_add(sigil_holes *holes, uint64_t position, uint64_t length, uint64_t capacity) {
    if (position < holes->position) --holes->rank;
    if (position + 1 == length) {
        --length;
        while (length != 0 && length <= holes->room && holes->marks[length - 1]) {
            holes->marks[--length] = 0;
            --holes->count;
        }
        if (length == 0) holes->first = 0;
        if (holes->position > length) holes->position = length;
        return length;
    }
    if (position >= holes->room) {
        uint8_t *marks = realloc(holes->marks, (size_t)capacity);
        if (marks == NULL) sigil_abort_oom();
        memset(marks + holes->room, 0, (size_t)(capacity - holes->room));
        holes->marks = marks;
        holes->room = capacity;
    }
    holes->marks[position] = 1;
    ++holes->count;
    while (holes->first < holes->room && holes->marks[holes->first]) ++holes->first;
    return length;
}

/* Move the entries together, in their order, and return the new length. The slots of the index stay the same. */
static inline uint64_t sigil_holes_close(
    sigil_holes *holes, uint64_t length, uint64_t *index, uint64_t index_capacity, uint8_t *entries,
    uint64_t entry_size, uint8_t *values, uint64_t value_size
) {
    if (holes->count == 0) return length;
    uint64_t *moved = malloc((size_t)length * sizeof(*moved));
    if (moved == NULL) sigil_abort_oom();
    uint64_t kept = 0;
    for (uint64_t start = 0; start < length;) {
        uint8_t hole = start < holes->room && holes->marks[start];
        uint64_t end = start;
        while (end < length && (end < holes->room && holes->marks[end]) == hole) {
            moved[end] = kept + (hole ? 0 : end - start);
            ++end;
        }
        if (!hole) {
            memmove(entries + kept * entry_size, entries + start * entry_size, (size_t)((end - start) * entry_size));
            if (values != NULL) {
                memmove(values + kept * value_size, values + start * value_size, (size_t)((end - start) * value_size));
            }
            kept += end - start;
        }
        start = end;
    }
    for (uint64_t slot = 0; slot < index_capacity; ++slot) {
        if (index[slot] != 0) index[slot] = moved[index[slot] - 1] + 1;
    }
    uint64_t leaving = holes->leaving == 0 ? 0 : moved[holes->leaving - 1] + 1;
    free(moved);
    free(holes->marks);
    *holes = (sigil_holes){.leaving = leaving, .position = holes->rank, .rank = holes->rank};
    return kept;
}

/* Whether the holes are worth the time that closing them takes, which the removals before it paid for. The index of a
 * collection that was large once stays large. */
static inline uint8_t sigil_holes_many(const sigil_holes *holes, uint64_t length, uint64_t index_capacity) {
    return holes->count > length / 2 && holes->count >= index_capacity / 16;
}

/* Whether the reads by number passed so many positions that closing the holes costs no more. */
static inline uint8_t sigil_holes_slow(const sigil_holes *holes, uint64_t length, uint64_t index_capacity) {
    return holes->walked > length + index_capacity;
}

/* Return the position of the entry that has `index` other ones before it. The caller checks that it exists. */
static inline uint64_t sigil_holes_find(sigil_holes *holes, uint64_t index) {
    if (holes->count == 0) return index;
    if (index < holes->rank || holes->position < holes->first) {
        holes->position = holes->first;
        holes->rank = 0;
    }
    uint64_t start = holes->position;
    for (;; ++holes->position) {
        if (holes->position < holes->room && holes->marks[holes->position]) continue;
        if (holes->rank == index) break;
        ++holes->rank;
    }
    holes->walked += holes->position - start;
    return holes->position;
}

/* Return the first empty slot for an entry that is not in the index. */
static inline uint64_t sigil_hash_index_free(const uint64_t *index, uint64_t capacity, uint64_t hash) {
    uint64_t slot = sigil_hash_slot(hash, capacity);
    while (index[slot] != 0) slot = (slot + 1) & (capacity - 1);
    return slot;
}

/* Index `length` entries without holes again. `hash` can call a method that reads the collection, so its old index
 * stays in place. */
static inline uint64_t *sigil_hash_index_new(
    uint64_t capacity, const uint8_t *entries, uint64_t length, const sigil_type_ops *ops
) {
    uint64_t *index = calloc((size_t)capacity, sizeof(*index));
    if (index == NULL) return NULL;
    for (uint64_t each = 0; each < length; ++each) {
        index[sigil_hash_index_free(index, capacity, sigil_index_hash(ops, entries + each * ops->size))] = each + 1;
    }
    return index;
}

/* Return the capacity that an index needs for one more entry than `length`. */
static inline uint64_t sigil_hash_index_capacity(uint64_t capacity, uint64_t length) {
    if (capacity == 0) return 8;
    return (length + 1) * 10 >= capacity * 7 ? capacity * 2 : capacity;
}

#endif
