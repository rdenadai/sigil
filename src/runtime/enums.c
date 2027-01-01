#include "containers_internal.h"
#include "hash.h"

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


void sigil_enum_destroy(void *object);

/* Variants that the runtime makes, for the reasons of the errors of std. */

void *sigil_enum_unit(uint64_t tag) {
    static const struct {
        uint64_t count;
        const void *const *table;
        uint64_t tag;
    } cells[] = {{.tag = 0}, {.tag = 1}, {.tag = 2}, {.tag = 3}, {.tag = 4}, {.tag = 5},
                 {.tag = 6}, {.tag = 7}, {.tag = 8}, {.tag = 9}, {.tag = 10}, {.tag = 11}};
    if (tag >= sizeof(cells) / sizeof(cells[0])) abort();
    return (void *)&cells[tag];
}

static uint8_t numbers_equal(const void *left, const void *right) {
    return *(const int32_t *)left == *(const int32_t *)right;
}

/* The hash that the compiler gives to a record with one int32, so that a program can compare its own value. */
static uint64_t number_hash(const void *value) {
    return sigil_hash_field(UINT64_C(1469598103934665603), *(const uint32_t *)value);
}

void *sigil_enum_with_number(uint64_t tag, int32_t number) {
    static const sigil_type_ops ops = {
        .size = sizeof(int32_t),
        .alignment = SIGIL_ALIGNOF(int32_t),
        .equals = numbers_equal,
        .hash = number_hash,
        .content_equals = numbers_equal,
    };
    static const void *const table[] = {(const void *)sigil_enum_destroy, &ops};
    return sigil_enum_new(table, tag, &number);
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
