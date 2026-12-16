#include "runtime_internal.h"

struct sigil_array {
    uint64_t refcount;
    uint64_t length;
    uint64_t mutation_version;
    uint8_t frozen;
    sigil_type_ops ops;
    uint8_t *data;
};

void sigil_print_i32_array(const sigil_array *array) {
    sigil_print_i32_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

void sigil_print_byte_array(const sigil_array *array) {
    sigil_print_byte_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

void sigil_print_char_array(const sigil_array *array) {
    sigil_print_char_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

void sigil_print_string_array(const sigil_array *array) {
    sigil_print_string_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

void sigil_print_i64_array(const sigil_array *array) {
    sigil_print_i64_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

void sigil_print_f64_array(const sigil_array *array) {
    sigil_print_f64_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

void sigil_print_f32_array(const sigil_array *array) {
    sigil_print_f32_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

void sigil_print_bool_array(const sigil_array *array) {
    sigil_print_bool_values(array == NULL ? NULL : array->data, array == NULL ? 0 : array->length);
}

static uint8_t *array_at(const sigil_array *array, uint64_t index) {
    return array->data + index * array->ops.size;
}

sigil_array *sigil_array_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    if (ops == NULL || ops->size == 0 || ops->alignment == 0 || (length != 0 && values == NULL)) return NULL;
    sigil_array *array = calloc(1, sizeof(*array));
    if (array == NULL) return NULL;
    array->ops = *ops;
    array->refcount = 1;
    array->length = length;
    array->data = sigil_alloc_payload(length, (size_t)ops->size, ops->alignment);
    if (length != 0 && array->data == NULL) {
        free(array);
        return NULL;
    }
    for (uint64_t index = 0; index < length; ++index) {
        void *destination = array_at(array, index);
        const void *source = (const uint8_t *)values + index * ops->size;
        if (ops->copy != NULL) ops->copy(destination, source);
        else memcpy(destination, source, (size_t)ops->size);
        if (ops->retain != NULL && !ops->copy_owns) ops->retain(destination);
    }
    return array;
}

sigil_array *sigil_array_copy_frozen(const sigil_array *source) {
    if (source == NULL) return NULL;
    sigil_array *copy = sigil_array_new(&source->ops, source->data, source->length);
    if (copy == NULL || sigil_array_freeze(copy)) return copy;
    sigil_array_release(copy);
    return NULL;
}

static sigil_array *sigil_array_retype_impl(const sigil_array *source, const sigil_type_ops *target_ops,
                                            void (*convert)(const void *source, void *target), int preserve_frozen) {
    if (source == NULL || target_ops == NULL || convert == NULL) abort();
    sigil_array *result = sigil_array_new(target_ops, NULL, 0);
    if (result == NULL) sigil_abort_oom();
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
    if ((!preserve_frozen || source->frozen) && !sigil_array_freeze(result)) {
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

void sigil_array_release(sigil_array *array) {
    if (array == NULL || --array->refcount != 0) return;
    for (uint64_t index = 0; index < array->length; ++index) {
        if (array->ops.release != NULL) array->ops.release(array_at(array, index));
    }
    free(array->data);
    free(array);
}

uint64_t sigil_array_len(const sigil_array *array) { return array == NULL ? 0 : array->length; }
uint64_t sigil_array_version(const sigil_array *array) { return array == NULL ? 0 : array->mutation_version; }

uint8_t sigil_array_get(const sigil_array *array, uint64_t index, void *destination) {
    if (array == NULL || destination == NULL || index >= array->length) return 0;
    const void *source = array_at(array, index);
    if (array->ops.copy != NULL) array->ops.copy(destination, source);
    else memcpy(destination, source, (size_t)array->ops.size);
    if (array->ops.retain != NULL && !array->ops.copy_owns) array->ops.retain(destination);
    return 1;
}

uint8_t sigil_array_set(sigil_array *array, uint64_t index, const void *value) {
    if (array == NULL || value == NULL || index >= array->length || array->frozen) return 0;
    uint8_t *destination = array_at(array, index);
    uint8_t changed = array->ops.content_equals != NULL
        ? !array->ops.content_equals(destination, value)
        : array->ops.equals == NULL
        ? memcmp(destination, value, (size_t)array->ops.size) != 0
        : !array->ops.equals(destination, value);
    if (array->ops.release != NULL) array->ops.release(destination);
    if (array->ops.copy != NULL) array->ops.copy(destination, value);
    else memcpy(destination, value, (size_t)array->ops.size);
    if (array->ops.retain != NULL && !array->ops.copy_owns) array->ops.retain(destination);
    if (changed) ++array->mutation_version;
    return 1;
}

uint8_t sigil_array_contains(const sigil_array *array, const void *value) {
    if (array == NULL || value == NULL) return 0;
    for (uint64_t index = 0; index < array->length; ++index) {
        const void *stored = array_at(array, index);
        if (array->ops.equals != NULL ? array->ops.equals(stored, value)
                                      : memcmp(stored, value, (size_t)array->ops.size) == 0) return 1;
    }
    return 0;
}

static uint8_t sigil_array_compare(const sigil_array *left, const sigil_array *right, uint8_t content) {
    if (left == NULL || right == NULL) return left == right;
    if (left->length != right->length) return 0;
    for (uint64_t index = 0; index < left->length; ++index) {
        const void *left_value = array_at(left, index);
        const void *right_value = array_at(right, index);
        sigil_type_ops_equals equals = content && left->ops.content_equals != NULL
            ? left->ops.content_equals
            : left->ops.equals;
        if (equals != NULL ? !equals(left_value, right_value)
                           : memcmp(left_value, right_value, (size_t)left->ops.size) != 0) return 0;
    }
    return 1;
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
    for (uint64_t index = 0; index < array->length; ++index) {
        uint64_t value = array->ops.hash == NULL ? 0 : array->ops.hash(array_at(array, index));
        hash = (hash ^ value) * 1099511628211ULL;
    }
    return hash ^ array->length;
}

uint8_t sigil_array_freeze(sigil_array *array) {
    if (array == NULL || array->frozen) return array != NULL;
    for (uint64_t index = 0; index < array->length; ++index) {
        if (array->ops.freeze != NULL && !array->ops.freeze(array_at(array, index))) return 0;
    }
    array->frozen = 1;
    return 1;
}
