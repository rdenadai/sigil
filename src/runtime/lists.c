#if defined(__GNUC__) && !defined(__clang__)
/* A program without --optimize has a runtime without optimizations, and list access is most of a container program.
 * The other two flags are the ones that --optimize passes to the runtime (see OPTIMIZED_RUNTIME). */
#pragma GCC optimize("O2", "no-strict-aliasing", "wrapv")
#endif
#include "hash_index.h"
#include "lists_internal.h"

#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>

#define LIST_INLINE static inline __attribute__((always_inline))

/* Most lists are not frozen and no method of an element is running: check that before calling out. */
LIST_INLINE uint8_t list_refuses(const sigil_list *list) {
    if (list->frozen == 0 && list->held == 0) return 0;
    return sigil_refuse_change(list->frozen, list->held, "list");
}

/* A value that needs no callback is copied by its size; the common sizes become one load and one store. */
LIST_INLINE void plain_copy(void *destination, const void *source, uint64_t size) {
    switch (size) {
    case 1: *(uint8_t *)destination = *(const uint8_t *)source; break;
    case 2: memcpy(destination, source, 2); break;
    case 4: memcpy(destination, source, 4); break;
    case 8: memcpy(destination, source, 8); break;
    case 16: memcpy(destination, source, 16); break;
    default: memcpy(destination, source, (size_t)size); break;
    }
}

static void sigil_value_release(const sigil_type_ops *ops, void *value) {
    if (ops->release != NULL) {
        ops->release(value);
    }
}

static uint8_t sigil_values_freeze(const sigil_type_ops *ops, void *value) {
    return ops->freeze == NULL || ops->freeze(value);
}

static uint8_t sigil_list_compare(const sigil_list *left, const sigil_list *right, uint8_t content) {
    if (left == NULL || right == NULL) return left == right;
    if (left->length != right->length) return 0;
    sigil_type_ops_equals equals = content && left->ops.content_equals != NULL
        ? left->ops.content_equals
        : left->ops.equals;
    uint8_t same = 1;
    sigil_list_hold(left);
    sigil_list_hold(right);
    for (uint64_t i = 0; same && i < left->length; ++i) {
        const void *first = sigil_list_at(left, i), *second = sigil_list_at(right, i);
        same = equals != NULL ? equals(first, second) : memcmp(first, second, (size_t)left->ops.size) == 0;
    }
    sigil_list_drop(right);
    sigil_list_drop(left);
    return same;
}

static void put_difference_item(const sigil_list *list, uint64_t index, void (*printer)(const void *item)) {
    if (index >= list->length) {
        fputs("no item", stdout);
        return;
    }
    sigil_text_begin();
    printer(sigil_list_at(list, index));
    sigil_string *text = sigil_text_end();
    sigil_assert_item(text);
    sigil_string_release(text);
}

/* For the report of a failed `==`. A null printer is for elements that have no text. */
void sigil_assert_list_difference(const sigil_list *left, const sigil_list *right, void (*printer)(const void *item)) {
    if (left == NULL || right == NULL) return;
    uint64_t shorter = left->length < right->length ? left->length : right->length;
    uint64_t index = 0;
    sigil_list_hold(left);
    sigil_list_hold(right);
    while (index < shorter && sigil_value_equals(&left->ops, sigil_list_at(left, index), sigil_list_at(right, index))) {
        ++index;
    }
    if (index < shorter || left->length != right->length) {
        printf("  first difference at index %" PRIu64, index);
        if (printer != NULL) {
            fputs(": left ", stdout);
            put_difference_item(left, index, printer);
            fputs(", right ", stdout);
            put_difference_item(right, index, printer);
        }
        fputc('\n', stdout);
    }
    sigil_list_drop(right);
    sigil_list_drop(left);
}

/* The hashes and the equality of a value, for the collections written in Sigil, in std.data.collections. */
int64_t sigil_value_hash(const sigil_type_ops *ops, const void *value) {
    return (int64_t)ops->hash(value);
}

/* The bits of a number are its hash, and here they choose a slot by themselves. */
int64_t sigil_value_secret_hash(const sigil_type_ops *ops, const void *value) {
    return (int64_t)sigil_hash_mix(sigil_index_hash(ops, value), sigil_hash_secret[4], sigil_hash_secret[5]);
}

uint8_t sigil_values_equal(const sigil_type_ops *ops, const void *left, const void *right) {
    return sigil_value_equals(ops, left, right);
}

