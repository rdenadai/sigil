#include "containers_internal.h"
#include "hash.h"

static void sigil_array_hold(const sigil_array *array) {
    sigil_array *held = (sigil_array *)array;
    ++held->refcount;
    ++held->held;
}

static void sigil_array_drop(const sigil_array *array) {
    sigil_array *held = (sigil_array *)array;
    --held->held;
    sigil_array_release(held);
}

static uint8_t *array_at(const sigil_array *array, uint64_t index) {
    return array->data + index * array->ops.size;
}

static uint64_t array_inline_offset(const sigil_type_ops *ops) {
    uint64_t align = ops->alignment == 0 ? 1 : ops->alignment;
    return (sizeof(sigil_array) + align - 1) / align * align;
}

static uint8_t *array_inline_data(const sigil_array *array) {
    return (uint8_t *)array + array_inline_offset(&array->ops);
}

/* The elements follow the header in the same block when the platform alignment is enough. Arrays have no growth, so
   the header and the elements are freed together. */
static sigil_array *array_begin(const sigil_type_ops *ops, uint64_t length) {
    if (ops == NULL || ops->size == 0 || ops->alignment == 0) return NULL;
    if (!sigil_allocation_fits(length, (size_t)ops->size)) return NULL;
    if (length != 0 && ops->alignment > _Alignof(max_align_t)) {
        sigil_array *array = calloc(1, sizeof(*array));
        if (array == NULL) return NULL;
        array->ops = *ops;
        array->refcount = 1;
        array->length = length;
        array->data = sigil_alloc_payload(length, (size_t)ops->size, ops->alignment);
        if (array->data == NULL) { free(array); return NULL; }
        return array;
    }
    uint64_t offset = array_inline_offset(ops);
    uint64_t bytes = length * ops->size;
    if (offset > SIZE_MAX - bytes) return NULL;
    sigil_array *array = malloc((size_t)(offset + bytes));
    if (array == NULL) return NULL;
    *array = (sigil_array){0};
    array->ops = *ops;
    array->refcount = 1;
    array->length = length;
    array->data = length == 0 ? NULL : (uint8_t *)array + offset;
    return array;
}

sigil_array *sigil_array_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    if (ops == NULL || ops->size == 0 || ops->alignment == 0 || (length != 0 && values == NULL)) return NULL;
    sigil_array *array = array_begin(ops, length);
    if (array == NULL) return NULL;
    if (length != 0 && ops->copy == NULL && ops->retain == NULL) {
        memcpy(array->data, values, (size_t)(length * ops->size));
    } else {
        for (uint64_t index = 0; index < length; ++index) {
            sigil_value_copy(ops, array_at(array, index), (const uint8_t *)values + index * ops->size);
        }
    }
    return array;
}

sigil_array *sigil_array_new_unset(const sigil_type_ops *ops, uint64_t length) {
    sigil_array *array = array_begin(ops, length);
    if (array == NULL) sigil_abort_oom();
    return array;
}

void sigil_array_put(sigil_array *array, uint64_t index, const void *value) {
    sigil_value_copy(&array->ops, array_at(array, index), value);
}

sigil_array *sigil_array_copy_frozen(const sigil_array *source) {
    if (source == NULL) return NULL;
    /* Elements get frozen copies, as in sigil_list_new_frozen. */
    sigil_type_ops ops = source->ops;
    ops.shared = 0;
    uint8_t shared = source->ops.shared;
    sigil_array_hold(source);
    sigil_array *copy = sigil_array_new(&ops, source->data, source->length);
    sigil_array_drop(source);
    if (copy == NULL) return NULL;
    copy->ops.shared = shared;
    if (sigil_array_freeze(copy)) return copy;
    sigil_array_release(copy);
    return NULL;
}

static sigil_array *sigil_array_retype_impl(const sigil_array *source, const sigil_type_ops *target_ops,
                                            void (*convert)(const void *source, void *target), int preserve_frozen) {
    if (source == NULL || target_ops == NULL || convert == NULL) abort();
    sigil_array *result = sigil_array_new(target_ops, NULL, 0);
    if (result == NULL) sigil_abort_oom();
    sigil_array_hold(source);
    if (source->length != 0) {
        result->data = sigil_alloc_payload(source->length, (size_t)target_ops->size, target_ops->alignment);
        if (result->data == NULL) {
            sigil_array_release(result);
            sigil_abort_oom();
        }
        for (uint64_t index = 0; index < source->length; ++index) {
            convert(array_at(source, index), array_at(result, index));
            result->length = index + 1;
        }
    }
    uint8_t freezes = !preserve_frozen || source->frozen;
    sigil_array_drop(source);
    if (freezes && !sigil_array_freeze(result)) {
        sigil_array_release(result);
        abort();
    }
    return result;
}

sigil_array *sigil_array_retype(const sigil_array *source, const sigil_type_ops *target_ops,
                                void (*convert)(const void *, void *)) {
    return sigil_array_retype_impl(source, target_ops, convert, 0);
}

sigil_array *sigil_array_retype_preserving(const sigil_array *source, const sigil_type_ops *target_ops,
                                           void (*convert)(const void *, void *)) {
    return sigil_array_retype_impl(source, target_ops, convert, 1);
}

void sigil_array_retain(sigil_array *array) { if (array != NULL) ++array->refcount; }

