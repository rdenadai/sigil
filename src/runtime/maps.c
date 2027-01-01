#include "containers_internal.h"
#include "hash_index.h"

#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>

static uint8_t *sigil_map_at(uint8_t *data, uint64_t index, const sigil_type_ops *ops) {
    return data + index * ops->size;
}

static void sigil_map_hold(const sigil_map *map) {
    sigil_map *held = (sigil_map *)map;
    ++held->refcount;
    ++held->held;
}

static void sigil_map_drop(const sigil_map *map) {
    sigil_map *held = (sigil_map *)map;
    --held->held;
    sigil_map_release(held);
}

void sigil_map_close(const sigil_map *source) {
    sigil_map *map = (sigil_map *)source;
    map->length = sigil_holes_close(&map->holes, map->length, map->index, map->index_capacity, map->keys,
                                    map->key_ops.size, map->values, map->value_ops.size);
}

/* Room for `count` entries at once, so that a map built with a known length does not grow the storage and rebuild the
   index several times. The map must be empty. */
static uint8_t sigil_map_reserve_empty(sigil_map *map, uint64_t count) {
    if (count == 0 || map->length != 0) return 1;
    if (count > SIZE_MAX / 70) return 0;
    uint64_t capacity = 0, next;
    while (capacity < count) {
        if (!sigil_next_capacity(capacity, &next) || !sigil_allocation_fits(next, (size_t)map->key_ops.size) ||
            !sigil_allocation_fits(next, (size_t)map->value_ops.size)) return 0;
        capacity = next;
    }
    uint64_t index_capacity = 8;
    while (count * 10 >= index_capacity * 7) {
        if (index_capacity > SIZE_MAX / 14) return 0;
        index_capacity *= 2;
    }
    if (!sigil_allocation_fits(index_capacity, sizeof(uint64_t))) return 0;
    uint8_t *keys = sigil_alloc_payload(capacity, (size_t)map->key_ops.size, map->key_ops.alignment);
    uint8_t *values = sigil_alloc_payload(capacity, (size_t)map->value_ops.size, map->value_ops.alignment);
    if (keys == NULL || values == NULL) { free(keys); free(values); return 0; }
    uint64_t *index = calloc((size_t)index_capacity, sizeof(*index));
    if (index == NULL) { free(keys); free(values); return 0; }
    free(map->keys); free(map->values); free(map->index);
    map->keys = keys; map->values = values; map->capacity = capacity;
    map->index = index; map->index_capacity = index_capacity;
    return 1;
}

static uint8_t sigil_map_grow(sigil_map *map) {
    uint64_t capacity;
    if (!sigil_next_capacity(map->capacity, &capacity) || !sigil_allocation_fits(capacity, (size_t)map->key_ops.size) ||
        !sigil_allocation_fits(capacity, (size_t)map->value_ops.size)) return 0;
    uint8_t *keys = sigil_alloc_payload(capacity, (size_t)map->key_ops.size, map->key_ops.alignment);
    uint8_t *values = sigil_alloc_payload(capacity, (size_t)map->value_ops.size, map->value_ops.alignment);
    if (keys == NULL || values == NULL) { free(keys); free(values); return 0; }
    if (map->length != 0) {
        memcpy(keys, map->keys, (size_t)(map->length * map->key_ops.size));
        memcpy(values, map->values, (size_t)(map->length * map->value_ops.size));
    }
    free(map->keys); free(map->values);
    map->keys = keys; map->values = values; map->capacity = capacity;
    return 1;
}

uint8_t sigil_map_value_contains(const sigil_map *map, const void *value) {
    if (map == NULL || value == NULL) return 0;
    sigil_map_close(map);
    uint8_t found = 0;
    sigil_map_hold(map);
    for (uint64_t index = 0; !found && index < map->length; ++index) {
        found = sigil_value_equals(&map->value_ops, sigil_map_at(map->values, index, &map->value_ops), value);
    }
    sigil_map_drop(map);
    return found;
}

