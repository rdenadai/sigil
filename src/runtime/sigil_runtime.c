#include <stdint.h>
#include <stdlib.h>
#include <string.h>

void sigil_class_retain(void *object) {
    if (object != NULL) {
        ++((uint64_t *)object)[0];
    }
}

void sigil_class_release(void *object) {
    if (object != NULL && --((uint64_t *)object)[0] == 0) {
        free(object);
    }
}

void sigil_closure_release(void *environment) {
    free(environment);
}

typedef struct {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    int32_t *data;
} sigil_list_i32;

sigil_list_i32 *sigil_list_i32_new(const int32_t *values, uint64_t length) {
    sigil_list_i32 *list = malloc(sizeof(*list));
    if (list == NULL) {
        return NULL;
    }
    list->data = malloc(length * sizeof(*list->data));
    if (list->data == NULL && length != 0) {
        free(list);
        return NULL;
    }
    if (length != 0) {
        memcpy(list->data, values, length * sizeof(*list->data));
    }
    list->refcount = 1;
    list->length = length;
    list->capacity = length;
    return list;
}

void sigil_list_i32_retain(sigil_list_i32 *list) {
    if (list != NULL) {
        ++list->refcount;
    }
}

void sigil_list_i32_append(sigil_list_i32 *list, int32_t value) {
    if (list == NULL) {
        return;
    }
    if (list->length == list->capacity) {
        uint64_t capacity = list->capacity == 0 ? 4 : list->capacity * 2;
        int32_t *data = realloc(list->data, capacity * sizeof(*data));
        if (data == NULL) {
            return;
        }
        list->data = data;
        list->capacity = capacity;
    }
    list->data[list->length++] = value;
}

uint64_t sigil_list_i32_len(const sigil_list_i32 *list) {
    return list == NULL ? 0 : list->length;
}

int32_t sigil_list_i32_get(const sigil_list_i32 *list, uint64_t index) {
    if (list == NULL || index >= list->length) {
        abort();
    }
    return list->data[index];
}

typedef struct {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    float *data;
} sigil_list_f32;

sigil_list_f32 *sigil_list_f32_new(const float *values, uint64_t length) {
    sigil_list_f32 *list = malloc(sizeof(*list));
    if (list == NULL) {
        return NULL;
    }
    list->data = malloc(length * sizeof(*list->data));
    if (list->data == NULL && length != 0) {
        free(list);
        return NULL;
    }
    if (length != 0) {
        memcpy(list->data, values, length * sizeof(*list->data));
    }
    list->refcount = 1;
    list->length = length;
    list->capacity = length;
    return list;
}

void sigil_list_f32_retain(sigil_list_f32 *list) {
    if (list != NULL) {
        ++list->refcount;
    }
}

void sigil_list_f32_release(sigil_list_f32 *list) {
    if (list != NULL && --list->refcount == 0) {
        free(list->data);
        free(list);
    }
}

void sigil_list_f32_append(sigil_list_f32 *list, float value) {
    if (list == NULL) {
        return;
    }
    if (list->length == list->capacity) {
        uint64_t capacity = list->capacity == 0 ? 4 : list->capacity * 2;
        float *data = realloc(list->data, capacity * sizeof(*data));
        if (data == NULL) {
            return;
        }
        list->data = data;
        list->capacity = capacity;
    }
    list->data[list->length++] = value;
}

uint64_t sigil_list_f32_len(const sigil_list_f32 *list) {
    return list == NULL ? 0 : list->length;
}

float sigil_list_f32_get(const sigil_list_f32 *list, uint64_t index) {
    if (list == NULL || index >= list->length) {
        abort();
    }
    return list->data[index];
}

void sigil_list_i32_release(sigil_list_i32 *list) {
    if (list != NULL && --list->refcount == 0) {
        free(list->data);
        free(list);
    }
}

#define SIGIL_DEFINE_LIST(NAME, TYPE) \
    typedef struct { \
        uint64_t refcount; \
        uint64_t length; \
        uint64_t capacity; \
        TYPE *data; \
    } sigil_list_##NAME; \
    sigil_list_##NAME *sigil_list_##NAME##_new(const TYPE *values, uint64_t length) { \
        sigil_list_##NAME *list = malloc(sizeof(*list)); \
        if (list == NULL) return NULL; \
        list->data = malloc(length * sizeof(*list->data)); \
        if (list->data == NULL && length != 0) { free(list); return NULL; } \
        if (length != 0) memcpy(list->data, values, length * sizeof(*list->data)); \
        list->refcount = 1; list->length = length; list->capacity = length; \
        return list; \
    } \
    void sigil_list_##NAME##_retain(sigil_list_##NAME *list) { \
        if (list != NULL) ++list->refcount; \
    } \
    void sigil_list_##NAME##_release(sigil_list_##NAME *list) { \
        if (list != NULL && --list->refcount == 0) { free(list->data); free(list); } \
    } \
    void sigil_list_##NAME##_append(sigil_list_##NAME *list, TYPE value) { \
        if (list == NULL) return; \
        if (list->length == list->capacity) { \
            uint64_t capacity = list->capacity == 0 ? 4 : list->capacity * 2; \
            TYPE *data = realloc(list->data, capacity * sizeof(*data)); \
            if (data == NULL) return; \
            list->data = data; list->capacity = capacity; \
        } \
        list->data[list->length++] = value; \
    } \
    uint64_t sigil_list_##NAME##_len(const sigil_list_##NAME *list) { \
        return list == NULL ? 0 : list->length; \
    } \
    TYPE sigil_list_##NAME##_get(const sigil_list_##NAME *list, uint64_t index) { \
        if (list == NULL || index >= list->length) abort(); \
        return list->data[index]; \
    }

