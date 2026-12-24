#include "containers_internal.h"

/* Move the fields into a new cell. */
void *sigil_enum_new(const void *const *table, uint64_t tag, const void *fields) {
    const sigil_type_ops *ops = table[1];
    sigil_enum *value = malloc(sizeof(*value) + (size_t)ops->size);
    if (value == NULL) sigil_abort_oom();
    value->count = 1;
    value->table = table;
    value->tag = tag;
    memcpy(value->fields, fields, (size_t)ops->size);
    return value;
}

void sigil_enum_destroy(void *object) {
    sigil_enum *value = object;
    const sigil_type_ops *ops = sigil_enum_fields(value);
    if (ops->release != NULL) ops->release(value->fields);
}

void sigil_enum_retain(void *object) {
    if (object != NULL && ((sigil_enum *)object)->count != 0) sigil_class_retain(object);
}

void sigil_enum_release(void *object) {
    if (object != NULL && ((sigil_enum *)object)->count != 0) sigil_class_release(object);
}

uint8_t sigil_enum_equals(const void *left_object, const void *right_object) {
    const sigil_enum *left = left_object, *right = right_object;
    if (left->tag != right->tag) return 0;
    const sigil_type_ops *ops = sigil_enum_fields(left);
    return ops == NULL || ops->equals(left->fields, right->fields);
}

uint64_t sigil_enum_hash(const void *object) {
    const sigil_enum *value = object;
    const sigil_type_ops *ops = sigil_enum_fields(value);
    return (value->tag + 1) * UINT64_C(0x9E3779B97F4A7C15) ^ (ops == NULL ? 0 : ops->hash(value->fields));
}
