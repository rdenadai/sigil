#include "runtime_internal.h"

struct sigil_list {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    uint8_t frozen;
    sigil_type_ops ops;
    uint8_t *data;
};

static uint8_t *sigil_list_at(const sigil_list *list, uint64_t index) {
    return list->data + index * list->ops.size;
}

static void sigil_value_copy(const sigil_type_ops *ops, void *destination, const void *source) {
    if (ops->copy != NULL) {
        ops->copy(destination, source);
    } else {
        memcpy(destination, source, (size_t)ops->size);
    }
    if (ops->retain != NULL) {
        ops->retain(destination);
    }
}

static void sigil_value_release(const sigil_type_ops *ops, void *value) {
    if (ops->release != NULL) {
        ops->release(value);
    }
}

static uint8_t sigil_value_equals(const sigil_type_ops *ops, const void *left, const void *right) {
    return ops->equals != NULL ? ops->equals(left, right) : memcmp(left, right, (size_t)ops->size) == 0;
}

static uint8_t sigil_values_freeze(const sigil_type_ops *ops, void *value) {
    return ops->freeze == NULL || ops->freeze(value);
}

static uint8_t *sigil_payload_alloc(const sigil_type_ops *ops, uint64_t capacity) {
    return sigil_alloc_payload(capacity, (size_t)ops->size, ops->alignment);
}

static uint8_t sigil_list_grow(sigil_list *list) {
    uint64_t capacity;
    if (!sigil_next_capacity(list->capacity, &capacity) || !sigil_allocation_fits(capacity, (size_t)list->ops.size)) {
        return 0;
    }
    uint8_t *data = sigil_payload_alloc(&list->ops, capacity);
    if (data == NULL) {
        return 0;
    }
    if (list->length != 0) {
        memcpy(data, list->data, (size_t)(list->length * list->ops.size));
    }
    free(list->data);
    list->data = data;
    list->capacity = capacity;
    return 1;
}

sigil_list *sigil_list_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    if (ops == NULL || ops->size == 0 || ops->alignment == 0 || (length != 0 && values == NULL)) {
        return NULL;
    }
    sigil_list *list = calloc(1, sizeof(*list));
    if (list == NULL) {
        return NULL;
    }
    list->ops = *ops;
    list->refcount = 1;
    if (length != 0) {
        list->data = sigil_payload_alloc(ops, length);
        if (list->data == NULL) {
            free(list);
            return NULL;
        }
        list->capacity = length;
        for (uint64_t i = 0; i < length; ++i) {
            sigil_value_copy(ops, sigil_list_at(list, i), (const uint8_t *)values + i * ops->size);
            list->length = i + 1;
        }
    }
    return list;
}

void sigil_list_retain(sigil_list *list) {
    if (list != NULL) {
        ++list->refcount;
    }
}

void sigil_list_release(sigil_list *list) {
    if (list == NULL || --list->refcount != 0) {
        return;
    }
    for (uint64_t i = 0; i < list->length; ++i) {
        sigil_value_release(&list->ops, sigil_list_at(list, i));
    }
    free(list->data);
    free(list);
}

uint64_t sigil_list_len(const sigil_list *list) {
    return list == NULL ? 0 : list->length;
}

uint8_t sigil_list_get(const sigil_list *list, uint64_t index, void *destination) {
    if (list == NULL || destination == NULL || index >= list->length) {
        return 0;
    }
    sigil_value_copy(&list->ops, destination, sigil_list_at(list, index));
    return 1;
}

uint8_t sigil_list_pop(sigil_list *list, uint64_t index, void *destination) {
    if (list == NULL || destination == NULL || list->frozen || index >= list->length) return 0;
    uint8_t *removed = sigil_list_at(list, index);
    memcpy(destination, removed, (size_t)list->ops.size);
    if (index + 1 < list->length) {
        memmove(removed, sigil_list_at(list, index + 1), (size_t)((list->length - index - 1) * list->ops.size));
    }
    --list->length;
    return 1;
}

uint8_t sigil_list_append(sigil_list *list, const void *value) {
    if (list == NULL || value == NULL || list->frozen) {
        return 0;
    }
    uint8_t *temporary = sigil_alloc_payload(1, (size_t)list->ops.size, list->ops.alignment);
    if (temporary == NULL) return 0;
    sigil_value_copy(&list->ops, temporary, value);
    if (list->length == list->capacity && !sigil_list_grow(list)) {
        sigil_value_release(&list->ops, temporary);
        free(temporary);
        return 0;
    }
    memcpy(sigil_list_at(list, list->length), temporary, (size_t)list->ops.size);
    free(temporary);
    ++list->length;
    return 1;
}

uint8_t sigil_list_freeze(sigil_list *list) {
    if (list == NULL || list->frozen) {
        return list != NULL;
    }
    for (uint64_t i = 0; i < list->length; ++i) {
        if (!sigil_values_freeze(&list->ops, sigil_list_at(list, i))) {
            return 0;
        }
    }
    list->frozen = 1;
    return 1;
}

struct sigil_set {
    uint64_t refcount;
    sigil_list *list;
};

sigil_set *sigil_set_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    if (ops == NULL || (length != 0 && values == NULL)) return NULL;
    sigil_set *set = calloc(1, sizeof(*set));
    if (set == NULL) {
        return NULL;
    }
    set->refcount = 1;
    set->list = sigil_list_new(ops, NULL, 0);
    if (set->list == NULL) {
        free(set);
        return NULL;
    }
    for (uint64_t i = 0; i < length; ++i) {
        const uint8_t *value = (const uint8_t *)values + i * ops->size;
        if (!sigil_set_contains(set, value) && !sigil_set_insert(set, value)) {
            sigil_set_release(set);
            return NULL;
        }
    }
    return set;
}

void sigil_set_retain(sigil_set *set) { if (set != NULL) ++set->refcount; }
void sigil_set_release(sigil_set *set) {
    if (set != NULL && --set->refcount == 0) {
        sigil_list_release(set->list);
        free(set);
    }
}
uint64_t sigil_set_len(const sigil_set *set) { return set == NULL ? 0 : sigil_list_len(set->list); }

uint8_t sigil_set_get(const sigil_set *set, uint64_t index, void *destination) {
    return set == NULL ? 0 : sigil_list_get(set->list, index, destination);
}

uint8_t sigil_set_contains(const sigil_set *set, const void *value) {
    if (set == NULL || value == NULL) return 0;
    for (uint64_t i = 0; i < set->list->length; ++i) {
        if (sigil_value_equals(&set->list->ops, sigil_list_at(set->list, i), value)) return 1;
    }
    return 0;
}

uint8_t sigil_set_remove(sigil_set *set, const void *value, void *destination) {
    if (set == NULL || value == NULL || destination == NULL || set->list->frozen) return 0;
    for (uint64_t i = 0; i < set->list->length; ++i) {
        if (sigil_value_equals(&set->list->ops, sigil_list_at(set->list, i), value)) {
            return sigil_list_pop(set->list, i, destination);
        }
    }
    return 0;
}

uint8_t sigil_set_insert(sigil_set *set, const void *value) {
    if (set == NULL || value == NULL || set->list->frozen || sigil_set_contains(set, value)) return 0;
    return sigil_list_append(set->list, value);
}

uint8_t sigil_set_freeze(sigil_set *set) { return set != NULL && sigil_list_freeze(set->list); }