SIGIL_DEFINE_LIST(i64, int64_t)
SIGIL_DEFINE_LIST(f64, double)
SIGIL_DEFINE_LIST(bool, uint8_t)

#undef SIGIL_DEFINE_LIST

typedef sigil_list_i32 sigil_set_i32;

sigil_set_i32 *sigil_set_i32_new(const int32_t *values, uint64_t length) {
    sigil_set_i32 *set = sigil_list_i32_new(NULL, 0);
    if (set == NULL) {
        return NULL;
    }
    for (uint64_t i = 0; i < length; ++i) {
        uint64_t j = 0;
        while (j < set->length && set->data[j] != values[i]) {
            ++j;
        }
        if (j == set->length) {
            int32_t *data = realloc(set->data, (set->length + 1) * sizeof(*set->data));
            if (data == NULL) {
                sigil_list_i32_release(set);
                return NULL;
            }
            set->data = data;
            set->data[set->length++] = values[i];
            set->capacity = set->length;
        }
    }
    return set;
}

void sigil_set_i32_release(sigil_set_i32 *set) {
    sigil_list_i32_release(set);
}

#define SIGIL_DEFINE_SET(NAME, TYPE) \
    typedef sigil_list_##NAME sigil_set_##NAME; \
    sigil_set_##NAME *sigil_set_##NAME##_new(const TYPE *values, uint64_t length) { \
        sigil_set_##NAME *set = sigil_list_##NAME##_new(NULL, 0); \
        if (set == NULL) return NULL; \
        for (uint64_t i = 0; i < length; ++i) { \
            uint64_t j = 0; \
            while (j < set->length && set->data[j] != values[i]) ++j; \
            if (j == set->length) sigil_list_##NAME##_append(set, values[i]); \
        } \
        return set; \
    } \
    void sigil_set_##NAME##_release(sigil_set_##NAME *set) { sigil_list_##NAME##_release(set); }

SIGIL_DEFINE_SET(f64, double)
SIGIL_DEFINE_SET(bool, uint8_t)

#undef SIGIL_DEFINE_SET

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
        return NULL;
    }
    map->keys = malloc(length * sizeof(*map->keys));
    map->values = malloc(length * sizeof(*map->values));
    if ((map->keys == NULL || map->values == NULL) && length != 0) {
        free(map->keys);
        free(map->values);
        free(map);
        return NULL;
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
        uint64_t capacity = map->capacity == 0 ? 4 : map->capacity * 2;
        char **keys = malloc(capacity * sizeof(*keys));
        int32_t *values = malloc(capacity * sizeof(*values));
        if (keys == NULL || values == NULL) {
            free(keys);
            free(values);
            return;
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
        return NULL;
    }
    map->keys = malloc(length * sizeof(*map->keys));
    map->values = malloc(length * sizeof(*map->values));
    if ((map->keys == NULL || map->values == NULL) && length != 0) {
        free(map->keys);
        free(map->values);
        free(map);
        return NULL;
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
        uint64_t capacity = map->capacity == 0 ? 4 : map->capacity * 2;
        int32_t *keys = malloc(capacity * sizeof(*keys));
        int32_t *values = malloc(capacity * sizeof(*values));
        if (keys == NULL || values == NULL) {
            free(keys);
            free(values);
            return;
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
        if (map == NULL) return NULL; \
        map->keys = malloc(length * sizeof(*map->keys)); \
        map->values = malloc(length * sizeof(*map->values)); \
        if ((map->keys == NULL || map->values == NULL) && length != 0) { \
            free(map->keys); free(map->values); free(map); return NULL; \
        } \
        map->refcount = 1; map->length = length; map->capacity = length; \
        if (length != 0) { \
            memcpy(map->keys, keys, length * sizeof(*map->keys)); \
            memcpy(map->values, values, length * sizeof(*map->values)); \
        } \
        return map; \
    } \
    void sigil_map_##NAME##_release(sigil_map_##NAME *map) { \
        if (map != NULL && --map->refcount == 0) { \
            free(map->keys); free(map->values); free(map); \
        } \
    }

SIGIL_DEFINE_MAP(i64_i64, int64_t)
SIGIL_DEFINE_MAP(f64_f64, double)
SIGIL_DEFINE_MAP(bool_bool, uint8_t)

#undef SIGIL_DEFINE_MAP
