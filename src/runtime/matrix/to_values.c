/* Lists and arrays from a matrix. They are copies, so a later change of either side does not reach the other. */
#include "matrix.h"

#include "../lists_internal.h"

#include <inttypes.h>

/* What to build, one entry for each dimension from the outside in. */
typedef struct {
    int64_t length; /* of a fixed array, or -1 for a list */
    const sigil_type_ops *ops;
} target_level;

static void *new_values(const target_level *level, const void *items, int64_t length) {
    return level->length < 0 ? (void *)sigil_list_new(level->ops, items, (uint64_t)length)
                             : (void *)sigil_array_new(level->ops, items, (uint64_t)length);
}

static void release_values(const target_level *level, void *values) {
    if (level->length < 0) sigil_list_release(values);
    else sigil_array_release(values);
}

/* Returns NULL when there is no memory. `data` is the first element of this part, which has `size` elements. */
static void *build(const target_level *levels, const int64_t *shape, int64_t depth, const uint8_t *data, int64_t size,
                   size_t step) {
    if (depth == 1) return new_values(levels, data, size);
    int64_t length = shape[0], part = length == 0 ? 0 : size / length, built = 0;
    void **items = calloc((size_t)length + 1, sizeof(*items));
    if (items == NULL) return NULL;
    while (built < length) {
        items[built] = build(levels + 1, shape + 1, depth - 1, data + (size_t)(built * part) * step, part, step);
        if (items[built] == NULL) break;
        ++built;
    }
    void *values = built == length ? new_values(levels, items, length) : NULL;
    while (built > 0) release_values(levels + 1, items[--built]); /* the outer list has its own reference */
    free(items);
    return values;
}

/* `depth` is the number of dimensions that the target type has, or 0 for one list of every element. */
void sigil_matrix_collect(const char *operation, const sigil_matrix *matrix, int64_t depth, const target_level *levels,
                          sigil_matrix_result *result) {
    sigil_matrix_note note = {0};
    memset(result, 0, sizeof(*result));
    if (depth != 0 && depth != matrix->rank) {
        sigil_matrix_write(&note, "needs %" PRId64 " dimension%s, but the shape is ", depth, depth == 1 ? "" : "s");
        sigil_matrix_write_shape(&note, matrix->rank, matrix->shape);
        sigil_matrix_fail(result, operation, MATRIX_RANK, &note);
        return;
    }
    for (int64_t axis = 0; axis < depth; ++axis) {
        if (levels[axis].length < 0 || levels[axis].length == matrix->shape[axis]) continue;
        sigil_matrix_write(&note, "the array of dimension %" PRId64 " has length %" PRId64 ", but the shape is ", axis,
                           levels[axis].length);
        sigil_matrix_write_shape(&note, matrix->rank, matrix->shape);
        sigil_matrix_fail(result, operation, MATRIX_LENGTH, &note);
        return;
    }
    result->value = build(levels, matrix->shape, depth == 0 ? 1 : depth, matrix->data, matrix->size,
                          sigil_matrix_element_sizes[matrix->dtype]);
    result->ok = result->value != NULL;
    if (!result->ok) {
        sigil_matrix_write(&note, "not enough memory for the shape ");
        sigil_matrix_write_shape(&note, matrix->rank, matrix->shape);
        sigil_matrix_fail(result, operation, MATRIX_MEMORY, &note);
    }
}