uint8_t sigil_list_equals(const sigil_list *left, const sigil_list *right) {
    return sigil_list_compare(left, right, 0);
}

uint8_t sigil_list_contains(const sigil_list *list, const void *value) {
    if (list == NULL || value == NULL) return 0;
    uint8_t found = 0;
    sigil_list_hold(list);
    for (uint64_t index = 0; !found && index < list->length; ++index) {
        found = sigil_value_equals(&list->ops, sigil_list_at(list, index), value);
    }
    sigil_list_drop(list);
    return found;
}

uint8_t sigil_list_content_equals(const sigil_list *left, const sigil_list *right) {
    if (left == right) return 1;
    return sigil_list_compare(left, right, 1);
}

uint64_t sigil_list_hash(const sigil_list *list) {
    if (list == NULL) return 0;
    uint64_t hash = 1469598103934665603ULL;
    sigil_list_hold(list);
    for (uint64_t i = 0; i < list->length; ++i) {
        uint64_t value = list->ops.hash == NULL ? 0 : list->ops.hash(sigil_list_at(list, i));
        hash = sigil_hash_combine(hash, value);
    }
    hash = sigil_hash_combine(hash, list->length);
    sigil_list_drop(list);
    return hash;
}

static uint8_t *sigil_payload_alloc(const sigil_type_ops *ops, uint64_t capacity) {
    return sigil_alloc_payload(capacity, (size_t)ops->size, ops->alignment);
}

uint8_t sigil_list_reserve(sigil_list *list, uint64_t required) {
    if (required <= list->capacity) return 1;
    uint64_t capacity = required;
    uint64_t grown;
    if (sigil_next_capacity(list->capacity, &grown) && grown > required &&
        sigil_allocation_fits(grown, (size_t)list->ops.size)) {
        capacity = grown;
    }
    if (list->ops.alignment <= _Alignof(max_align_t) && list->data != NULL && !sigil_list_data_inside(list)) {
        if (!sigil_allocation_fits(capacity, (size_t)list->ops.size)) return 0;
        /* malloc storage (alignment up to max_align_t) can grow where it is. */
        uint8_t *grown_data = realloc(list->data, (size_t)(capacity * list->ops.size));
        if (grown_data == NULL) return 0;
        list->data = grown_data;
        list->capacity = capacity;
        return 1;
    }
    uint8_t *data = sigil_payload_alloc(&list->ops, capacity);
    if (data == NULL) {
        return 0;
    }
    if (list->length != 0) {
        memcpy(data, list->data, (size_t)(list->length * list->ops.size));
    }
    sigil_list_free_data(list);
    list->data = data;
    list->capacity = capacity;
    return 1;
}

sigil_list *sigil_list_adopt(const sigil_type_ops *ops, void *data, uint64_t length, uint64_t capacity) {
    sigil_list *list = calloc(1, sizeof(*list));
    if (list == NULL) sigil_abort_oom();
    list->ops = *ops;
    list->refcount = 1;
    list->length = length;
    list->capacity = capacity;
    list->data = data;
    return list;
}

/* Without `values` the list is empty, with room for `length` elements that the caller appends. */
sigil_list *sigil_list_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    if (ops == NULL || ops->size == 0 || ops->alignment == 0) return NULL;
    sigil_list *list = sigil_list_block(ops, length);
    if (list == NULL) {
        return NULL;
    }
    list->ops = *ops;
    list->refcount = 1;
    if (length != 0) {
        if (list->data == NULL) list->data = sigil_payload_alloc(ops, length);
        if (list->data == NULL) {
            free(list);
            return NULL;
        }
        list->capacity = length;
        if (values == NULL) return list;
        if (ops->copy == NULL && ops->retain == NULL) {
            memcpy(list->data, values, (size_t)(length * ops->size));
            list->length = length;
        } else {
            for (uint64_t i = 0; i < length; ++i) {
                sigil_value_copy(ops, sigil_list_at(list, i), (const uint8_t *)values + i * ops->size);
                list->length = i + 1;
            }
        }
    }
    return list;
}

/* Freezing must not reach collections that other names still change, so the
 * frozen list holds frozen copies of them instead of the collections themselves. */
sigil_list *sigil_list_new_frozen(const sigil_type_ops *ops, const void *values, uint64_t length) {
    if (ops == NULL) return NULL;
    sigil_type_ops snapshot = *ops;
    snapshot.shared = 0;
    sigil_list *list = sigil_list_new(&snapshot, values, length);
    if (list == NULL) return NULL;
    list->ops.shared = ops->shared;
    if (sigil_list_freeze(list)) return list;
    sigil_list_release(list);
    return NULL;
}

