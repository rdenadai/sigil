#include "runtime_internal.h"

#include <stdio.h>
#include <inttypes.h>
#include <stdbool.h>

struct sigil_list {
    uint64_t refcount;
    uint64_t length;
    uint64_t capacity;
    uint64_t mutation_version;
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
    if (ops->retain != NULL && !ops->copy_owns) {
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

static uint64_t sigil_hash_combine(uint64_t hash, uint64_t value) {
    return (hash ^ value) * 1099511628211ULL;
}

static uint8_t sigil_list_compare(const sigil_list *left, const sigil_list *right, uint8_t content) {
    if (left == NULL || right == NULL) return left == right;
    if (left->length != right->length) return 0;
    for (uint64_t i = 0; i < left->length; ++i) {
        sigil_type_ops_equals equals = content && left->ops.content_equals != NULL
            ? left->ops.content_equals
            : left->ops.equals;
        uint8_t same = equals != NULL
            ? equals(sigil_list_at(left, i), sigil_list_at(right, i))
            : memcmp(sigil_list_at(left, i), sigil_list_at(right, i), (size_t)left->ops.size) == 0;
        if (!same) return 0;
    }
    return 1;
}

uint8_t sigil_list_equals(const sigil_list *left, const sigil_list *right) {
    return sigil_list_compare(left, right, 0);
}

uint8_t sigil_list_contains(const sigil_list *list, const void *value) {
    if (list == NULL || value == NULL) return 0;
    for (uint64_t index = 0; index < list->length; ++index) {
        if (sigil_value_equals(&list->ops, sigil_list_at(list, index), value)) return 1;
    }
    return 0;
}

uint8_t sigil_list_content_equals(const sigil_list *left, const sigil_list *right) {
    return sigil_list_compare(left, right, 1);
}

uint64_t sigil_list_hash(const sigil_list *list) {
    if (list == NULL) return 0;
    uint64_t hash = 1469598103934665603ULL;
    for (uint64_t i = 0; i < list->length; ++i) {
        uint64_t value = list->ops.hash == NULL ? 0 : list->ops.hash(sigil_list_at(list, i));
        hash = sigil_hash_combine(hash, value);
    }
    return sigil_hash_combine(hash, list->length);
}

static uint8_t *sigil_payload_alloc(const sigil_type_ops *ops, uint64_t capacity) {
    return sigil_alloc_payload(capacity, (size_t)ops->size, ops->alignment);
}

static uint8_t sigil_list_reserve(sigil_list *list, uint64_t required) {
    if (required <= list->capacity) return 1;
    uint64_t capacity = required;
    uint64_t grown;
    if (sigil_next_capacity(list->capacity, &grown) && grown > required &&
        sigil_allocation_fits(grown, (size_t)list->ops.size)) {
        capacity = grown;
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

sigil_list *sigil_list_copy_frozen(const sigil_list *source) {
    if (source == NULL) return NULL;
    sigil_list *copy = sigil_list_new(&source->ops, source->data, source->length);
    if (copy == NULL || sigil_list_freeze(copy)) return copy;
    sigil_list_release(copy);
    return NULL;
}

sigil_list *sigil_list_tail(const sigil_list *source, uint64_t start) {
    if (source == NULL || start > source->length) abort();
    sigil_list *tail = sigil_list_new(&source->ops, NULL, 0);
    if (tail == NULL) abort();
    uint64_t length = source->length - start;
    if (length == 0) return tail;
    tail->data = sigil_payload_alloc(&tail->ops, length);
    if (tail->data == NULL) {
        sigil_list_release(tail);
        abort();
    }
    tail->capacity = length;
    for (uint64_t i = 0; i < length; ++i) {
        void *destination = sigil_list_at(tail, i);
        memcpy(destination, sigil_list_at(source, start + i), (size_t)tail->ops.size);
        if (tail->ops.retain != NULL) tail->ops.retain(destination);
        tail->length = i + 1;
    }
    return tail;
}

sigil_tuple *sigil_tuple_tail(const sigil_tuple *tuple) {
    const sigil_list *source = (const sigil_list *)tuple;
    if (source == NULL || source->length <= 1) return NULL;
    sigil_list *tail = sigil_list_new(&source->ops, sigil_list_at(source, 1), source->length - 1);
    if (tail == NULL) abort();
    if (!sigil_list_freeze(tail)) {
        sigil_list_release(tail);
        abort();
    }
    return (sigil_tuple *)tail;
}

static sigil_list *sigil_list_retype_impl(const sigil_list *source, const sigil_type_ops *target_ops,
                                          void (*convert)(const void *source, void *target), bool preserve_frozen) {
    if (source == NULL || target_ops == NULL || convert == NULL) abort();
    sigil_list *result = sigil_list_new(target_ops, NULL, 0);
    if (result == NULL) sigil_abort_oom();
    if (source->length != 0) {
        result->data = sigil_payload_alloc(target_ops, source->length);
        if (result->data == NULL) {
            sigil_list_release(result);
            sigil_abort_oom();
        }
        result->capacity = source->length;
        for (uint64_t index = 0; index < source->length; ++index) {
            convert(sigil_list_at(source, index), sigil_list_at(result, index));
            result->length = index + 1;
        }
    }
    if ((!preserve_frozen || source->frozen) && !sigil_list_freeze(result)) {
        sigil_list_release(result);
        abort();
    }
    return result;
}

sigil_list *sigil_list_retype(const sigil_list *source, const sigil_type_ops *target_ops,
                              void (*convert)(const void *source, void *target)) {
    return sigil_list_retype_impl(source, target_ops, convert, false);
}

sigil_list *sigil_list_retype_preserving(const sigil_list *source, const sigil_type_ops *target_ops,
                                         void (*convert)(const void *source, void *target)) {
    return sigil_list_retype_impl(source, target_ops, convert, true);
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

uint64_t sigil_list_version(const sigil_list *list) {
    return list == NULL ? 0 : list->mutation_version;
}

void sigil_print_i32_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_i32_values(list->data, list->length);
}

void sigil_print_byte_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_byte_values(list->data, list->length);
}

void sigil_print_char_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_char_values(list->data, list->length);
}

void sigil_print_string_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_string_values(list->data, list->length);
}

void sigil_print_i64_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_i64_values(list->data, list->length);
}