uint64_t sigil_map_hash(const sigil_map *map) {
    if (map == NULL) return 0;
    sigil_map_close(map);
    uint64_t hash = 0;
    sigil_map_hold(map);
    for (uint64_t i = 0; i < map->length; ++i) {
        const uint8_t *key = sigil_map_at(map->keys, i, &map->key_ops);
        const uint8_t *value = sigil_map_at(map->values, i, &map->value_ops);
        uint64_t key_hash = map->key_ops.hash == NULL ? 0 : map->key_ops.hash(key);
        uint64_t value_hash = map->value_ops.hash == NULL ? 0 : map->value_ops.hash(value);
        hash += sigil_hash_secret_on ? sigil_hash_combine(sigil_hash_combine(0, key_hash), value_hash)
                                     : (key_hash ^ (key_hash >> 29)) + (value_hash ^ (value_hash << 17));
    }
    hash ^= map->length;
    sigil_map_drop(map);
    return hash;
}

static uint64_t sigil_map_slot(const sigil_map *map, uint64_t hash, const void *key, uint8_t *found) {
    *found = 0;
    if (map->index_capacity == 0) return 0;
    uint64_t slot = sigil_hash_slot(hash, map->index_capacity);
    sigil_entry_copy copy = {.large = NULL};
    for (uint64_t entry; (entry = map->index[slot]) != 0; slot = (slot + 1) & (map->index_capacity - 1)) {
        const void *stored = sigil_map_at(map->keys, entry - 1, &map->key_ops);
        if (sigil_value_equals(&map->key_ops, sigil_entry_keep(&copy, &map->holes, &map->key_ops, stored), key)) {
            *found = 1;
            break;
        }
    }
    free(copy.large);
    return slot;
}

/* Return the position of a key, or -1. The caller holds the map while it uses the position. */
static int64_t sigil_map_find(const sigil_map *map, const void *key) {
    uint8_t found;
    uint64_t slot = sigil_map_slot(map, sigil_index_hash(&map->key_ops, key), key, &found);
    return found ? (int64_t)map->index[slot] - 1 : -1;
}

uint8_t sigil_map_equals(const sigil_map *left, const sigil_map *right) {
    if (left == NULL || right == NULL) return left == right;
    if (sigil_map_len(left) != sigil_map_len(right)) return 0;
    sigil_map_close(left);
    sigil_map_close(right);
    uint8_t same = 1;
    sigil_map_hold(left);
    sigil_map_hold(right);
    for (uint64_t i = 0; same && i < left->length; ++i) {
        int64_t found = sigil_map_find(right, sigil_map_at(left->keys, i, &left->key_ops));
        same = found >= 0 && sigil_value_equals(&right->value_ops, sigil_map_at(left->values, i, &left->value_ops),
                                                sigil_map_at(right->values, (uint64_t)found, &right->value_ops));
    }
    sigil_map_drop(right);
    sigil_map_drop(left);
    return same;
}

uint8_t sigil_map_content_equals(const sigil_map *left, const sigil_map *right) {
    if (left == right) return 1;
    if (left == NULL || right == NULL) return left == right;
    if (sigil_map_len(left) != sigil_map_len(right)) return 0;
    sigil_map_close(left);
    sigil_map_close(right);
    for (uint64_t i = 0; i < left->length; ++i) {
        const void *left_key = sigil_map_at(left->keys, i, &left->key_ops);
        int64_t found = sigil_map_find(right, left_key);
        if (found < 0) return 0;
        uint64_t right_index = (uint64_t)found;
        const void *right_key = sigil_map_at(right->keys, right_index, &right->key_ops);
        const void *left_value = sigil_map_at(left->values, i, &left->value_ops);
        const void *right_value = sigil_map_at(right->values, right_index, &right->value_ops);
        sigil_type_ops_equals key_equals = left->key_ops.content_equals != NULL
            ? left->key_ops.content_equals
            : left->key_ops.equals;
        sigil_type_ops_equals value_equals = left->value_ops.content_equals != NULL
            ? left->value_ops.content_equals
            : left->value_ops.equals;
        if (key_equals != NULL ? !key_equals(left_key, right_key)
                              : memcmp(left_key, right_key, (size_t)left->key_ops.size) != 0) return 0;
        if (value_equals != NULL ? !value_equals(left_value, right_value)
                                 : memcmp(left_value, right_value, (size_t)left->value_ops.size) != 0) return 0;
    }
    return 1;
}

