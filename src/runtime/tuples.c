#include "runtime_internal.h"

/* Variadic tuples reuse list storage internally, but expose only tuple symbols
 * to the compiler. Tuple lowering never emits mutable list operations. */
sigil_tuple *sigil_tuple_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    sigil_tuple *tuple = (sigil_tuple *)sigil_list_new(ops, values, length);
    if (tuple == NULL || sigil_list_freeze((sigil_list *)tuple)) return tuple;
    sigil_list_release((sigil_list *)tuple);
    return NULL;
}

sigil_tuple *sigil_tuple_copy_frozen(const sigil_tuple *tuple) {
    return (sigil_tuple *)sigil_list_copy_frozen((const sigil_list *)tuple);
}

uint8_t sigil_tuple_equals(const sigil_tuple *left, const sigil_tuple *right) {
    return sigil_list_equals((const sigil_list *)left, (const sigil_list *)right);
}

uint8_t sigil_tuple_content_equals(const sigil_tuple *left, const sigil_tuple *right) {
    return sigil_list_content_equals((const sigil_list *)left, (const sigil_list *)right);
}

uint64_t sigil_tuple_hash(const sigil_tuple *tuple) {
    return sigil_list_hash((const sigil_list *)tuple);
}

void sigil_tuple_retain(sigil_tuple *tuple) {
    sigil_list_retain((sigil_list *)tuple);
}

void sigil_tuple_release(sigil_tuple *tuple) {
    sigil_list_release((sigil_list *)tuple);
}

uint64_t sigil_tuple_len(const sigil_tuple *tuple) {
    return sigil_list_len((const sigil_list *)tuple);
}

uint8_t sigil_tuple_get(const sigil_tuple *tuple, uint64_t index, void *destination) {
    return sigil_list_get((const sigil_list *)tuple, index, destination);
}

uint8_t sigil_tuple_freeze(sigil_tuple *tuple) {
    return sigil_list_freeze((sigil_list *)tuple);
}
