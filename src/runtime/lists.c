#include "runtime_internal.h"

typedef struct {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    int32_t *data;
} sigil_list_i32;

sigil_list_i32 *sigil_list_i32_new(const int32_t *values, uint64_t length) {
    sigil_list_i32 *list = malloc(sizeof(*list));
    if (list == NULL) {
        sigil_abort_oom();
    }
    if (!sigil_allocation_fits(length, sizeof(*list->data))) {
        free(list);
        return NULL;
    }
    list->data = malloc(length * sizeof(*list->data));
    if (list->data == NULL && length != 0) {
        sigil_abort_oom();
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
        uint64_t capacity;
        if (!sigil_next_capacity(list->capacity, &capacity) || !sigil_allocation_fits(capacity, sizeof(*list->data))) {
            return;
        }
        int32_t *data = realloc(list->data, capacity * sizeof(*data));
        if (data == NULL) {
            sigil_abort_oom();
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
        sigil_abort_oom();
    }
    if (!sigil_allocation_fits(length, sizeof(*list->data))) {
        free(list);
        return NULL;
    }
    list->data = malloc(length * sizeof(*list->data));
    if (list->data == NULL && length != 0) {
        sigil_abort_oom();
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
        uint64_t capacity;
        if (!sigil_next_capacity(list->capacity, &capacity) || !sigil_allocation_fits(capacity, sizeof(*list->data))) {
            return;
        }
        float *data = realloc(list->data, capacity * sizeof(*data));
        if (data == NULL) {
            sigil_abort_oom();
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
    if (list == NULL) sigil_abort_oom(); \
    if (!sigil_allocation_fits(length, sizeof(*list->data))) { free(list); return NULL; } \
    list->data = malloc(length * sizeof(*list->data)); \
    if (list->data == NULL && length != 0) { sigil_abort_oom(); } \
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
            uint64_t capacity; \
            if (!sigil_next_capacity(list->capacity, &capacity) || !sigil_allocation_fits(capacity, sizeof(*list->data))) return; \
            TYPE *data = realloc(list->data, capacity * sizeof(*data)); \
            if (data == NULL) sigil_abort_oom(); \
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
        sigil_abort_oom();
    }
    for (uint64_t i = 0; i < length; ++i) {
        uint64_t j = 0;
        while (j < set->length && set->data[j] != values[i]) {
            ++j;
        }
        if (j == set->length) {
            if (set->length == SIZE_MAX || !sigil_allocation_fits(set->length + 1, sizeof(*set->data))) {
                sigil_list_i32_release(set);
                return NULL;
            }
            int32_t *data = realloc(set->data, (set->length + 1) * sizeof(*set->data));
            if (data == NULL) {
                sigil_abort_oom();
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

void sigil_set_i32_retain(sigil_set_i32 *set) {
    sigil_list_i32_retain(set);
}

#define SIGIL_DEFINE_SET(NAME, TYPE) \
    typedef sigil_list_##NAME sigil_set_##NAME; \
    sigil_set_##NAME *sigil_set_##NAME##_new(const TYPE *values, uint64_t length) { \
        sigil_set_##NAME *set = sigil_list_##NAME##_new(NULL, 0); \
        if (set == NULL) sigil_abort_oom(); \
        for (uint64_t i = 0; i < length; ++i) { \
            uint64_t j = 0; \
            while (j < set->length && set->data[j] != values[i]) ++j; \
            if (j == set->length) sigil_list_##NAME##_append(set, values[i]); \
        } \
        return set; \
    } \
    void sigil_set_##NAME##_retain(sigil_set_##NAME *set) { sigil_list_##NAME##_retain(set); } \
    void sigil_set_##NAME##_release(sigil_set_##NAME *set) { sigil_list_##NAME##_release(set); }

SIGIL_DEFINE_SET(f64, double)
SIGIL_DEFINE_SET(bool, uint8_t)

#undef SIGIL_DEFINE_SET