sigil_map *sigil_map_new(const sigil_type_ops *key_ops, const sigil_type_ops *value_ops, const void *keys,
                         const void *values, uint64_t length) {
    if (key_ops == NULL || value_ops == NULL || key_ops->hash == NULL || key_ops->size == 0 || value_ops->size == 0 ||
        key_ops->alignment == 0 || value_ops->alignment == 0 ||
        (key_ops->alignment & (key_ops->alignment - 1)) != 0 ||
        (value_ops->alignment & (value_ops->alignment - 1)) != 0 ||
        (length != 0 && (keys == NULL || values == NULL))) return NULL;
    sigil_map *map = calloc(1, sizeof(*map));
    if (map == NULL) return NULL;
    map->key_ops = *key_ops; map->value_ops = *value_ops; map->refcount = 1;
    if (!sigil_map_reserve_empty(map, length)) {
        sigil_map_release(map); return NULL;
    }
    for (uint64_t i = 0; i < length; ++i) {
        if (!sigil_map_set(map, (const uint8_t *)keys + i * key_ops->size, (const uint8_t *)values + i * value_ops->size)) {
            sigil_map_release(map); return NULL;
        }
    }
    return map;
}

sigil_map *sigil_map_copy_frozen(const sigil_map *source) {
    if (source == NULL) return NULL;
    /* Keys and values get frozen copies, as in sigil_list_new_frozen. */
    sigil_type_ops key_ops = source->key_ops;
    sigil_type_ops value_ops = source->value_ops;
    uint8_t shared_keys = key_ops.shared;
    uint8_t shared_values = value_ops.shared;
    key_ops.shared = 0;
    value_ops.shared = 0;
    sigil_map_close(source);
    sigil_map_hold(source);
    sigil_map *copy = sigil_map_new(&key_ops, &value_ops, source->keys, source->values, source->length);
    sigil_map_drop(source);
    if (copy == NULL) return NULL;
    copy->key_ops.shared = shared_keys;
    copy->value_ops.shared = shared_values;
    if (sigil_map_freeze(copy)) return copy;
    sigil_map_release(copy);
    return NULL;
}

static sigil_map *sigil_map_retype_impl(const sigil_map *source, const sigil_type_ops *key_ops, const sigil_type_ops *value_ops,
                                       void (*convert_key)(const void *source, void *target),
                                       void (*convert_value)(const void *source, void *target), bool preserve_frozen) {
    if (source == NULL || key_ops == NULL || value_ops == NULL) abort();
    sigil_map *result = sigil_map_new(key_ops, value_ops, NULL, NULL, 0);
    if (result == NULL) sigil_abort_oom();
    uint8_t reserved = sigil_map_reserve_empty(result, source->length);
    void *key_buffer = convert_key == NULL ? NULL : sigil_alloc_payload(1, (size_t)key_ops->size, key_ops->alignment);
    void *value_buffer = convert_value == NULL ? NULL : sigil_alloc_payload(1, (size_t)value_ops->size, value_ops->alignment);
    if (!reserved || (convert_key != NULL && key_buffer == NULL) || (convert_value != NULL && value_buffer == NULL)) {
        free(key_buffer); free(value_buffer); sigil_map_release(result); sigil_abort_oom();
    }
    uint8_t freezes = !preserve_frozen || source->frozen;
    uint8_t shared_keys = result->key_ops.shared;
    uint8_t shared_values = result->value_ops.shared;
    if (freezes) result->key_ops.shared = result->value_ops.shared = 0;
    sigil_map_close(source);
    sigil_map_hold(source);
    for (uint64_t index = 0; index < source->length; ++index) {
        const void *key = sigil_map_at(source->keys, index, &source->key_ops);
        const void *value = sigil_map_at(source->values, index, &source->value_ops);
        if (convert_key != NULL) {
            convert_key(key, key_buffer); key = key_buffer;
            if (sigil_map_find(result, key) >= 0) {
                if (key_ops->release != NULL) key_ops->release(key_buffer);
                free(key_buffer); free(value_buffer); sigil_map_release(result);
                sigil_report("Map retype produced duplicate key");
                sigil_stop(SIGIL_ABORT);
            }
        }
        if (convert_value != NULL) { convert_value(value, value_buffer); value = value_buffer; }
        uint8_t inserted = sigil_map_set(result, key, value);
        if (convert_key != NULL && key_ops->release != NULL) key_ops->release(key_buffer);
        if (convert_value != NULL && value_ops->release != NULL) value_ops->release(value_buffer);
        if (!inserted) {
            free(key_buffer); free(value_buffer); sigil_map_release(result); sigil_abort_oom();
        }
    }
    sigil_map_drop(source);
    free(key_buffer); free(value_buffer);
    result->key_ops.shared = shared_keys;
    result->value_ops.shared = shared_values;
    if (freezes && !sigil_map_freeze(result)) { sigil_map_release(result); abort(); }
    return result;
}

