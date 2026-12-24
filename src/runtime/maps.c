#include "hash_index.h"

#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>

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

static uint8_t sigil_map_rebuild_index(sigil_map *map, uint64_t capacity) {
    uint64_t *index = calloc((size_t)capacity, sizeof(*index));
    if (index == NULL) return 0;
    uint64_t *old_index = map->index;
    uint64_t old_capacity = map->index_capacity;
    map->index = index;
    map->index_capacity = capacity;
    for (uint64_t i = 0; i < map->length; ++i) {
        uint64_t slot = sigil_hash_slot(map->key_ops.hash(sigil_map_at(map->keys, i, &map->key_ops)), capacity);
        for (uint64_t probes = 0; probes < capacity; ++probes) {
            if (index[slot] == 0) {
                index[slot] = i + 1;
                break;
            }
            slot = (slot + 1) & (capacity - 1);
        }
        if (index[slot] != i + 1) {
            free(index); map->index = old_index; map->index_capacity = old_capacity; return 0;
        }
    }
    free(old_index);
    return 1;
}

static uint8_t sigil_map_key_equals(const sigil_map *map, uint64_t index, const void *key) {
    const uint8_t *stored = sigil_map_at(map->keys, index, &map->key_ops);
    return map->key_ops.equals != NULL ? map->key_ops.equals(stored, key) : memcmp(stored, key, (size_t)map->key_ops.size) == 0;
}

uint8_t sigil_map_value_contains(const sigil_map *map, const void *value) {
    if (map == NULL || value == NULL) return 0;
    for (uint64_t index = 0; index < map->length; ++index) {
        const void *stored = sigil_map_at(map->values, index, &map->value_ops);
        if (map->value_ops.equals != NULL ? map->value_ops.equals(stored, value)
                                           : memcmp(stored, value, (size_t)map->value_ops.size) == 0) return 1;
    }
    return 0;
}

uint64_t sigil_map_hash(const sigil_map *map) {
    if (map == NULL) return 0;
    uint64_t hash = 0;
    for (uint64_t i = 0; i < map->length; ++i) {
        const uint8_t *key = sigil_map_at(map->keys, i, &map->key_ops);
        const uint8_t *value = sigil_map_at(map->values, i, &map->value_ops);
        uint64_t key_hash = map->key_ops.hash == NULL ? 0 : map->key_ops.hash(key);
        uint64_t value_hash = map->value_ops.hash == NULL ? 0 : map->value_ops.hash(value);
        hash += (key_hash ^ (key_hash >> 29)) + (value_hash ^ (value_hash << 17));
    }
    return hash ^ map->length;
}

static uint64_t sigil_map_slot(const sigil_map *map, const void *key, uint8_t *found) {
    if (map->index_capacity == 0) {
        *found = 0;
        return 0;
    }
    uint64_t slot = sigil_hash_slot(map->key_ops.hash(key), map->index_capacity);
    for (uint64_t probes = 0; probes < map->index_capacity; ++probes) {
        uint64_t entry = map->index[slot];
        if (entry == 0) {
            *found = 0;
            return slot;
        }
        if (sigil_map_key_equals(map, entry - 1, key)) {
            *found = 1;
            return slot;
        }
        slot = (slot + 1) & (map->index_capacity - 1);
    }
    *found = 0;
    return 0;
}

uint8_t sigil_map_equals(const sigil_map *left, const sigil_map *right) {
    if (left == NULL || right == NULL) return left == right;
    if (left->length != right->length) return 0;
    for (uint64_t i = 0; i < left->length; ++i) {
        const uint8_t *key = sigil_map_at(left->keys, i, &left->key_ops);
        uint8_t *value = sigil_alloc_payload(1, (size_t)right->value_ops.size, right->value_ops.alignment);
        if (value == NULL) return 0;
        memset(value, 0, (size_t)right->value_ops.size);
        uint8_t found = sigil_map_get(right, key, value);
        const uint8_t *left_value = sigil_map_at(left->values, i, &left->value_ops);
        uint8_t equal = found && (right->value_ops.equals == NULL || right->value_ops.equals(left_value, value));
        if (right->value_ops.release != NULL) right->value_ops.release(value);
        free(value);
        if (!equal) return 0;
    }
    return 1;
}

