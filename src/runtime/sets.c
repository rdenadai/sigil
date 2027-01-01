#include "hash_index.h"
#include "containers_internal.h"

#include <stdbool.h>

/* See sigil_list_hold. A change to the set itself ends the hold first, and drops its reference last. */
static void sigil_set_hold(const sigil_set *set) {
    ++((sigil_set *)set)->refcount;
    ++set->list->held;
}

static void sigil_set_drop(const sigil_set *set) {
    --set->list->held;
    sigil_set_release((sigil_set *)set);
}

void sigil_set_close(const sigil_set *source) {
    sigil_set *set = (sigil_set *)source;
    sigil_list *list = set->list;
    list->length = sigil_holes_close(&set->holes, list->length, set->index, set->index_capacity, list->data,
                                     list->ops.size, NULL, 0);
}

static uint64_t sigil_set_slot(const sigil_set *set, uint64_t hash, const void *value, uint8_t *found) {
    *found = 0;
    if (set->index_capacity == 0) return 0;
    uint64_t slot = sigil_hash_slot(hash, set->index_capacity);
    const sigil_type_ops *ops = &set->list->ops;
    sigil_entry_copy copy = {.large = NULL};
    for (uint64_t entry; (entry = set->index[slot]) != 0; slot = (slot + 1) & (set->index_capacity - 1)) {
        const void *stored = sigil_entry_keep(&copy, &set->holes, ops, sigil_list_at(set->list, entry - 1));
        if (sigil_value_equals(ops, stored, value)) {
            *found = 1;
            break;
        }
    }
    free(copy.large);
    return slot;
}

/* Add a value and return what happened, as SIGIL_MEMBER_*. */
static uint8_t sigil_set_put(sigil_set *set, const void *value) {
    if (set == NULL || value == NULL || sigil_refuse_change(set->list->frozen, set->list->held, "set")) {
        return SIGIL_MEMBER_FAILED;
    }
    sigil_list *list = set->list;
    uint8_t done = SIGIL_MEMBER_UNCHANGED;
    uint8_t found;
    sigil_set_hold(set);
    uint64_t hash = sigil_index_hash(&list->ops, value);
    uint64_t slot = sigil_set_slot(set, hash, value, &found);
    if (!found) {
        uint64_t capacity = sigil_hash_index_capacity(set->index_capacity, sigil_set_len(set));
        uint8_t full = list->length == list->capacity && set->holes.count > list->length / 4;
        if (full || capacity != set->index_capacity) sigil_set_close(set);
        uint64_t *index = set->index;
        if (capacity != set->index_capacity) {
            index = sigil_hash_index_new(capacity, list->data, list->length, &list->ops);
            slot = index == NULL ? 0 : sigil_hash_index_free(index, capacity, hash);
        }
        --list->held;
        done = index != NULL && sigil_list_append(list, value) ? SIGIL_MEMBER_CHANGED : SIGIL_MEMBER_FAILED;
        ++list->held;
        if (index != set->index) {
            free(done == SIGIL_MEMBER_CHANGED ? set->index : index);
            if (done == SIGIL_MEMBER_CHANGED) {
                set->index = index;
                set->index_capacity = capacity;
            }
        }
        if (done == SIGIL_MEMBER_CHANGED) set->index[slot] = list->length;
    }
    sigil_set_drop(set);
    return done;
}

/* Move a value out of the set and return what happened, as SIGIL_MEMBER_*. */
static uint8_t sigil_set_take(sigil_set *set, const void *value, void *destination) {
    if (set == NULL || value == NULL || destination == NULL ||
        sigil_refuse_change(set->list->frozen, set->list->held, "set")) return SIGIL_MEMBER_FAILED;
    sigil_list *list = set->list;
    uint8_t done = SIGIL_MEMBER_UNCHANGED;
    uint8_t found;
    sigil_set_hold(set);
    uint64_t slot = sigil_set_slot(set, sigil_index_hash(&list->ops, value), value, &found);
    if (found) {
        uint64_t index = sigil_hash_index_remove(set->index, set->index_capacity, slot, list->data, &set->holes,
                                                 &list->ops);
        memcpy(destination, sigil_list_at(list, index), (size_t)list->ops.size);
        list->length = sigil_holes_add(&set->holes, index, list->length, list->capacity);
        ++list->mutation_version;
        if (sigil_holes_many(&set->holes, list->length, set->index_capacity)) sigil_set_close(set);
        done = SIGIL_MEMBER_CHANGED;
    }
    sigil_set_drop(set);
    return done;
}