sigil_map *sigil_map_retype(const sigil_map *source, const sigil_type_ops *key_ops, const sigil_type_ops *value_ops,
                            void (*convert_key)(const void *, void *), void (*convert_value)(const void *, void *)) {
    return sigil_map_retype_impl(source, key_ops, value_ops, convert_key, convert_value, false);
}

sigil_map *sigil_map_retype_preserving(const sigil_map *source, const sigil_type_ops *key_ops, const sigil_type_ops *value_ops,
                                       void (*convert_key)(const void *, void *), void (*convert_value)(const void *, void *)) {
    return sigil_map_retype_impl(source, key_ops, value_ops, convert_key, convert_value, true);
}

/* See sigil_list_clone. */
sigil_map *sigil_map_clone(const sigil_map *source, void (*clone_key)(void *, const void *),
                           void (*clone_value)(void *, const void *)) {
    const sigil_type_ops *key_ops = &source->key_ops;
    const sigil_type_ops *value_ops = &source->value_ops;
    sigil_map *copy = sigil_map_new(key_ops, value_ops, NULL, NULL, 0);
    void *new_key = clone_key == NULL ? NULL : sigil_alloc_payload(1, (size_t)key_ops->size, key_ops->alignment);
    void *new_value =
        clone_value == NULL ? NULL : sigil_alloc_payload(1, (size_t)value_ops->size, value_ops->alignment);
    if (copy == NULL || (clone_key != NULL && new_key == NULL) || (clone_value != NULL && new_value == NULL)) {
        sigil_abort_oom();
    }
    if (!sigil_map_reserve_empty(copy, source->length)) sigil_abort_oom();
    sigil_map_close(source);
    sigil_map_hold(source);
    for (uint64_t index = 0; index < source->length; ++index) {
        const void *key = sigil_map_at(source->keys, index, key_ops);
        const void *value = sigil_map_at(source->values, index, value_ops);
        if (clone_key != NULL) {
            clone_key(new_key, key);
            key = new_key;
        }
        if (clone_value != NULL) {
            clone_value(new_value, value);
            value = new_value;
        }
        if (!sigil_map_set(copy, key, value)) sigil_abort_oom();
        if (clone_key != NULL && key_ops->release != NULL) key_ops->release(new_key);
        if (clone_value != NULL && value_ops->release != NULL) value_ops->release(new_value);
    }
    free(new_key);
    free(new_value);
    sigil_map_drop(source);
    return copy;
}

void sigil_map_retain(sigil_map *map) { if (map != NULL) ++map->refcount; }

void sigil_map_release(sigil_map *map) {
    if (map == NULL || --map->refcount != 0) return;
    if (map->key_ops.release != NULL || map->value_ops.release != NULL) {
        sigil_map_close(map);
        for (uint64_t i = 0; i < map->length; ++i) {
            if (map->key_ops.release != NULL) map->key_ops.release(sigil_map_at(map->keys, i, &map->key_ops));
            if (map->value_ops.release != NULL) map->value_ops.release(sigil_map_at(map->values, i, &map->value_ops));
        }
    }
    free(map->keys); free(map->values); free(map->index); free(map->holes.marks); free(map);
}

uint64_t sigil_map_len(const sigil_map *map) { return map == NULL ? 0 : map->length - map->holes.count; }
uint64_t sigil_map_version(const sigil_map *map) { return map == NULL ? 0 : map->mutation_version; }

/* Copy the key of the entry at `index`, and its value when the loop has a name for it. */
uint8_t sigil_map_entry_at(const sigil_map *map, uint64_t index, void *key, void *value) {
    if (map == NULL || index >= sigil_map_len(map)) return 0;
    if (map->holes.count != 0) {
        if (sigil_holes_slow(&map->holes, map->length, map->index_capacity)) sigil_map_close(map);
        index = sigil_holes_find(&((sigil_map *)map)->holes, index);
    }
    sigil_value_copy(&map->key_ops, key, sigil_map_at(map->keys, index, &map->key_ops));
    if (value != NULL) sigil_value_copy(&map->value_ops, value, sigil_map_at(map->values, index, &map->value_ops));
    return 1;
}

