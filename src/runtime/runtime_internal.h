#ifndef SIGIL_RUNTIME_INTERNAL_H
#define SIGIL_RUNTIME_INTERNAL_H

#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

static inline int sigil_allocation_fits(uint64_t count, size_t element_size) {
    return element_size == 0 || count <= SIZE_MAX / element_size;
}

static inline int sigil_next_capacity(uint64_t capacity, uint64_t *next) {
    if (capacity > SIZE_MAX / 2) {
        return 0;
    }
    *next = capacity == 0 ? 4 : capacity * 2;
    return 1;
}

static inline void sigil_abort_oom(void) {
    abort();
}

static inline void *sigil_alloc_payload(uint64_t count, size_t size, uint64_t alignment) {
    if (count == 0 || alignment == 0 || (alignment & (alignment - 1)) != 0 || !sigil_allocation_fits(count, size)) {
        return NULL;
    }
    size_t bytes = (size_t)(count * size);
    if (alignment <= _Alignof(max_align_t)) {
        return malloc(bytes);
    }
    if (bytes > SIZE_MAX - (size_t)alignment + 1) {
        return NULL;
    }
    size_t aligned_bytes = (bytes + (size_t)alignment - 1) & ~((size_t)alignment - 1);
    return aligned_alloc((size_t)alignment, aligned_bytes);
}

char *sigil_string_alloc(size_t size);
char *sigil_string_realloc(char *value, size_t size);

typedef void (*sigil_type_ops_copy)(void *destination, const void *source);
typedef void (*sigil_type_ops_retain)(void *value);
typedef void (*sigil_type_ops_release)(void *value);
typedef uint8_t (*sigil_type_ops_freeze)(void *value);
typedef uint8_t (*sigil_type_ops_equals)(const void *left, const void *right);
typedef uint64_t (*sigil_type_ops_hash)(const void *value);

typedef struct {
    uint64_t size;
    uint64_t alignment;
    uint8_t copy_owns;
    sigil_type_ops_copy copy;
    sigil_type_ops_retain retain;
    sigil_type_ops_release release;
    sigil_type_ops_freeze freeze;
    sigil_type_ops_equals equals;
    sigil_type_ops_hash hash;
} sigil_type_ops;

typedef struct sigil_list sigil_list;
typedef struct sigil_set sigil_set;
typedef struct sigil_map sigil_map;

sigil_list *sigil_list_new(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_list *sigil_list_copy_frozen(const sigil_list *source);
uint8_t sigil_list_equals(const sigil_list *left, const sigil_list *right);
uint64_t sigil_list_hash(const sigil_list *list);
void sigil_list_retain(sigil_list *list);
void sigil_list_release(sigil_list *list);
uint64_t sigil_list_len(const sigil_list *list);
uint8_t sigil_list_get(const sigil_list *list, uint64_t index, void *destination);
uint8_t sigil_list_pop(sigil_list *list, uint64_t index, void *destination);
uint8_t sigil_list_append(sigil_list *list, const void *value);
uint8_t sigil_list_freeze(sigil_list *list);

sigil_set *sigil_set_new(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_set *sigil_set_copy_frozen(const sigil_set *source);
uint8_t sigil_set_equals(const sigil_set *left, const sigil_set *right);
uint64_t sigil_set_hash(const sigil_set *set);
void sigil_set_retain(sigil_set *set);
void sigil_set_release(sigil_set *set);
uint64_t sigil_set_len(const sigil_set *set);
uint8_t sigil_set_get(const sigil_set *set, uint64_t index, void *destination);
uint8_t sigil_set_contains(const sigil_set *set, const void *value);
uint8_t sigil_set_remove(sigil_set *set, const void *value, void *destination);
uint8_t sigil_set_insert(sigil_set *set, const void *value);
uint8_t sigil_set_freeze(sigil_set *set);

sigil_map *sigil_map_new(const sigil_type_ops *key_ops, const sigil_type_ops *value_ops, const void *keys,
                         const void *values, uint64_t length);
sigil_map *sigil_map_copy_frozen(const sigil_map *source);
uint8_t sigil_map_equals(const sigil_map *left, const sigil_map *right);
uint64_t sigil_map_hash(const sigil_map *map);
void sigil_map_retain(sigil_map *map);
void sigil_map_release(sigil_map *map);
uint64_t sigil_map_len(const sigil_map *map);
uint8_t sigil_map_get(const sigil_map *map, const void *key, void *value_destination);
uint8_t sigil_map_remove(sigil_map *map, const void *key, void *key_destination, void *value_destination);
uint8_t sigil_map_set(sigil_map *map, const void *key, const void *value);
uint8_t sigil_map_freeze(sigil_map *map);

#endif