/* Room for `length` values at once, for a set built from a known length. The set must be empty. */
static uint8_t sigil_set_reserve_empty(sigil_set *set, uint64_t length) {
    if (length == 0) return 1;
    if (set->list->length != 0 || length > SIZE_MAX / 70) return 0;
    if (!sigil_list_reserve(set->list, length)) return 0;
    uint64_t index_capacity = 8;
    while (length * 10 >= index_capacity * 7) {
        if (index_capacity > SIZE_MAX / 14) return 0;
        index_capacity *= 2;
    }
    if (!sigil_allocation_fits(index_capacity, sizeof(uint64_t))) return 0;
    uint64_t *index = calloc((size_t)index_capacity, sizeof(*index));
    if (index == NULL) return 0;
    free(set->index);
    set->index = index;
    set->index_capacity = index_capacity;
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
    if (!sigil_set_reserve_empty(set, length)) {
        sigil_set_release(set);
        return NULL;
    }
    for (uint64_t i = 0; i < length; ++i) {
        const uint8_t *value = (const uint8_t *)values + i * ops->size;
        if (sigil_set_put(set, value) == SIGIL_MEMBER_FAILED) {
            sigil_set_release(set);
            return NULL;
        }
    }
    return set;
}

sigil_set *sigil_set_copy_frozen(const sigil_set *source) {
    if (source == NULL || source->list == NULL) return NULL;
    /* Elements get frozen copies, as in sigil_list_new_frozen. */
    sigil_type_ops ops = source->list->ops;
    ops.shared = 0;
    uint8_t shared = source->list->ops.shared;
    sigil_set_close(source);
    sigil_set_hold(source);
    sigil_set *copy = sigil_set_new(&ops, source->list->data, source->list->length);
    sigil_set_drop(source);
    if (copy == NULL) return NULL;
    copy->list->ops.shared = shared;
    if (sigil_set_freeze(copy)) return copy;
    sigil_set_release(copy);
    return NULL;
}