uint8_t sigil_map_iterator_get(const sigil_map *map, uint64_t index, void *destination, uint64_t key_offset,
                               uint64_t value_offset) {
    uint8_t *entry = destination;
    return entry != NULL && sigil_map_entry_at(map, index, entry + key_offset, entry + value_offset);
}

uint8_t sigil_map_key_contains(const sigil_map *map, const void *key) {
    if (map == NULL || key == NULL) return 0;
    sigil_map_hold(map);
    uint8_t found = sigil_map_find(map, key) >= 0;
    sigil_map_drop(map);
    return found;
}

uint8_t sigil_map_get(const sigil_map *map, const void *key, void *value_destination) {
    if (map == NULL || key == NULL || value_destination == NULL) return 0;
    sigil_map_hold(map);
    int64_t found = sigil_map_find(map, key);
    if (found >= 0) {
        if (map->value_ops.release != NULL) map->value_ops.release(value_destination);
        sigil_value_copy(&map->value_ops, value_destination, sigil_map_at(map->values, (uint64_t)found, &map->value_ops));
    }
    sigil_map_drop(map);
    return found >= 0;
}

/* Move an entry out of the map and return what happened, as SIGIL_MEMBER_*. */
static uint8_t sigil_map_take_entry(sigil_map *map, const void *key, void *key_destination, void *value_destination) {
    if (map == NULL || key == NULL || key_destination == NULL || value_destination == NULL ||
        sigil_refuse_change(map->frozen, map->held, "map")) return SIGIL_MEMBER_FAILED;
    uint8_t found;
    sigil_map_hold(map);
    uint64_t slot = sigil_map_slot(map, sigil_index_hash(&map->key_ops, key), key, &found);
    if (found) {
        uint64_t i = sigil_hash_index_remove(map->index, map->index_capacity, slot, map->keys, &map->holes,
                                             &map->key_ops);
        memcpy(key_destination, sigil_map_at(map->keys, i, &map->key_ops), (size_t)map->key_ops.size);
        memcpy(value_destination, sigil_map_at(map->values, i, &map->value_ops), (size_t)map->value_ops.size);
        map->length = sigil_holes_add(&map->holes, i, map->length, map->capacity);
        if (sigil_holes_many(&map->holes, map->length, map->index_capacity)) sigil_map_close(map);
        ++map->mutation_version;
    }
    sigil_map_drop(map);
    return found ? SIGIL_MEMBER_CHANGED : SIGIL_MEMBER_UNCHANGED;
}

uint8_t sigil_map_remove(sigil_map *map, const void *key, void *key_destination, void *value_destination) {
    return sigil_map_take_entry(map, key, key_destination, value_destination) == SIGIL_MEMBER_CHANGED;
}

static uint8_t *sigil_map_scratch(const sigil_type_ops *ops, uint8_t *bytes, size_t size);

/* Put a value in the place of one that the map has. */
static uint8_t sigil_map_replace(sigil_map *map, uint8_t *destination, const void *value) {
    const sigil_type_ops *ops = &map->value_ops;
    sigil_type_ops_equals equals = ops->content_equals != NULL ? ops->content_equals : ops->equals;
    uint8_t unchanged = equals != NULL ? equals(destination, value) : memcmp(destination, value, (size_t)ops->size) == 0;
    if (ops->copy == NULL && ops->retain == NULL && ops->release == NULL) {
        /* A plain value needs no ownership transfer, and the source can be the slot itself. */
        memmove(destination, value, (size_t)ops->size);
    } else {
        SIGIL_ALIGNAS(SIGIL_MAX_ALIGNMENT) uint8_t scratch[64];
        uint8_t *replacement = sigil_map_scratch(ops, scratch, sizeof scratch);
        if (replacement == NULL) return 0;
        sigil_value_copy(ops, replacement, value);
        if (ops->release != NULL) ops->release(destination);
        memcpy(destination, replacement, (size_t)ops->size);
        if (replacement != scratch) free(replacement);
    }
    if (!unchanged) ++map->mutation_version;
    return 1;
}

