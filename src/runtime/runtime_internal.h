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

typedef struct sigil_string sigil_string;
typedef struct {
    const char *code;
    const char *message;
} sigil_pipeline_error_value;
sigil_string *sigil_string_new(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length);
sigil_string *sigil_string_new_static(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length);
sigil_string *sigil_string_from_input(const uint8_t *bytes, uint64_t byte_length);
sigil_string *sigil_string_from_scalar(uint32_t scalar);
uint8_t sigil_string_to_scalar(const sigil_string *value, uint32_t *scalar);
void sigil_string_retain(sigil_string *value);
void sigil_string_release(sigil_string *value);
uint64_t sigil_string_byte_length(const sigil_string *value);
const uint8_t *sigil_string_bytes(const sigil_string *value);
char *sigil_string_to_cstr(const sigil_string *value);
uint64_t sigil_string_scalar_length(const sigil_string *value);
uint8_t sigil_string_scalar_at(const sigil_string *value, uint64_t index, uint32_t *scalar);
uint8_t sigil_string_equals(const sigil_string *left, const sigil_string *right);
uint64_t sigil_string_hash(const sigil_string *value);
sigil_string *sigil_string_concat(const sigil_string *const *values, uint64_t count);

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
typedef struct sigil_tuple sigil_tuple;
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

sigil_tuple *sigil_tuple_new(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_tuple *sigil_tuple_copy_frozen(const sigil_tuple *tuple);
uint8_t sigil_tuple_equals(const sigil_tuple *left, const sigil_tuple *right);
uint64_t sigil_tuple_hash(const sigil_tuple *tuple);
void sigil_tuple_retain(sigil_tuple *tuple);
void sigil_tuple_release(sigil_tuple *tuple);
uint64_t sigil_tuple_len(const sigil_tuple *tuple);
uint8_t sigil_tuple_get(const sigil_tuple *tuple, uint64_t index, void *destination);
uint8_t sigil_tuple_freeze(sigil_tuple *tuple);
void *sigil_tuple_iterator_new(sigil_tuple *tuple, const sigil_type_ops *ops);
void *sigil_list_iterator_new(sigil_list *list, const sigil_type_ops *ops);
void *sigil_set_iterator_new(sigil_set *set, const sigil_type_ops *ops);
void *sigil_range_iterator_new(int32_t start, int32_t stop, int32_t step, uint8_t inclusive);
uint8_t sigil_iterator_next(void *value, void *output);
void sigil_iterator_retain(void *value);
void sigil_iterator_release(void *value);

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
sigil_pipeline_error_value *sigil_pipeline_error(void);
void sigil_pipeline_error_set(uint8_t code);
void sigil_pipeline_error_report(void *error);
void *sigil_string_iterator_new(sigil_string *string, const sigil_type_ops *ops);
void *sigil_map_iterator_new(sigil_map *map, const sigil_type_ops *ops, uint64_t key_offset, uint64_t value_offset);
uint8_t sigil_map_iterator_get(const sigil_map *map, uint64_t index, void *destination, uint64_t key_offset,
                               uint64_t value_offset);
void *sigil_take_iterator_new(void *source, const sigil_type_ops *ops, int64_t count);
void *sigil_skip_iterator_new(void *source, const sigil_type_ops *ops, int64_t count);
void *sigil_transform_iterator_new(void *source, const sigil_type_ops *source_ops, const sigil_type_ops *output_ops,
                                    void *callback, void *callback_target, void *environment);
void *sigil_filter_iterator_new(void *source, const sigil_type_ops *ops, void *callback, void *callback_target,
                                void *environment);
void sigil_closure_retain(void *environment);
void sigil_closure_release(void *environment);
void sigil_print_char(uint32_t value);
void sigil_print_string(const sigil_string *value);

#endif