/* See sigil_list_clone. */
sigil_array *sigil_array_clone(const sigil_array *source, void (*clone)(void *target, const void *source)) {
    if (clone == NULL) {
        sigil_array *kept = sigil_array_new(&source->ops, source->data, source->length);
        if (kept == NULL) sigil_abort_oom();
        return kept;
    }
    sigil_array *copy = sigil_array_new(&source->ops, NULL, 0);
    if (copy == NULL) sigil_abort_oom();
    if (source->length == 0) return copy;
    copy->data = sigil_alloc_payload(source->length, (size_t)source->ops.size, source->ops.alignment);
    if (copy->data == NULL) sigil_abort_oom();
    sigil_array_hold(source);
    for (uint64_t index = 0; index < source->length; ++index) {
        clone(array_at(copy, index), array_at(source, index));
        copy->length = index + 1;
    }
    sigil_array_drop(source);
    return copy;
}

void sigil_array_release(sigil_array *array) {
    if (array == NULL || --array->refcount != 0) return;
    if (array->ops.release != NULL) {
        for (uint64_t index = 0; index < array->length; ++index) array->ops.release(array_at(array, index));
    }
    if (array->data != NULL && array->data != array_inline_data(array)) free(array->data);
    free(array);
}

uint64_t sigil_array_len(const sigil_array *array) { return array == NULL ? 0 : array->length; }
const uint8_t *sigil_array_data(const sigil_array *array) { return array == NULL ? NULL : array->data; }
uint64_t sigil_array_version(const sigil_array *array) { return array == NULL ? 0 : array->mutation_version; }

uint8_t sigil_array_get(const sigil_array *array, uint64_t index, void *destination) {
    if (array == NULL || destination == NULL || index >= array->length) return 0;
    sigil_value_copy(&array->ops, destination, array_at(array, index));
    return 1;
}

/* The slot holds the fallback, which stays there when nothing has this index. */
uint8_t sigil_array_get_or(const sigil_array *array, uint64_t index, void *slot) {
    if (index >= sigil_array_len(array)) return 0;
    if (array->ops.release != NULL) array->ops.release(slot);
    return sigil_array_get(array, index, slot);
}

uint8_t sigil_array_set(sigil_array *array, uint64_t index, const void *value) {
    if (array == NULL || value == NULL || index >= array->length || sigil_refuse_change(array->frozen, array->held, "array")) return 0;
    uint8_t *destination = array_at(array, index);
    uint8_t changed = array->ops.content_equals != NULL
        ? !array->ops.content_equals(destination, value)
        : array->ops.equals == NULL
        ? memcmp(destination, value, (size_t)array->ops.size) != 0
        : !array->ops.equals(destination, value);
    if (array->ops.release != NULL) array->ops.release(destination);
    sigil_value_copy(&array->ops, destination, value);
    if (changed) ++array->mutation_version;
    return 1;
}

uint8_t sigil_array_contains(const sigil_array *array, const void *value) {
    if (array == NULL || value == NULL) return 0;
    uint8_t found = 0;
    sigil_array_hold(array);
    for (uint64_t index = 0; !found && index < array->length; ++index) {
        found = sigil_value_equals(&array->ops, array_at(array, index), value);
    }
    sigil_array_drop(array);
    return found;
}

static uint8_t sigil_array_compare(const sigil_array *left, const sigil_array *right, uint8_t content) {
    if (left == NULL || right == NULL) return left == right;
    if (left->length != right->length) return 0;
    sigil_type_ops_equals equals = content && left->ops.content_equals != NULL
        ? left->ops.content_equals
        : left->ops.equals;
    uint8_t same = 1;
    sigil_array_hold(left);
    sigil_array_hold(right);
    for (uint64_t index = 0; same && index < left->length; ++index) {
        const void *first = array_at(left, index), *second = array_at(right, index);
        same = equals != NULL ? equals(first, second) : memcmp(first, second, (size_t)left->ops.size) == 0;
    }
    sigil_array_drop(right);
    sigil_array_drop(left);
    return same;
}

uint8_t sigil_array_equals(const sigil_array *left, const sigil_array *right) {
    return sigil_array_compare(left, right, 0);
}

uint8_t sigil_array_content_equals(const sigil_array *left, const sigil_array *right) {
    return sigil_array_compare(left, right, 1);
}

uint64_t sigil_array_hash(const sigil_array *array) {
    if (array == NULL) return 0;
    uint64_t hash = 1469598103934665603ULL;
    sigil_array_hold(array);
    for (uint64_t index = 0; index < array->length; ++index) {
        uint64_t value = array->ops.hash == NULL ? 0 : array->ops.hash(array_at(array, index));
        hash = sigil_hash_combine(hash, value);
    }
    hash ^= array->length;
    sigil_array_drop(array);
    return hash;
}

uint8_t sigil_array_freeze(sigil_array *array) {
    if (array == NULL || array->frozen) return array != NULL;
    for (uint64_t index = 0; index < array->length; ++index) {
        if (array->ops.freeze != NULL && !array->ops.freeze(array_at(array, index))) return 0;
    }
    array->frozen = 1;
    return 1;
}

void sigil_print_array(const sigil_array *array, sigil_value_printer print) {
    if (array == NULL) {
        sigil_put("[]");
        return;
    }
    sigil_array_hold(array);
    sigil_print_items('[', ']', array->data, array->length, array->ops.size, print);
    sigil_array_drop(array);
}