void sigil_print_f64_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_f64_values(list->data, list->length);
}

void sigil_print_f32_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_f32_values(list->data, list->length);
}

void sigil_print_bool_list(const sigil_list *list) {
    if (list == NULL) {
        puts("[]");
        return;
    }
    sigil_print_bool_values(list->data, list->length);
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
    ++list->mutation_version;
    return 1;
}

uint8_t sigil_list_append(sigil_list *list, const void *value) {
    if (list == NULL || value == NULL || list->frozen || list->length == UINT64_MAX) {
        return 0;
    }
    uint8_t *temporary = sigil_alloc_payload(1, (size_t)list->ops.size, list->ops.alignment);
    if (temporary == NULL) return 0;
    sigil_value_copy(&list->ops, temporary, value);
    if (!sigil_list_reserve(list, list->length + 1)) {
        sigil_value_release(&list->ops, temporary);
        free(temporary);
        return 0;
    }
    memcpy(sigil_list_at(list, list->length), temporary, (size_t)list->ops.size);
    free(temporary);
    ++list->length;
    ++list->mutation_version;
    return 1;
}

uint8_t sigil_list_extend(sigil_list *list, const sigil_list *source) {
    if (list == NULL || source == NULL || list == source) return 0;
    if (list->ops.size != source->ops.size || list->ops.alignment != source->ops.alignment) return 0;
    if (source->length == 0) return 1;
    if (list->frozen || source->length > UINT64_MAX - list->length) return 0;
    if (!sigil_list_reserve(list, list->length + source->length)) return 0;
    for (uint64_t i = 0; i < source->length; ++i) {
        sigil_value_copy(&list->ops, sigil_list_at(list, list->length), sigil_list_at(source, i));
        ++list->length;
        ++list->mutation_version;
    }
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
    uint64_t *index;
    uint64_t index_capacity;
};

static uint64_t sigil_set_slot(const sigil_set *set, const void *value, uint8_t *found) {
    if (set->index_capacity == 0 || set->list->ops.hash == NULL) {
        *found = 0;
        return 0;
    }
    uint64_t slot = set->list->ops.hash(value) & (set->index_capacity - 1);
    for (uint64_t probes = 0; probes < set->index_capacity; ++probes) {
        uint64_t entry = set->index[slot];
        if (entry == 0) {
            *found = 0;
            return slot;
        }
        if (sigil_value_equals(&set->list->ops, sigil_list_at(set->list, entry - 1), value)) {
            *found = 1;
            return slot;
        }
        slot = (slot + 1) & (set->index_capacity - 1);
    }
    *found = 0;
    return 0;
}

