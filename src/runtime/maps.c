#include "runtime_internal.h"

typedef struct {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    char **keys;
    int32_t *values;
} sigil_map_string_i32;

sigil_map_string_i32 *sigil_map_string_i32_new(const char *const *keys, const int32_t *values, uint64_t length) {
    sigil_map_string_i32 *map = malloc(sizeof(*map));
    if (map == NULL) {
        sigil_abort_oom();
    }
    if (!sigil_allocation_fits(length, sizeof(*map->keys)) || !sigil_allocation_fits(length, sizeof(*map->values))) {
        free(map);
        return NULL;
    }
    map->keys = malloc(length * sizeof(*map->keys));
    map->values = malloc(length * sizeof(*map->values));
    if ((map->keys == NULL || map->values == NULL) && length != 0) {
        sigil_abort_oom();
    }
    map->refcount = 1;
    map->length = length;
    map->capacity = length;
    if (length != 0) {
        memcpy(map->keys, keys, length * sizeof(*map->keys));
        memcpy(map->values, values, length * sizeof(*map->values));
    }
    return map;
}

void sigil_map_string_i32_release(sigil_map_string_i32 *map) {
    if (map != NULL && --map->refcount == 0) {
        free(map->keys);
        free(map->values);
        free(map);
    }
}

void sigil_map_string_i32_retain(sigil_map_string_i32 *map) {
    if (map != NULL) {
        ++map->refcount;
    }
}

int32_t sigil_map_string_i32_get(const sigil_map_string_i32 *map, const char *key, int32_t fallback) {
    if (map == NULL || key == NULL) {
        return fallback;
    }
    for (uint64_t i = 0; i < map->length; ++i) {
        if (strcmp(map->keys[i], key) == 0) {
            return map->values[i];
        }
    }
    return fallback;
}

void sigil_map_string_i32_set(sigil_map_string_i32 *map, const char *key, int32_t value) {
    if (map == NULL || key == NULL) {
        return;
    }
    for (uint64_t i = 0; i < map->length; ++i) {
        if (strcmp(map->keys[i], key) == 0) {
            map->values[i] = value;
            return;
        }
    }
    if (map->length == map->capacity) {
        uint64_t capacity;
        if (!sigil_next_capacity(map->capacity, &capacity) || !sigil_allocation_fits(capacity, sizeof(*map->keys)) ||
            !sigil_allocation_fits(capacity, sizeof(*map->values))) {
            return;
        }
        char **keys = malloc(capacity * sizeof(*keys));
        int32_t *values = malloc(capacity * sizeof(*values));
        if (keys == NULL || values == NULL) {
            sigil_abort_oom();
        }
        memcpy(keys, map->keys, map->length * sizeof(*keys));
        memcpy(values, map->values, map->length * sizeof(*values));
        free(map->keys);
        free(map->values);
        map->keys = keys;
        map->values = values;
        map->capacity = capacity;
    }
    map->keys[map->length] = (char *)key;
    map->values[map->length++] = value;
}

typedef struct {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    int32_t *keys;
    int32_t *values;
} sigil_map_i32_i32;

sigil_map_i32_i32 *sigil_map_i32_i32_new(const int32_t *keys, const int32_t *values, uint64_t length) {
    sigil_map_i32_i32 *map = malloc(sizeof(*map));
    if (map == NULL) {
        sigil_abort_oom();
    }
    if (!sigil_allocation_fits(length, sizeof(*map->keys)) || !sigil_allocation_fits(length, sizeof(*map->values))) {
        free(map);
        return NULL;
    }
    map->keys = malloc(length * sizeof(*map->keys));
    map->values = malloc(length * sizeof(*map->values));
    if ((map->keys == NULL || map->values == NULL) && length != 0) {
        sigil_abort_oom();
    }
    map->refcount = 1;
    map->length = length;
    map->capacity = length;
    if (length != 0) {
        memcpy(map->keys, keys, length * sizeof(*map->keys));
        memcpy(map->values, values, length * sizeof(*map->values));
    }
    return map;
}

void sigil_map_i32_i32_release(sigil_map_i32_i32 *map) {
    if (map != NULL && --map->refcount == 0) {
        free(map->keys);
        free(map->values);
        free(map);
    }
}

void sigil_map_i32_i32_retain(sigil_map_i32_i32 *map) {
    if (map != NULL) {
        ++map->refcount;
    }
}

int32_t sigil_map_i32_i32_get(const sigil_map_i32_i32 *map, int32_t key, int32_t fallback) {
    if (map == NULL) {
        return fallback;
    }
    for (uint64_t i = 0; i < map->length; ++i) {
        if (map->keys[i] == key) {
            return map->values[i];
        }
    }
    return fallback;
}

void sigil_map_i32_i32_set(sigil_map_i32_i32 *map, int32_t key, int32_t value) {
    if (map == NULL) {
        return;
    }
    for (uint64_t i = 0; i < map->length; ++i) {
        if (map->keys[i] == key) {
            map->values[i] = value;
            return;
        }
    }
    if (map->length == map->capacity) {
        uint64_t capacity;
        if (!sigil_next_capacity(map->capacity, &capacity) || !sigil_allocation_fits(capacity, sizeof(*map->keys)) ||
            !sigil_allocation_fits(capacity, sizeof(*map->values))) {
            return;
        }
        int32_t *keys = malloc(capacity * sizeof(*keys));
        int32_t *values = malloc(capacity * sizeof(*values));
        if (keys == NULL || values == NULL) {
            sigil_abort_oom();
        }
        memcpy(keys, map->keys, map->length * sizeof(*keys));
        memcpy(values, map->values, map->length * sizeof(*values));
        free(map->keys);
        free(map->values);
        map->keys = keys;
        map->values = values;
        map->capacity = capacity;
    }
    map->keys[map->length] = key;
    map->values[map->length++] = value;
}

#define SIGIL_DEFINE_MAP(NAME, TYPE) \
    typedef struct { \
        uint64_t refcount; uint64_t length; uint64_t capacity; \
        TYPE *keys; TYPE *values; \
    } sigil_map_##NAME; \
    sigil_map_##NAME *sigil_map_##NAME##_new(const TYPE *keys, const TYPE *values, uint64_t length) { \
    sigil_map_##NAME *map = malloc(sizeof(*map)); \
    if (map == NULL) sigil_abort_oom(); \
    if (!sigil_allocation_fits(length, sizeof(*map->keys)) || !sigil_allocation_fits(length, sizeof(*map->values))) { free(map); return NULL; } \
        map->keys = malloc(length * sizeof(*map->keys)); \
        map->values = malloc(length * sizeof(*map->values)); \
        if ((map->keys == NULL || map->values == NULL) && length != 0) { \
            sigil_abort_oom(); \
        } \
        map->refcount = 1; map->length = length; map->capacity = length; \
        if (length != 0) { \
            memcpy(map->keys, keys, length * sizeof(*map->keys)); \
            memcpy(map->values, values, length * sizeof(*map->values)); \
        } \
        return map; \
    } \
    void sigil_map_##NAME##_retain(sigil_map_##NAME *map) { if (map != NULL) ++map->refcount; } \
    void sigil_map_##NAME##_release(sigil_map_##NAME *map) { \
        if (map != NULL && --map->refcount == 0) { \
            free(map->keys); free(map->values); free(map); \
        } \
    }

SIGIL_DEFINE_MAP(i64_i64, int64_t)
SIGIL_DEFINE_MAP(f64_f64, double)
SIGIL_DEFINE_MAP(bool_bool, uint8_t)

#undef SIGIL_DEFINE_MAP
