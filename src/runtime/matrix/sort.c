/* Sorting along one axis. */
#include "kernels.h"

/* Sorts `order`, which holds positions of `values`, and leaves equal values in their order. `spare` has the same
 * length. NaN comes after every number. */
#define SORT(NAME, TYPE)                                                                             \
    static void NAME(const void *data, int64_t *order, int64_t *spare, int64_t length) {             \
        const TYPE *values = data;                                                                   \
        for (int64_t width = 1; width < length; width *= 2) {                                        \
            for (int64_t start = 0; start < length; start += 2 * width) {                            \
                int64_t middle = start + width < length ? start + width : length;                    \
                int64_t end = middle + width < length ? middle + width : length;                     \
                int64_t left = start, right = middle;                                                \
                for (int64_t to = start; to < end; ++to) {                                           \
                    /* The right one goes first only when it is less, so equal values keep their order. */ \
                    int first = right == end;                                                        \
                    if (!first && left < middle) {                                                   \
                        TYPE a = values[order[left]], b = values[order[right]];                      \
                        first = !(b < a || (a != a && b == b));                                      \
                    }                                                                                \
                    spare[to] = first ? order[left++] : order[right++];                              \
                }                                                                                    \
            }                                                                                        \
            memcpy(order, spare, (size_t)length * sizeof(int64_t));                                  \
        }                                                                                            \
    }

SORT(sort_int8, int8_t)
SORT(sort_int32, int32_t)
SORT(sort_int64, int64_t)
SORT(sort_float32, float)
SORT(sort_float64, double)

static void (*const SORTS[])(const void *, int64_t *, int64_t *, int64_t) = {
    NULL, sort_int8, sort_int32, sort_int64, sort_float32, sort_float64};

static sigil_matrix *arrange(const char *operation, const sigil_matrix *source, int64_t axis, int positions) {
    sigil_matrix_check_axis(operation, source, axis);
    uint8_t dtype = positions ? SIGIL_MATRIX_INT64 : source->dtype;
    sigil_matrix *result =
        sigil_matrix_allocate(operation, (sigil_matrix_dtype)dtype, source->rank, source->shape);
    if (source->size == 0) return result;
    int64_t length = source->shape[axis], step = 1;
    for (int64_t after = axis + 1; after < source->rank; ++after) step *= source->shape[after];
    size_t bytes = sigil_matrix_element_sizes[source->dtype];
    int64_t *order = malloc((size_t)length * (2 * sizeof(int64_t) + bytes));
    if (order == NULL) sigil_abort_oom();
    uint8_t *values = (uint8_t *)(order + 2 * length);
    for (int64_t start = 0; start < source->size; start += (start + 1) % step == 0 ? (length - 1) * step + 1 : 1) {
        for (int64_t index = 0; index < length; ++index) {
            order[index] = index;
            memcpy(values + (size_t)index * bytes, source->data + (size_t)(start + index * step) * bytes, bytes);
        }
        SORTS[source->dtype](values, order, order + length, length);
        for (int64_t index = 0; index < length; ++index) {
            int64_t place = start + index * step;
            if (positions) ((int64_t *)(void *)result->data)[place] = order[index];
            else memcpy(result->data + (size_t)place * bytes, values + (size_t)order[index] * bytes, bytes);
        }
    }
    free(order);
    return result;
}

sigil_matrix *sigil_matrix_sort(const sigil_matrix *source, int64_t axis) {
    return arrange("matrix.sort", source, axis, 0);
}

sigil_matrix *sigil_matrix_argsort(const sigil_matrix *source, int64_t axis) {
    return arrange("matrix.argsort", source, axis, 1);
}