static uint8_t sigil_set_rebuild_index(sigil_set *set, uint64_t capacity) {
    uint64_t *index = calloc((size_t)capacity, sizeof(*index));
    if (index == NULL) return 0;
    uint64_t old_capacity = set->index_capacity;
    uint64_t *old_index = set->index;
    set->index = index;
    set->index_capacity = capacity;
    for (uint64_t i = 0; i < set->list->length; ++i) {
        uint8_t found;
        uint64_t slot = sigil_set_slot(set, sigil_list_at(set->list, i), &found);
        if (found) {
            free(index); set->index = old_index; set->index_capacity = old_capacity; return 0;
        }
        index[slot] = i + 1;
    }
    free(old_index);
    return 1;
}

sigil_set *sigil_set_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    if (ops == NULL || ops->hash == NULL || (length != 0 && values == NULL)) return NULL;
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

sigil_set *sigil_set_copy_frozen(const sigil_set *source) {
    if (source == NULL || source->list == NULL) return NULL;
    sigil_set *copy = sigil_set_new(&source->list->ops, source->list->data, source->list->length);
    if (copy == NULL || sigil_set_freeze(copy)) return copy;
    sigil_set_release(copy);
    return NULL;
}

static sigil_set *sigil_set_retype_impl(const sigil_set *source, const sigil_type_ops *target_ops,
                                        void (*convert)(const void *source, void *target), bool preserve_frozen) {
    if (source == NULL || target_ops == NULL || convert == NULL) abort();
    sigil_set *result = sigil_set_new(target_ops, NULL, 0);
    if (result == NULL) sigil_abort_oom();
    void *value = sigil_payload_alloc(target_ops, 1);
    if (value == NULL) {
        sigil_set_release(result);
        sigil_abort_oom();
    }
    for (uint64_t index = 0; index < source->list->length; ++index) {
        convert(sigil_list_at(source->list, index), value);
        if (!sigil_set_insert(result, value) && !sigil_set_contains(result, value)) {
            if (target_ops->release != NULL) target_ops->release(value);
            free(value);
            sigil_set_release(result);
            sigil_abort_oom();
        }
        if (target_ops->release != NULL) target_ops->release(value);
    }
    free(value);
    if ((!preserve_frozen || source->list->frozen) && !sigil_set_freeze(result)) {
        sigil_set_release(result);
        abort();
    }
    return result;
}

sigil_set *sigil_set_retype(const sigil_set *source, const sigil_type_ops *target_ops,
                            void (*convert)(const void *, void *)) {
    return sigil_set_retype_impl(source, target_ops, convert, false);
}

sigil_set *sigil_set_retype_preserving(const sigil_set *source, const sigil_type_ops *target_ops,
                                       void (*convert)(const void *, void *)) {
    return sigil_set_retype_impl(source, target_ops, convert, true);
}

void sigil_set_retain(sigil_set *set) { if (set != NULL) ++set->refcount; }
void sigil_set_release(sigil_set *set) {
    if (set != NULL && --set->refcount == 0) {
        sigil_list_release(set->list);
        free(set->index);
        free(set);
    }
}
uint64_t sigil_set_len(const sigil_set *set) { return set == NULL ? 0 : sigil_list_len(set->list); }
uint64_t sigil_set_version(const sigil_set *set) { return set == NULL ? 0 : sigil_list_version(set->list); }

void sigil_print_i32_set(const sigil_set *set) {
    if (set == NULL) {
        puts("{}");
        return;
    }
    putchar('{');
    for (uint64_t index = 0; index < set->list->length; ++index) {
        if (index != 0) printf(", ");
        printf("%" PRId32, *(int32_t *)sigil_list_at(set->list, index));
    }
    puts("}");
}

void sigil_print_f64_set(const sigil_set *set) {
    if (set == NULL) {
        puts("{}");
        return;
    }
    putchar('{');
    for (uint64_t index = 0; index < set->list->length; ++index) {
        if (index != 0) printf(", ");
        printf("%g", *(double *)sigil_list_at(set->list, index));
    }
    puts("}");
}

void sigil_print_i64_set(const sigil_set *set) {
    if (set == NULL) {
        puts("{}");
        return;
    }
    putchar('{');
    for (uint64_t index = 0; index < set->list->length; ++index) {
        if (index != 0) printf(", ");
        printf("%" PRId64, *(int64_t *)sigil_list_at(set->list, index));
    }
    puts("}");
}