static sigil_set *sigil_set_retype_impl(const sigil_set *source, const sigil_type_ops *target_ops,
                                        void (*convert)(const void *source, void *target), bool preserve_frozen) {
    if (source == NULL || target_ops == NULL || convert == NULL) abort();
    sigil_set *result = sigil_set_new(target_ops, NULL, 0);
    if (result == NULL) sigil_abort_oom();
    if (!sigil_set_reserve_empty(result, source->list->length)) {
        sigil_set_release(result); sigil_abort_oom();
    }
    void *value = sigil_alloc_payload(1, (size_t)target_ops->size, target_ops->alignment);
    if (value == NULL) {
        sigil_set_release(result);
        sigil_abort_oom();
    }
    sigil_set_close(source);
    sigil_set_hold(source);
    for (uint64_t index = 0; index < source->list->length; ++index) {
        convert(sigil_list_at(source->list, index), value);
        if (sigil_set_put(result, value) == SIGIL_MEMBER_FAILED) {
            if (target_ops->release != NULL) target_ops->release(value);
            free(value);
            sigil_set_release(result);
            sigil_abort_oom();
        }
        if (target_ops->release != NULL) target_ops->release(value);
    }
    free(value);
    uint8_t freezes = !preserve_frozen || source->list->frozen;
    sigil_set_drop(source);
    if (freezes && !sigil_set_freeze(result)) {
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

/* See sigil_list_clone. */
sigil_set *sigil_set_clone(const sigil_set *source, void (*clone)(void *target, const void *source)) {
    const sigil_type_ops *ops = &source->list->ops;
    sigil_set *copy = sigil_set_new(ops, NULL, 0);
    void *value = clone == NULL ? NULL : sigil_alloc_payload(1, (size_t)ops->size, ops->alignment);
    if (copy == NULL || (clone != NULL && value == NULL)) sigil_abort_oom();
    sigil_set_close(source);
    sigil_set_hold(source);
    for (uint64_t index = 0; index < source->list->length; ++index) {
        const void *element = sigil_list_at(source->list, index);
        if (clone != NULL) {
            clone(value, element);
            element = value;
        }
        if (sigil_set_put(copy, element) == SIGIL_MEMBER_FAILED) sigil_abort_oom();
        if (clone != NULL && ops->release != NULL) ops->release(value);
    }
    free(value);
    sigil_set_drop(source);
    return copy;
}

void sigil_set_retain(sigil_set *set) { if (set != NULL) ++set->refcount; }
void sigil_set_release(sigil_set *set) {
    if (set != NULL && --set->refcount == 0) {
        if (set->list->ops.release != NULL) sigil_set_close(set);
        sigil_list_release(set->list);
        free(set->index);
        free(set->holes.marks);
        free(set);
    }
}
uint64_t sigil_set_len(const sigil_set *set) { return set == NULL ? 0 : sigil_list_len(set->list) - set->holes.count; }
uint64_t sigil_set_version(const sigil_set *set) { return set == NULL ? 0 : sigil_list_version(set->list); }

uint8_t sigil_set_get(const sigil_set *set, uint64_t index, void *destination) {
    if (set == NULL) return 0;
    if (set->holes.count != 0) {
        if (index >= sigil_set_len(set)) return 0;
        if (sigil_holes_slow(&set->holes, set->list->length, set->index_capacity)) sigil_set_close(set);
        index = sigil_holes_find(&((sigil_set *)set)->holes, index);
    }
    return sigil_list_get(set->list, index, destination);
}

uint8_t sigil_set_contains(const sigil_set *set, const void *value) {
    if (set == NULL || value == NULL) return 0;
    uint8_t found;
    sigil_set_hold(set);
    sigil_set_slot(set, sigil_index_hash(&set->list->ops, value), value, &found);
    sigil_set_drop(set);
    return found;
}

uint8_t sigil_set_remove(sigil_set *set, const void *value, void *destination) {
    return sigil_set_take(set, value, destination) == SIGIL_MEMBER_CHANGED;
}

uint8_t sigil_set_insert(sigil_set *set, const void *value) {
    return sigil_set_put(set, value) == SIGIL_MEMBER_CHANGED;
}

uint8_t sigil_set_freeze(sigil_set *set) {
    if (set == NULL) return 0;
    sigil_set_close(set);
    return sigil_list_freeze(set->list);
}

uint8_t sigil_set_equals(const sigil_set *left, const sigil_set *right) {
    if (left == NULL || right == NULL) return left == right;
    if (sigil_set_len(left) != sigil_set_len(right)) return 0;
    sigil_set_close(left);
    uint8_t same = 1;
    sigil_set_hold(left);
    for (uint64_t i = 0; same && i < left->list->length; ++i) {
        same = sigil_set_contains(right, sigil_list_at(left->list, i));
    }
    sigil_set_drop(left);
    return same;
}

uint8_t sigil_set_content_equals(const sigil_set *left, const sigil_set *right) {
    if (left == NULL || right == NULL) return left == right;
    if (sigil_set_len(left) != sigil_set_len(right)) return 0;
    sigil_set_close(left);
    sigil_set_close(right);
    for (uint64_t i = 0; i < left->list->length; ++i) {
        const void *value = sigil_list_at(left->list, i);
        uint8_t found;
        uint64_t slot = sigil_set_slot(right, sigil_index_hash(&right->list->ops, value), value, &found);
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
    sigil_set_close(set);
    uint64_t hash = 0;
    sigil_set_hold(set);
    for (uint64_t i = 0; i < set->list->length; ++i) {
        uint64_t value = set->list->ops.hash(sigil_list_at(set->list, i));
        hash += sigil_hash_secret_on ? sigil_hash_combine(0, value) : value ^ (value >> 29);
    }
    hash ^= set->list->length;
    sigil_set_drop(set);
    return hash;
}

void sigil_print_set(const sigil_set *set, sigil_value_printer print) {
    if (set == NULL) {
        sigil_put("{}");
        return;
    }
    sigil_set_close(set);
    sigil_set_hold(set);
    sigil_print_items('{', '}', set->list->data, set->list->length, set->list->ops.size, print);
    sigil_set_drop(set);
}

uint8_t sigil_set_add(sigil_set *set, const void *value) {
    return sigil_set_put(set, value);
}

uint8_t sigil_set_discard(sigil_set *set, const void *value) {
    if (set == NULL) return SIGIL_MEMBER_FAILED;
    /* The removed value can own the set, so nothing reads the set after its release. */
    const sigil_type_ops ops = set->list->ops;
    SIGIL_ALIGNAS(SIGIL_MAX_ALIGNMENT) uint8_t scratch[64];
    void *removed = ops.size <= sizeof scratch && ops.alignment <= SIGIL_MAX_ALIGNMENT
        ? scratch
        : sigil_alloc_payload(1, (size_t)ops.size, ops.alignment);
    if (removed == NULL) return SIGIL_MEMBER_FAILED;
    uint8_t done = sigil_set_take(set, value, removed);
    if (done == SIGIL_MEMBER_CHANGED && ops.release != NULL) ops.release(removed);
    if (removed != scratch) free(removed);
    return done;
}

uint8_t sigil_set_clear(sigil_set *set) {
    if (set == NULL || sigil_refuse_change(set->list->frozen, set->list->held, "set")) return 0;
    sigil_list *list = set->list;
    if (list->ops.release != NULL) sigil_set_close(set);
    if (!sigil_list_clear(list)) return 0;
    free(set->holes.marks);
    set->holes = (sigil_holes){0};
    if (set->index_capacity > 1024) {
        sigil_list_free_data(list);
        free(set->index);
        list->data = NULL;
        set->index = NULL;
        list->capacity = set->index_capacity = 0;
    } else if (set->index_capacity != 0) {
        memset(set->index, 0, (size_t)set->index_capacity * sizeof(*set->index));
    }
    return 1;
}
