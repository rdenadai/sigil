#include "lists_internal.h"


/* Variadic tuples reuse list storage internally, but expose only tuple symbols
 * to the compiler. Tuple lowering never emits mutable list operations. */
sigil_tuple *sigil_tuple_new(const sigil_type_ops *ops, const void *values, uint64_t length) {
    return (sigil_tuple *)sigil_list_new_frozen(ops, values, length);
}

sigil_tuple *sigil_tuple_retype_preserving(const sigil_tuple *source, const sigil_type_ops *target_ops,
                                           void (*convert)(const void *source, void *target)) {
    return (sigil_tuple *)sigil_list_retype_preserving((const sigil_list *)source, target_ops, convert);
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

uint8_t sigil_tuple_contains(const sigil_tuple *tuple, const void *value) {
    return sigil_list_contains((const sigil_list *)tuple, value);
}

uint8_t sigil_tuple_get(const sigil_tuple *tuple, uint64_t index, void *destination) {
    return sigil_list_get((const sigil_list *)tuple, index, destination);
}

uint8_t sigil_tuple_freeze(sigil_tuple *tuple) {
    return sigil_list_freeze((sigil_list *)tuple);
}

/* The first elements that differ decide, then the length. */
int32_t sigil_tuple_order(const sigil_tuple *left, const sigil_tuple *right, sigil_compare compare) {
    const sigil_list *first = (const sigil_list *)left, *second = (const sigil_list *)right;
    uint64_t lengths[] = {first == NULL ? 0 : first->length, second == NULL ? 0 : second->length};
    uint64_t shared = lengths[0] < lengths[1] ? lengths[0] : lengths[1];
    int32_t order = (lengths[0] > lengths[1]) - (lengths[0] < lengths[1]);
    if (shared == 0) return order;
    sigil_list_hold(first);
    sigil_list_hold(second);
    int32_t found = 0;
    for (uint64_t i = 0; found == 0 && i < shared; ++i) found = compare(sigil_list_at(first, i), sigil_list_at(second, i));
    sigil_list_drop(second);
    sigil_list_drop(first);
    return found != 0 ? found : order;
}

void sigil_print_tuple(const sigil_tuple *tuple, sigil_value_printer print) {
    const sigil_list *list = (const sigil_list *)tuple;
    if (list == NULL) {
        sigil_put("()");
        return;
    }
    uint64_t length = list->length;
    sigil_list_hold(list);
    /* A one-element tuple keeps its trailing comma, as in `(1,)`. */
    sigil_print_items('(', length == 1 ? ',' : ')', list->data, length, list->ops.size, print);
    if (length == 1) sigil_put_char(')');
    sigil_list_drop(list);
}