void sigil_print_bool_set(const sigil_set *set) {
    if (set == NULL) {
        puts("{}");
        return;
    }
    putchar('{');
    for (uint64_t index = 0; index < set->list->length; ++index) {
        if (index != 0) printf(", ");
        printf("%s", *(uint8_t *)sigil_list_at(set->list, index) ? "true" : "false");
    }
    puts("}");
}

void sigil_print_string_set(const sigil_set *set) {
    if (set == NULL) {
        puts("{}");
        return;
    }
    putchar('{');
    for (uint64_t index = 0; index < set->list->length; ++index) {
        if (index != 0) printf(", ");
        sigil_string *value = *(sigil_string **)sigil_list_at(set->list, index);
        sigil_print_string_value(value);
    }
    puts("}");
}

uint8_t sigil_set_get(const sigil_set *set, uint64_t index, void *destination) {
    return set == NULL ? 0 : sigil_list_get(set->list, index, destination);
}

uint8_t sigil_set_contains(const sigil_set *set, const void *value) {
    if (set == NULL || value == NULL) return 0;
    uint8_t found;
    sigil_set_slot(set, value, &found);
    return found;
}

uint8_t sigil_set_remove(sigil_set *set, const void *value, void *destination) {
    if (set == NULL || value == NULL || destination == NULL || set->list->frozen) return 0;
    uint8_t found;
    uint64_t slot = sigil_set_slot(set, value, &found);
    if (!found) return 0;
    uint64_t index = set->index[slot] - 1;
    if (!sigil_list_pop(set->list, index, destination)) return 0;
    if (!sigil_set_rebuild_index(set, set->index_capacity)) sigil_abort_oom();
    return 1;
}

uint8_t sigil_set_insert(sigil_set *set, const void *value) {
    if (set == NULL || value == NULL || set->list->frozen || sigil_set_contains(set, value)) return 0;
    if (set->index_capacity == 0) {
        if (!sigil_set_rebuild_index(set, 8)) return 0;
    } else if ((set->list->length + 1) * 10 >= set->index_capacity * 7) {
        if (!sigil_set_rebuild_index(set, set->index_capacity * 2)) return 0;
    }
    uint64_t index = set->list->length;
    if (!sigil_list_append(set->list, value)) return 0;
    uint8_t found;
    uint64_t slot = sigil_set_slot(set, value, &found);
    if (found) return 0;
    set->index[slot] = index + 1;
    return 1;
}

uint8_t sigil_set_freeze(sigil_set *set) { return set != NULL && sigil_list_freeze(set->list); }

uint8_t sigil_set_equals(const sigil_set *left, const sigil_set *right) {
    if (left == NULL || right == NULL) return left == right;
    if (sigil_set_len(left) != sigil_set_len(right)) return 0;
    for (uint64_t i = 0; i < left->list->length; ++i) {
        if (!sigil_set_contains(right, sigil_list_at(left->list, i))) return 0;
    }
    return 1;
}

uint8_t sigil_set_content_equals(const sigil_set *left, const sigil_set *right) {
    if (left == NULL || right == NULL) return left == right;
    if (sigil_set_len(left) != sigil_set_len(right)) return 0;
    for (uint64_t i = 0; i < left->list->length; ++i) {
        const void *value = sigil_list_at(left->list, i);
        uint8_t found;
        uint64_t slot = sigil_set_slot(right, value, &found);
        if (!found) return 0;
        const void *right_value = sigil_list_at(right->list, right->index[slot] - 1);
        sigil_type_ops_equals equals = left->list->ops.content_equals != NULL
            ? left->list->ops.content_equals
            : left->list->ops.equals;
        if (equals != NULL ? !equals(value, right_value)
                           : memcmp(value, right_value, (size_t)left->list->ops.size) != 0) return 0;
    }
    return 1;
}

uint64_t sigil_set_hash(const sigil_set *set) {
    if (set == NULL || set->list == NULL) return 0;
    uint64_t hash = 0;
    for (uint64_t i = 0; i < set->list->length; ++i) {
        uint64_t value = set->list->ops.hash == NULL ? 0 : set->list->ops.hash(sigil_list_at(set->list, i));
        hash += value ^ (value >> 29);
    }
    return hash ^ set->list->length;
}