sigil_list *sigil_list_copy_frozen(const sigil_list *source) {
    if (source == NULL) return NULL;
    sigil_list_hold(source);
    sigil_list *copy = sigil_list_new_frozen(&source->ops, source->data, source->length);
    sigil_list_drop(source);
    return copy;
}

sigil_list *sigil_list_tail(const sigil_list *source, uint64_t start) {
    if (source == NULL || start > source->length) abort();
    sigil_list *tail = sigil_list_new(&source->ops, NULL, 0);
    if (tail == NULL) sigil_abort_oom();
    uint64_t length = source->length - start;
    if (length == 0) return tail;
    tail->data = sigil_payload_alloc(&tail->ops, length);
    if (tail->data == NULL) {
        sigil_list_release(tail);
        sigil_abort_oom();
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
    if (tail == NULL) sigil_abort_oom();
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
    sigil_list_hold(source);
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
    uint8_t freezes = !preserve_frozen || source->frozen;
    sigil_list_drop(source);
    if (freezes && !sigil_list_freeze(result)) {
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

/* A copy for `clone`: each element goes through `clone`, or is kept when that is NULL. */
sigil_list *sigil_list_clone(const sigil_list *source, void (*clone)(void *target, const void *source)) {
    if (clone == NULL) return sigil_list_tail(source, 0);
    sigil_list *copy = sigil_list_new(&source->ops, NULL, 0);
    if (copy == NULL) sigil_abort_oom();
    if (source->length == 0) return copy;
    copy->data = sigil_payload_alloc(&copy->ops, source->length);
    if (copy->data == NULL) sigil_abort_oom();
    copy->capacity = source->length;
    sigil_list_hold(source);
    for (uint64_t i = 0; i < source->length; ++i) {
        clone(sigil_list_at(copy, i), sigil_list_at(source, i));
        copy->length = i + 1;
    }
    sigil_list_drop(source);
    return copy;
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
    if (list->ops.release != NULL) {
        for (uint64_t i = 0; i < list->length; ++i) {
            sigil_value_release(&list->ops, sigil_list_at(list, i));
        }
    }
    sigil_list_free_data(list);
    free(list);
}

uint64_t sigil_list_len(const sigil_list *list) {
    return list == NULL ? 0 : list->length;
}

uint64_t sigil_list_version(const sigil_list *list) {
    return list == NULL ? 0 : list->mutation_version;
}

uint8_t sigil_list_get(const sigil_list *list, uint64_t index, void *destination) {
    if (list == NULL || destination == NULL || index >= list->length) {
        return 0;
    }
    const sigil_type_ops *ops = &list->ops;
    const uint8_t *source = sigil_list_at(list, index);
    if (ops->copy == NULL && ops->retain == NULL) {
        plain_copy(destination, source, ops->size);
        return 1;
    }
    sigil_value_copy(ops, destination, source);
    return 1;
}

/* The slot holds the fallback, which stays there when nothing has this index. */
uint8_t sigil_list_get_or(const sigil_list *list, uint64_t index, void *slot) {
    if (index >= sigil_list_len(list)) return 0;
    if (list->ops.release != NULL) list->ops.release(slot);
    return sigil_list_get(list, index, slot);
}

uint8_t sigil_list_pop(sigil_list *list, uint64_t index, void *destination) {
    if (list == NULL || destination == NULL || list_refuses(list) || index >= list->length) return 0;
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
    if (list == NULL || value == NULL || list_refuses(list) || list->length == UINT64_MAX) {
        return 0;
    }
    if (list->length < list->capacity && list->ops.copy == NULL && list->ops.retain == NULL &&
        list->ops.release == NULL) {
        /* A value that owns nothing goes straight into the storage it already has: no temporary,
           no call through the type operations, and no second copy. */
        plain_copy(list->data + list->length * list->ops.size, value, list->ops.size);
        ++list->length;
        ++list->mutation_version;
        return 1;
    }
    /* The value can be an element of this list, so it is copied before the elements move. */
    _Alignas(max_align_t) uint8_t small[64];
    int fits = list->ops.size <= sizeof(small) && list->ops.alignment <= _Alignof(max_align_t);
    uint8_t *temporary = fits ? small : sigil_alloc_payload(1, (size_t)list->ops.size, list->ops.alignment);
    if (temporary == NULL) return 0;
    sigil_value_copy(&list->ops, temporary, value);
    uint8_t reserved = sigil_list_reserve(list, list->length + 1);
    if (reserved) {
        memcpy(sigil_list_at(list, list->length), temporary, (size_t)list->ops.size);
    } else {
        sigil_value_release(&list->ops, temporary);
    }
    if (!fits) free(temporary);
    if (!reserved) return 0;
    ++list->length;
    ++list->mutation_version;
    return 1;
}

/* Put an element that is already owned into the list, without copy or retain. The runtime uses it when it builds
   the elements itself and hands the list to the program. */
uint8_t sigil_list_append_move(sigil_list *list, const void *value) {
    if (list == NULL || value == NULL || list_refuses(list) || list->length == UINT64_MAX) {
        return 0;
    }
    if (!sigil_list_reserve(list, list->length + 1)) return 0;
    memcpy(sigil_list_at(list, list->length), value, (size_t)list->ops.size);
    ++list->length;
    ++list->mutation_version;
    return 1;
}

uint8_t sigil_list_extend(sigil_list *list, const sigil_list *source) {
    if (list == NULL || source == NULL || list == source) return 0;
    if (list->ops.size != source->ops.size || list->ops.alignment != source->ops.alignment) return 0;
    if (source->length == 0) return 1;
    if (list_refuses(list) || source->length > UINT64_MAX - list->length) return 0;
    if (!sigil_list_reserve(list, list->length + source->length)) return 0;
    if (list->ops.copy == NULL && list->ops.retain == NULL) {
        memcpy(sigil_list_at(list, list->length), source->data, (size_t)(source->length * list->ops.size));
        list->length += source->length;
        list->mutation_version += source->length;
        return 1;
    }
    for (uint64_t i = 0; i < source->length; ++i) {
        sigil_value_copy(&list->ops, sigil_list_at(list, list->length), sigil_list_at(source, i));
        ++list->length;
        ++list->mutation_version;
    }
    return 1;
}

static uint8_t refuse_frozen(uint8_t frozen, const char *kind) {
    if (frozen) {
        sigil_report("cannot change a frozen %s", kind);
        sigil_change_refused = 1;
    }
    return frozen;
}

uint8_t sigil_refuse_change(uint8_t frozen, uint32_t held, const char *kind) {
    if (held != 0) {
        sigil_report("cannot change a %s while a method of its elements runs", kind);
        sigil_change_refused = 1;
    }
    return held != 0 || refuse_frozen(frozen, kind);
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

void sigil_print_list(const sigil_list *list, sigil_value_printer print) {
    if (list == NULL) {
        sigil_put("[]");
        return;
    }
    sigil_list_hold(list);
    sigil_print_items('[', ']', list->data, list->length, list->ops.size, print);
    sigil_list_drop(list);
}

static uint8_t sigil_value_unchanged(const sigil_type_ops *ops, const void *stored, const void *value) {
    sigil_type_ops_equals equals = ops->content_equals != NULL ? ops->content_equals : ops->equals;
    return equals != NULL ? equals(stored, value) : memcmp(stored, value, (size_t)ops->size) == 0;
}

uint8_t sigil_list_held_once(const sigil_list *list) {
    return list->refcount == 1 && !list->frozen;
}

/* The elements are objects, and the index is valid. */
uint8_t sigil_item_held_once(const sigil_list *list, uint64_t index) {
    return sigil_object_held_once(*(void *const *)sigil_list_at(list, index));
}

uint8_t sigil_list_set(sigil_list *list, uint64_t index, const void *value) {
    if (list == NULL || value == NULL || list_refuses(list) || index >= list->length) return 0;
    uint8_t *stored = sigil_list_at(list, index);
    uint8_t unchanged = sigil_value_unchanged(&list->ops, stored, value);
    if (list->ops.copy == NULL && list->ops.retain == NULL && list->ops.release == NULL) {
        plain_copy(stored, value, list->ops.size);
        if (!unchanged) ++list->mutation_version;
        return 1;
    }
    if (list->ops.release == NULL) {
        sigil_value_copy(&list->ops, stored, value);
    } else {
        /* The new value may be reachable only through the old one, so own it first. */
        _Alignas(max_align_t) uint8_t scratch[64];
        uint8_t *replacement = list->ops.size <= sizeof scratch && list->ops.alignment <= _Alignof(max_align_t)
            ? scratch
            : sigil_payload_alloc(&list->ops, 1);
        if (replacement == NULL) return 0;
        sigil_value_copy(&list->ops, replacement, value);
        sigil_value_release(&list->ops, stored);
        memcpy(stored, replacement, (size_t)list->ops.size);
        if (replacement != scratch) free(replacement);
    }
    if (!unchanged) ++list->mutation_version;
    return 1;
}

uint8_t sigil_list_insert(sigil_list *list, uint64_t index, const void *value) {
    if (list == NULL || value == NULL || list_refuses(list) || index > list->length || list->length == UINT64_MAX) return 0;
    if (!sigil_list_reserve(list, list->length + 1)) return 0;
    uint8_t *slot = sigil_list_at(list, index);
    memmove(slot + list->ops.size, slot, (size_t)((list->length - index) * list->ops.size));
    sigil_value_copy(&list->ops, slot, value);
    ++list->length;
    ++list->mutation_version;
    return 1;
}

uint8_t sigil_list_pop_last(sigil_list *list, void *destination) {
    if (list == NULL || list_refuses(list)) return SIGIL_MEMBER_FAILED;
    if (list->length == 0) return SIGIL_MEMBER_UNCHANGED;
    return sigil_list_pop(list, list->length - 1, destination) ? SIGIL_MEMBER_CHANGED : SIGIL_MEMBER_FAILED;
}

uint8_t sigil_list_pop_first(sigil_list *list, void *destination) {
    if (list == NULL || list_refuses(list)) return SIGIL_MEMBER_FAILED;
    if (list->length == 0) return SIGIL_MEMBER_UNCHANGED;
    return sigil_list_pop(list, 0, destination) ? SIGIL_MEMBER_CHANGED : SIGIL_MEMBER_FAILED;
}

uint8_t sigil_list_clear(sigil_list *list) {
    if (list == NULL || list_refuses(list)) return 0;
    if (list->length == 0) return 1;
    for (uint64_t i = 0; i < list->length; ++i) {
        sigil_value_release(&list->ops, sigil_list_at(list, i));
    }
    list->length = 0;
    ++list->mutation_version;
    return 1;
}

uint8_t sigil_list_reverse(sigil_list *list) {
    if (list == NULL || list_refuses(list)) return 0;
    uint8_t changed = 0;
    for (uint64_t i = 0; i < list->length / 2; ++i) {
        uint8_t *left = sigil_list_at(list, i);
        uint8_t *right = sigil_list_at(list, list->length - i - 1);
        if (!changed) changed = !sigil_value_unchanged(&list->ops, left, right);
        for (uint64_t byte = 0; byte < list->ops.size; ++byte) {
            uint8_t moved = left[byte];
            left[byte] = right[byte];
            right[byte] = moved;
        }
    }
    if (changed) ++list->mutation_version;
    return 1;
}

#define SIGIL_COMPARE_INTEGER(name, type)                          \
    static int32_t name(const void *left, const void *right) {     \
        type first = *(const type *)left;                          \
        type second = *(const type *)right;                        \
        return (first > second) - (first < second);                \
    }

/* NaN follows every number, and two NaN values keep their order. */
#define SIGIL_COMPARE_FLOAT(name, type)                            \
    static int32_t name(const void *left, const void *right) {     \
        type first = *(const type *)left;                          \
        type second = *(const type *)right;                        \
        int first_nan = first != first;                            \
        int second_nan = second != second;                         \
        if (first_nan || second_nan) return first_nan - second_nan; \
        return (first > second) - (first < second);                \
    }

SIGIL_COMPARE_INTEGER(sigil_compare_byte, uint8_t)
SIGIL_COMPARE_INTEGER(sigil_compare_int8, int8_t)
SIGIL_COMPARE_INTEGER(sigil_compare_int32, int32_t)
SIGIL_COMPARE_INTEGER(sigil_compare_int64, int64_t)
SIGIL_COMPARE_INTEGER(sigil_compare_char, uint32_t)
SIGIL_COMPARE_FLOAT(sigil_compare_float32, float)
SIGIL_COMPARE_FLOAT(sigil_compare_float64, double)

static int32_t sigil_compare_string(const void *left, const void *right) {
    return sigil_string_compare(*(sigil_string *const *)left, *(sigil_string *const *)right);
}

/* The order matches ORDERED_TYPES in src/analyzer/types/compatibility.py. */
static const sigil_compare sigil_comparisons[] = {
    sigil_compare_byte,    sigil_compare_int8,    sigil_compare_int32, sigil_compare_int64,
    sigil_compare_float32, sigil_compare_float64, sigil_compare_char,  sigil_compare_string,
};

sigil_compare sigil_list_order(uint8_t element) {
    return element < sizeof(sigil_comparisons) / sizeof(*sigil_comparisons) ? sigil_comparisons[element] : NULL;
}

/* Sort `*data`, whose elements have the size and alignment of `ops`. Elements that are equal in order keep theirs, also
 * in a descending sort. `*data` has every element, in some order, whenever `compare` runs a method of the program.
 * Return 0 without memory; `*changed` says whether an element moved. */
static uint8_t sigil_merge(const sigil_type_ops *ops, uint8_t **data, uint64_t length, sigil_compare compare,
                           uint8_t descending, uint8_t *changed) {
    size_t size = (size_t)ops->size;
    uint8_t *source = *data;
    uint64_t ordered = 1;
#define SIGIL_IN_ORDER(left, right) (descending ? compare(left, right) >= 0 : compare(left, right) <= 0)
    while (ordered < length && SIGIL_IN_ORDER(source + (ordered - 1) * size, source + ordered * size)) ++ordered;
    *changed = ordered < length;
    if (!*changed) return 1;
    uint8_t *original = source;
    uint8_t *merged = sigil_payload_alloc(ops, length);
    if (merged == NULL) return 0;
    for (uint64_t width = 1; width < length; width = width > length / 2 ? length : width * 2) {
        for (uint64_t start = 0; start < length;) {
            uint64_t middle = length - start > width ? start + width : length;
            uint64_t end = length - middle > width ? middle + width : length;
            uint64_t left = start;
            uint64_t right = middle;
            for (uint64_t target = start; target < end; ++target) {
                uint64_t taken = right >= end || (left < middle && SIGIL_IN_ORDER(source + left * size, source + right * size))
                    ? left++
                    : right++;
                memcpy(merged + target * size, source + taken * size, size);
            }
            start = end;
        }
        *data = merged;
        merged = source;
        source = *data;
    }
#undef SIGIL_IN_ORDER
    if (source != original) {
        memcpy(original, source, (size_t)length * size);
        *data = original;
        merged = source;
    }
    free(merged);
    return 1;
}

uint8_t sigil_list_sort_by(sigil_list *list, sigil_compare compare, uint8_t descending) {
    if (list == NULL || list_refuses(list)) return 0;
    uint8_t changed = 0;
    sigil_list_hold(list);
    uint8_t sorted = sigil_merge(&list->ops, &list->data, list->length, compare, descending, &changed);
    if (changed && sorted) ++list->mutation_version;
    sigil_list_drop(list);
    return sorted;
}

/* A sort of plain numbers: the order is that of the C value, without a call for each comparison. It keeps the
 * same rules as sigil_merge: it is stable, it allocates nothing when the order is already right, and it bumps the
 * mutation version only when an element moves. */
#define SIGIL_MERGE_PLAIN(name, type)                                                                             \
    static uint8_t name(sigil_list *list, uint8_t descending) {                                                   \
        if (list == NULL || list_refuses(list)) return 0;                      \
        uint64_t length = list->length;                                                                           \
        if (length < 2) return 1;                                                                                 \
        type *source = (type *)list->data;                                                                        \
        uint64_t ordered = 1;                                                                                     \
        while (ordered < length &&                                                                                \
               (descending ? source[ordered - 1] >= source[ordered] : source[ordered - 1] <= source[ordered]))    \
            ++ordered;                                                                                            \
        if (ordered == length) return 1;                                                                          \
        sigil_list_hold(list);                                                                                    \
        type *merged = (type *)sigil_payload_alloc(&list->ops, length);                                           \
        if (merged == NULL) {                                                                                     \
            sigil_list_drop(list);                                                                                \
            return 0;                                                                                             \
        }                                                                                                         \
        type *original = source;                                                                                  \
        for (uint64_t width = 1; width < length; width = width > length / 2 ? length : width * 2) {              \
            for (uint64_t start = 0; start < length;) {                                                           \
                uint64_t middle = length - start > width ? start + width : length;                                \
                uint64_t end = length - middle > width ? middle + width : length;                                 \
                uint64_t left = start;                                                                            \
                uint64_t right = middle;                                                                          \
                for (uint64_t target = start; target < end; ++target) {                                           \
                    uint8_t taken = right >= end ||                                                               \
                            (left < middle && (descending ? source[left] >= source[right]                         \
                                                          : source[left] <= source[right]))                       \
                        ? 1                                                                                       \
                        : 0;                                                                                      \
                    merged[target] = taken ? source[left++] : source[right++];                                    \
                }                                                                                                 \
                start = end;                                                                                      \
            }                                                                                                     \
            type *swap = source;                                                                                  \
            source = merged;                                                                                      \
            merged = swap;                                                                                        \
        }                                                                                                         \
        if (source != original) {                                                                                 \
            memcpy(original, source, (size_t)length * sizeof(type));                                              \
            free(source);                                                                                         \
        } else {                                                                                                  \
            free(merged);                                                                                         \
        }                                                                                                         \
        ++list->mutation_version;                                                                                 \
        sigil_list_drop(list);                                                                                    \
        return 1;                                                                                                 \
    }

SIGIL_MERGE_PLAIN(sigil_merge_byte, uint8_t)
SIGIL_MERGE_PLAIN(sigil_merge_int8, int8_t)
SIGIL_MERGE_PLAIN(sigil_merge_int32, int32_t)
SIGIL_MERGE_PLAIN(sigil_merge_int64, int64_t)
SIGIL_MERGE_PLAIN(sigil_merge_char, uint32_t)

/* A stable radix sort of plain numbers, eleven bits of the key for each pass. Equal values keep their order in both
 * directions: a signed value flips its sign bit before the digits, and descending flips every bit of the key, which
 * keeps equal keys equal. The ordered check comes first: a list already in order allocates nothing. */
#define SIGIL_RADIX_SORT(name, type, unsigned_type, sign_mask)                                                     \
    static uint8_t name(sigil_list *list, uint8_t descending) {                                                    \
        if (list == NULL || list_refuses(list)) return 0;                                                          \
        uint64_t length = list->length;                                                                            \
        if (length < 2) return 1;                                                                                  \
        type *original = (type *)list->data;                                                                       \
        uint64_t ordered = 1;                                                                                      \
        while (ordered < length &&                                                                                \
               (descending ? original[ordered - 1] >= original[ordered]                                            \
                           : original[ordered - 1] <= original[ordered]))                                          \
            ++ordered;                                                                                             \
        if (ordered == length) return 1;                                                                           \
        sigil_list_hold(list);                                                                                     \
        type *buffer = (type *)sigil_payload_alloc(&list->ops, length);                                            \
        if (buffer == NULL) {                                                                                      \
            sigil_list_drop(list);                                                                                 \
            return 0;                                                                                              \
        }                                                                                                          \
        const unsigned_type all = (unsigned_type)~(unsigned_type)0;                                                \
        const unsigned_type flip = (unsigned_type)((unsigned_type)(sign_mask) ^ (descending ? all : (unsigned_type)0)); \
        type *source = original;                                                                                   \
        type *target = buffer;                                                                                     \
        uint64_t count[2048];                                                                                       \
        for (unsigned shift = 0; shift < (unsigned)(sizeof(type) * 8); shift += 11) {                               \
            memset(count, 0, sizeof count);                                                                        \
            for (uint64_t at = 0; at < length; ++at) ++count[((unsigned_type)source[at] ^ flip) >> shift & 0x7ff];  \
            uint64_t sum = 0;                                                                                      \
            for (unsigned digit = 0; digit < 2048; ++digit) {                                                       \
                uint64_t times = count[digit];                                                                     \
                count[digit] = sum;                                                                                \
                sum += times;                                                                                      \
            }                                                                                                      \
            for (uint64_t at = 0; at < length; ++at) {                                                             \
                unsigned_type key = (unsigned_type)source[at] ^ flip;                                              \
                target[count[key >> shift & 0x7ff]++] = source[at];                                                 \
            }                                                                                                      \
            type *swap = source;                                                                                   \
            source = target;                                                                                       \
            target = swap;                                                                                         \
        }                                                                                                          \
        if (source != original) memcpy(original, source, (size_t)(length * sizeof(type)));                         \
        free(buffer);                                                                                              \
        ++list->mutation_version;                                                                                  \
        sigil_list_drop(list);                                                                                     \
        return 1;                                                                                                  \
    }

SIGIL_RADIX_SORT(sigil_radix_byte, uint8_t, uint8_t, 0)
SIGIL_RADIX_SORT(sigil_radix_int8, int8_t, uint8_t, (uint8_t)0x80)
SIGIL_RADIX_SORT(sigil_radix_int32, int32_t, uint32_t, UINT32_C(0x80000000))
SIGIL_RADIX_SORT(sigil_radix_int64, int64_t, uint64_t, UINT64_C(0x8000000000000000))
SIGIL_RADIX_SORT(sigil_radix_char, uint32_t, uint32_t, 0)

uint8_t sigil_list_sort(sigil_list *list, uint8_t element, uint8_t descending) {
    sigil_compare compare = sigil_list_order(element);
    if (compare == NULL) return 0;
    if (list != NULL && list->ops.copy == NULL && list->ops.retain == NULL && list->ops.release == NULL) {
        uint64_t size = list->ops.size;
        uint8_t large = list->length >= 512;
        if (element == 0 && size == sizeof(uint8_t))
            return large ? sigil_radix_byte(list, descending) : sigil_merge_byte(list, descending);
        if (element == 1 && size == sizeof(int8_t))
            return large ? sigil_radix_int8(list, descending) : sigil_merge_int8(list, descending);
        if (element == 2 && size == sizeof(int32_t))
            return large ? sigil_radix_int32(list, descending) : sigil_merge_int32(list, descending);
        if (element == 3 && size == sizeof(int64_t))
            return large ? sigil_radix_int64(list, descending) : sigil_merge_int64(list, descending);
        if (element == 6 && size == sizeof(uint32_t))
            return large ? sigil_radix_char(list, descending) : sigil_merge_char(list, descending);
    }
    return sigil_list_sort_by(list, compare, descending);
}

typedef uint8_t (*sigil_list_key)(const void *function, void *environment, const void *element, void *key);

/* Sort by the value that `call` gives for each element, which it computes once. */
uint8_t sigil_list_sort_keys(sigil_list *list, const sigil_type_ops *keys, sigil_list_key call, const void *function,
                             void *environment, sigil_compare compare, uint8_t descending) {
    if (list == NULL || list_refuses(list)) return 0;
    if (list->length < 2) return 1;
    /* A row is a key and the index of its element, so `compare` reads a row as a key. */
    size_t place = ((size_t)keys->size + sizeof(uint64_t) - 1) / sizeof(uint64_t) * sizeof(uint64_t);
    sigil_type_ops row = {0};
    row.alignment = keys->alignment > sizeof(uint64_t) ? keys->alignment : sizeof(uint64_t);
    row.size = (place + sizeof(uint64_t) + row.alignment - 1) / row.alignment * row.alignment;
    uint64_t length = list->length;
    uint8_t *rows = sigil_payload_alloc(&row, length);
    if (rows == NULL) return 0;
    sigil_list_hold(list);
    for (uint64_t i = 0; i < length; ++i) {
        call(function, environment, sigil_list_at(list, i), rows + i * row.size);
        memcpy(rows + i * row.size + place, &i, sizeof(i));
    }
    uint8_t changed = 0;
    uint8_t sorted = sigil_merge(&row, &rows, length, compare, descending, &changed);
    uint8_t *data = sorted && changed ? sigil_payload_alloc(&list->ops, list->capacity) : NULL;
    for (uint64_t i = 0; i < length; ++i) {
        uint64_t taken;
        memcpy(&taken, rows + i * row.size + place, sizeof(taken));
        if (data != NULL) memcpy(data + i * list->ops.size, sigil_list_at(list, taken), (size_t)list->ops.size);
        sigil_value_release(keys, rows + i * row.size);
    }
    free(rows);
    if (data != NULL) {
        sigil_list_free_data(list);
        list->data = data;
        ++list->mutation_version;
    }
    sigil_list_drop(list);
    return sorted && (!changed || data != NULL);
}

/* The first position of a value in a sorted list, or -1. */
int64_t sigil_list_search(const sigil_list *list, const void *value, sigil_compare compare) {
    uint64_t low = 0;
    uint64_t high = list->length;
    sigil_list_hold(list);
    while (low < high) {
        uint64_t middle = low + (high - low) / 2;
        if (compare(sigil_list_at(list, middle), value) < 0) {
            low = middle + 1;
        } else {
            high = middle;
        }
    }
    uint8_t found = low < list->length && compare(sigil_list_at(list, low), value) == 0;
    sigil_list_drop(list);
    return found ? (int64_t)low : -1;
}