uint8_t sigil_map_content_equals(const sigil_map *left, const sigil_map *right) {
    if (left == right) return 1;
    if (left == NULL || right == NULL) return left == right;
    if (left->length != right->length) return 0;
    for (uint64_t i = 0; i < left->length; ++i) {
        const void *left_key = sigil_map_at(left->keys, i, &left->key_ops);
        uint8_t found;
        uint64_t slot = sigil_map_slot(right, left_key, &found);
        if (!found) return 0;
        uint64_t right_index = right->index[slot] - 1;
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
    key_ops.shared = 0;
    value_ops.shared = 0;
    sigil_map *copy = sigil_map_new(&key_ops, &value_ops, source->keys, source->values, source->length);
    if (copy == NULL) return NULL;
    copy->key_ops.shared = source->key_ops.shared;
    copy->value_ops.shared = source->value_ops.shared;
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
    void *key_buffer = convert_key == NULL ? NULL : sigil_alloc_payload(1, (size_t)key_ops->size, key_ops->alignment);
    void *value_buffer = convert_value == NULL ? NULL : sigil_alloc_payload(1, (size_t)value_ops->size, value_ops->alignment);
    if ((convert_key != NULL && key_buffer == NULL) || (convert_value != NULL && value_buffer == NULL)) {
        free(key_buffer); free(value_buffer); sigil_map_release(result); sigil_abort_oom();
    }
    uint8_t freezes = !preserve_frozen || source->frozen;
    uint8_t shared_keys = result->key_ops.shared;
    uint8_t shared_values = result->value_ops.shared;
    if (freezes) result->key_ops.shared = result->value_ops.shared = 0;
    for (uint64_t index = 0; index < source->length; ++index) {
        const void *key = sigil_map_at(source->keys, index, &source->key_ops);
        const void *value = sigil_map_at(source->values, index, &source->value_ops);
        if (convert_key != NULL) {
            convert_key(key, key_buffer); key = key_buffer;
            uint8_t duplicate;
            (void)sigil_map_slot(result, key, &duplicate);
            if (duplicate) {
                if (key_ops->release != NULL) key_ops->release(key_buffer);
                free(key_buffer); free(value_buffer); sigil_map_release(result);
                fputs("Map retype produced duplicate key\n", stderr);
                abort();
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

void sigil_map_retain(sigil_map *map) { if (map != NULL) ++map->refcount; }

void sigil_map_release(sigil_map *map) {
    if (map == NULL || --map->refcount != 0) return;
    for (uint64_t i = 0; i < map->length; ++i) {
        if (map->key_ops.release != NULL) map->key_ops.release(sigil_map_at(map->keys, i, &map->key_ops));
        if (map->value_ops.release != NULL) map->value_ops.release(sigil_map_at(map->values, i, &map->value_ops));
    }
    free(map->keys); free(map->values); free(map->index); free(map);
}

uint64_t sigil_map_len(const sigil_map *map) { return map == NULL ? 0 : map->length; }
uint64_t sigil_map_version(const sigil_map *map) { return map == NULL ? 0 : map->mutation_version; }

uint8_t sigil_map_iterator_get(const sigil_map *map, uint64_t index, void *destination, uint64_t key_offset,
                               uint64_t value_offset) {
    if (map == NULL || destination == NULL || index >= map->length) return 0;
    const uint8_t *key = sigil_map_at(map->keys, index, &map->key_ops);
    const uint8_t *value = sigil_map_at(map->values, index, &map->value_ops);
    uint8_t *entry = destination;
    sigil_value_copy(&map->key_ops, entry + key_offset, key);
    sigil_value_copy(&map->value_ops, entry + value_offset, value);
    return 1;
}

uint8_t sigil_map_key_contains(const sigil_map *map, const void *key) {
    if (map == NULL || key == NULL) return 0;
    uint8_t found;
    sigil_map_slot(map, key, &found);
    return found;
}

uint8_t sigil_map_get(const sigil_map *map, const void *key, void *value_destination) {
    if (map == NULL || key == NULL || value_destination == NULL) return 0;
    uint8_t found;
    uint64_t slot = sigil_map_slot(map, key, &found);
    if (!found) return 0;
        uint8_t *source = sigil_map_at(map->values, map->index[slot] - 1, &map->value_ops);
        if (map->value_ops.release != NULL) map->value_ops.release(value_destination);
        sigil_value_copy(&map->value_ops, value_destination, source);
    return 1;
}

uint8_t sigil_map_remove(sigil_map *map, const void *key, void *key_destination, void *value_destination) {
    if (map == NULL || key == NULL || key_destination == NULL || value_destination == NULL || sigil_refuse_change(map->frozen, map->held, "map")) return 0;
    uint8_t found;
    uint64_t slot = sigil_map_slot(map, key, &found);
    if (found) {
            uint64_t i = map->index[slot] - 1;
            uint8_t *stored_key = sigil_map_at(map->keys, i, &map->key_ops);
            uint8_t *stored_value = sigil_map_at(map->values, i, &map->value_ops);
            memcpy(key_destination, stored_key, (size_t)map->key_ops.size);
            memcpy(value_destination, stored_value, (size_t)map->value_ops.size);
            sigil_hash_index_remove(map->index, map->index_capacity, slot, map->keys, map->length, &map->key_ops);
            if (i + 1 < map->length) {
                memmove(stored_key, sigil_map_at(map->keys, i + 1, &map->key_ops),
                        (size_t)((map->length - i - 1) * map->key_ops.size));
                memmove(stored_value, sigil_map_at(map->values, i + 1, &map->value_ops),
                        (size_t)((map->length - i - 1) * map->value_ops.size));
            }
            --map->length;
            ++map->mutation_version;
            return 1;
    }
    return 0;
}

uint8_t sigil_map_set(sigil_map *map, const void *key, const void *value) {
    if (map == NULL || key == NULL || value == NULL || sigil_refuse_change(map->frozen, map->held, "map")) return 0;
    uint8_t found;
    uint64_t slot = map->index_capacity == 0 ? 0 : sigil_map_slot(map, key, &found);
    if (map->index_capacity != 0 && found) {
            uint64_t i = map->index[slot] - 1;
            uint8_t *destination = sigil_map_at(map->values, i, &map->value_ops);
            uint8_t changed = map->value_ops.content_equals != NULL
                ? !map->value_ops.content_equals(destination, value)
                : map->value_ops.equals == NULL
                ? memcmp(destination, value, (size_t)map->value_ops.size) != 0
                : !map->value_ops.equals(destination, value);
            uint8_t *replacement = sigil_alloc_payload(1, (size_t)map->value_ops.size, map->value_ops.alignment);
            if (replacement == NULL) return 0;
            sigil_value_copy(&map->value_ops, replacement, value);
            if (map->value_ops.release != NULL) map->value_ops.release(destination);
            memcpy(destination, replacement, (size_t)map->value_ops.size);
            free(replacement);
            if (changed) ++map->mutation_version;
            return 1;
    }
    uint8_t *temporary_key = sigil_alloc_payload(1, (size_t)map->key_ops.size, map->key_ops.alignment);
    uint8_t *temporary_value = sigil_alloc_payload(1, (size_t)map->value_ops.size, map->value_ops.alignment);
    if (temporary_key == NULL || temporary_value == NULL) {
        free(temporary_key); free(temporary_value); return 0;
    }
    sigil_value_copy(&map->key_ops, temporary_key, key);
    sigil_value_copy(&map->value_ops, temporary_value, value);
    if (map->length == map->capacity && !sigil_map_grow(map)) {
        if (map->key_ops.release != NULL) map->key_ops.release(temporary_key);
        if (map->value_ops.release != NULL) map->value_ops.release(temporary_value);
        free(temporary_key); free(temporary_value);
        return 0;
    }
    if (map->index_capacity == 0) {
        if (!sigil_map_rebuild_index(map, 8)) {
            if (map->key_ops.release != NULL) map->key_ops.release(temporary_key);
            if (map->value_ops.release != NULL) map->value_ops.release(temporary_value);
            free(temporary_key); free(temporary_value); return 0;
        }
    } else if ((map->length + 1) * 10 >= map->index_capacity * 7) {
        if (!sigil_map_rebuild_index(map, map->index_capacity * 2)) {
            if (map->key_ops.release != NULL) map->key_ops.release(temporary_key);
            if (map->value_ops.release != NULL) map->value_ops.release(temporary_value);
            free(temporary_key); free(temporary_value); return 0;
        }
    }
    uint8_t *stored_key = sigil_map_at(map->keys, map->length, &map->key_ops);
    uint8_t *stored_value = sigil_map_at(map->values, map->length, &map->value_ops);
    memcpy(stored_key, temporary_key, (size_t)map->key_ops.size);
    memcpy(stored_value, temporary_value, (size_t)map->value_ops.size);
    free(temporary_key); free(temporary_value);
    ++map->length;
    slot = sigil_map_slot(map, stored_key, &found);
    if (found) return 0;
    map->index[slot] = map->length;
    ++map->mutation_version;
    return 1;
}

uint8_t sigil_map_freeze(sigil_map *map) {
    if (map == NULL || map->frozen) return map != NULL;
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

uint8_t sigil_map_contains(const sigil_map *map, const void *key) {
    if (map == NULL || key == NULL) return 0;
    uint8_t found;
    sigil_map_slot(map, key, &found);
    return found;
}

uint8_t sigil_map_take(sigil_map *map, const void *key, void *value_destination) {
    if (map == NULL || key == NULL || sigil_refuse_change(map->frozen, map->held, "map")) return SIGIL_MEMBER_FAILED;
    if (!sigil_map_contains(map, key)) return SIGIL_MEMBER_UNCHANGED;
    void *removed = sigil_alloc_payload(1, (size_t)map->key_ops.size, map->key_ops.alignment);
    if (removed == NULL) return SIGIL_MEMBER_FAILED;
    uint8_t done = sigil_map_remove(map, key, removed, value_destination);
    if (done && map->key_ops.release != NULL) map->key_ops.release(removed);
    free(removed);
    return done ? SIGIL_MEMBER_CHANGED : SIGIL_MEMBER_FAILED;
}

uint8_t sigil_map_clear(sigil_map *map) {
    if (map == NULL || sigil_refuse_change(map->frozen, map->held, "map")) return 0;
    if (map->length == 0) return 1;
    for (uint64_t i = 0; i < map->length; ++i) {
        if (map->key_ops.release != NULL) map->key_ops.release(sigil_map_at(map->keys, i, &map->key_ops));
        if (map->value_ops.release != NULL) map->value_ops.release(sigil_map_at(map->values, i, &map->value_ops));
    }
    map->length = 0;
    memset(map->index, 0, (size_t)map->index_capacity * sizeof(*map->index));
    ++map->mutation_version;
    return 1;
}

static sigil_list *sigil_map_column(const sigil_map *map, const sigil_type_ops *ops, const uint8_t *data) {
    sigil_list *column = sigil_list_new(ops, data, map->length);
    if (column == NULL) sigil_abort_oom();
    return column;
}

sigil_list *sigil_map_keys(const sigil_map *map) { return sigil_map_column(map, &map->key_ops, map->keys); }
sigil_list *sigil_map_values(const sigil_map *map) { return sigil_map_column(map, &map->value_ops, map->values); }