/* Make room in the index for one more entry, and give the slot of its hash. */
static uint8_t sigil_map_index_room(sigil_map *map, uint64_t hash, uint64_t *slot) {
    uint64_t capacity = sigil_hash_index_capacity(map->index_capacity, sigil_map_len(map));
    if (capacity == map->index_capacity) return 1;
    sigil_map_close(map);
    uint64_t *index = sigil_hash_index_new(capacity, map->keys, map->length, &map->key_ops);
    if (index == NULL) return 0;
    free(map->index);
    map->index = index;
    map->index_capacity = capacity;
    *slot = sigil_hash_index_free(index, capacity, hash);
    return 1;
}

/* Make room for one more entry: in the place of the holes when they are enough, or in larger storage. */
static uint8_t sigil_map_room(sigil_map *map) {
    if (map->length < map->capacity) return 1;
    if (map->holes.count > map->length / 4) sigil_map_close(map);
    return map->length < map->capacity || sigil_map_grow(map);
}

static uint8_t *sigil_map_scratch(const sigil_type_ops *ops, uint8_t *bytes, size_t size) {
    if (ops->size <= size && ops->alignment <= SIGIL_MAX_ALIGNMENT) return bytes;
    return sigil_alloc_payload(1, (size_t)ops->size, ops->alignment);
}

static uint8_t sigil_map_add(sigil_map *map, uint64_t hash, uint64_t slot, const void *key, const void *value) {
    /* The key or the value can be in the storage that changes, so copy both first. */
    SIGIL_ALIGNAS(SIGIL_MAX_ALIGNMENT) uint8_t key_scratch[64], value_scratch[64];
    uint8_t *stored_key = sigil_map_scratch(&map->key_ops, key_scratch, sizeof key_scratch);
    uint8_t *stored_value = sigil_map_scratch(&map->value_ops, value_scratch, sizeof value_scratch);
    uint8_t copied = stored_key != NULL && stored_value != NULL;
    if (copied) {
        sigil_value_copy(&map->key_ops, stored_key, key);
        sigil_value_copy(&map->value_ops, stored_value, value);
    }
    uint8_t added = copied && sigil_map_index_room(map, hash, &slot) && sigil_map_room(map);
    if (added) {
        memcpy(sigil_map_at(map->keys, map->length, &map->key_ops), stored_key, (size_t)map->key_ops.size);
        memcpy(sigil_map_at(map->values, map->length, &map->value_ops), stored_value, (size_t)map->value_ops.size);
        map->index[slot] = ++map->length;
        ++map->mutation_version;
    } else if (copied) {
        if (map->key_ops.release != NULL) map->key_ops.release(stored_key);
        if (map->value_ops.release != NULL) map->value_ops.release(stored_value);
    }
    if (stored_key != key_scratch) free(stored_key);
    if (stored_value != value_scratch) free(stored_value);
    return added;
}

uint8_t sigil_map_set(sigil_map *map, const void *key, const void *value) {
    if (map == NULL || key == NULL || value == NULL || sigil_refuse_change(map->frozen, map->held, "map")) return 0;
    uint8_t found;
    sigil_map_hold(map);
    uint64_t hash = sigil_index_hash(&map->key_ops, key);
    uint64_t slot = sigil_map_slot(map, hash, key, &found);
    uint8_t done = found
        ? sigil_map_replace(map, sigil_map_at(map->values, map->index[slot] - 1, &map->value_ops), value)
        : sigil_map_add(map, hash, slot, key, value);
    sigil_map_drop(map);
    return done;
}

/* Only for m.set(k, m.get(k, 0) + 1) on map[string, int64]. A hit changes
 * a plain integer without ownership callbacks. A miss uses the normal
 * insertion path, including a second lookup before any resize. */
uint8_t sigil_map_increment_i64(sigil_map *map, const void *key) {
    if (map == NULL || key == NULL) return 0;
    sigil_map_hold(map);
    int64_t index = sigil_map_find(map, key);
    sigil_map_drop(map);
    int64_t count = 1;
    if (index < 0) return sigil_map_set(map, key, &count);

    /* No user code can run between the lookup and this write. Evaluate
     * the checked addition before reporting a forbidden mutation. */
    uint8_t *value = sigil_map_at(map->values, (uint64_t)index, &map->value_ops);
    memcpy(&count, value, sizeof count);
    if (count == INT64_MAX) return 2;
    if (sigil_refuse_change(map->frozen, map->held, "map")) return 0;
    ++count;
    memcpy(value, &count, sizeof count);
    ++map->mutation_version;
    return 1;
}

