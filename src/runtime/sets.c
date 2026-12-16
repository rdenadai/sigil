#include "lists_internal.h"

#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>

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
    void *value = sigil_alloc_payload(1, (size_t)target_ops->size, target_ops->alignment);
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

uint8_t sigil_set_add(sigil_set *set, const void *value) {
    if (set == NULL || value == NULL || set->list->frozen) return SIGIL_MEMBER_FAILED;
    if (sigil_set_contains(set, value)) return SIGIL_MEMBER_UNCHANGED;
    return sigil_set_insert(set, value) ? SIGIL_MEMBER_CHANGED : SIGIL_MEMBER_FAILED;
}

uint8_t sigil_set_discard(sigil_set *set, const void *value) {
    if (set == NULL || value == NULL || set->list->frozen) return SIGIL_MEMBER_FAILED;
    if (!sigil_set_contains(set, value)) return SIGIL_MEMBER_UNCHANGED;
    const sigil_type_ops *ops = &set->list->ops;
    void *removed = sigil_alloc_payload(1, (size_t)ops->size, ops->alignment);
    if (removed == NULL) return SIGIL_MEMBER_FAILED;
    uint8_t done = sigil_set_remove(set, value, removed);
    if (done && ops->release != NULL) ops->release(removed);
    free(removed);
    return done ? SIGIL_MEMBER_CHANGED : SIGIL_MEMBER_FAILED;
}

uint8_t sigil_set_clear(sigil_set *set) {
    if (set == NULL || !sigil_list_clear(set->list)) return 0;
    if (set->index_capacity != 0) memset(set->index, 0, (size_t)set->index_capacity * sizeof(*set->index));
    return 1;
}