uint8_t sigil_map_freeze(sigil_map *map) {
    if (map == NULL || map->frozen) return map != NULL;
    sigil_map_close(map);
    for (uint64_t i = 0; i < map->length; ++i) {
        if (map->key_ops.freeze != NULL && !map->key_ops.freeze(sigil_map_at(map->keys, i, &map->key_ops))) return 0;
        if (map->value_ops.freeze != NULL && !map->value_ops.freeze(sigil_map_at(map->values, i, &map->value_ops))) return 0;
    }
    map->frozen = 1;
    return 1;
}

void sigil_print_map(const sigil_map *map, sigil_value_printer print_key, sigil_value_printer print_value) {
    if (map == NULL) {
        sigil_put("{}");
        return;
    }
    sigil_map_close(map);
    sigil_map_hold(map);
    sigil_put_char('{');
    for (uint64_t index = 0; index < map->length; ++index) {
        if (index != 0) sigil_put(", ");
        print_key(sigil_map_at(map->keys, index, &map->key_ops));
        sigil_put(": ");
        print_value(sigil_map_at(map->values, index, &map->value_ops));
    }
    sigil_put_char('}');
    sigil_map_drop(map);
}

uint8_t sigil_map_contains(const sigil_map *map, const void *key) { return sigil_map_key_contains(map, key); }

uint8_t sigil_map_take(sigil_map *map, const void *key, void *value_destination) {
    if (map == NULL) return SIGIL_MEMBER_FAILED;
    /* The removed key can own the map, so nothing reads the map after its release. */
    const sigil_type_ops ops = map->key_ops;
    SIGIL_ALIGNAS(SIGIL_MAX_ALIGNMENT) uint8_t scratch[64];
    void *removed = ops.size <= sizeof scratch && ops.alignment <= SIGIL_MAX_ALIGNMENT
        ? scratch
        : sigil_alloc_payload(1, (size_t)ops.size, ops.alignment);
    if (removed == NULL) return SIGIL_MEMBER_FAILED;
    uint8_t done = sigil_map_take_entry(map, key, removed, value_destination);
    if (done == SIGIL_MEMBER_CHANGED && ops.release != NULL) ops.release(removed);
    if (removed != scratch) free(removed);
    return done;
}

uint8_t sigil_map_clear(sigil_map *map) {
    if (map == NULL || sigil_refuse_change(map->frozen, map->held, "map")) return 0;
    uint8_t changed = map->length != 0;
    if (map->key_ops.release != NULL || map->value_ops.release != NULL) {
        sigil_map_close(map);
        for (uint64_t i = 0; i < map->length; ++i) {
            if (map->key_ops.release != NULL) map->key_ops.release(sigil_map_at(map->keys, i, &map->key_ops));
            if (map->value_ops.release != NULL) map->value_ops.release(sigil_map_at(map->values, i, &map->value_ops));
        }
    }
    map->length = 0;
    free(map->holes.marks);
    map->holes = (sigil_holes){0};
    if (map->index_capacity > 1024) {
        free(map->keys);
        free(map->values);
        free(map->index);
        map->keys = map->values = NULL;
        map->index = NULL;
        map->capacity = map->index_capacity = 0;
    } else if (map->index_capacity != 0) {
        memset(map->index, 0, (size_t)map->index_capacity * sizeof(*map->index));
    }
    if (changed) ++map->mutation_version;
    return 1;
}

static sigil_list *sigil_map_column(const sigil_map *map, const sigil_type_ops *ops, uint8_t *const *data) {
    sigil_map_close(map);
    sigil_list *column = sigil_list_new(ops, *data, map->length);
    if (column == NULL) sigil_abort_oom();
    return column;
}

sigil_list *sigil_map_keys(const sigil_map *map) { return sigil_map_column(map, &map->key_ops, &map->keys); }
sigil_list *sigil_map_values(const sigil_map *map) { return sigil_map_column(map, &map->value_ops, &map->values); }
