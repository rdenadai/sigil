/* Sorting along one axis, and searching. */
#include "kernels.h"

/* Copies elements that are `to_step` and `from_step` elements apart. */
static void copy_line(uint8_t *to, int64_t to_step, const uint8_t *from, int64_t from_step, int64_t length,
                      size_t bytes) {
    for (int64_t index = 0; index < length; ++index) {
        memcpy(to + (size_t)(index * to_step) * bytes, from + (size_t)(index * from_step) * bytes, bytes);
    }
}

/* The order of a sort: NaN comes after every number. */
#define IS_BEFORE(x, y) ((x) < (y) || ((y) != (y) && (x) == (x)))

/* Sorts `items`, and leaves equal ones in their order. `spare` has the same length. An item is a value, or for argsort
 * the position of one in `data`. */
#define SORT(NAME, ITEM, TYPE, VALUE)                                                                        \
    static void NAME(const void *data, void *items, void *spare, int64_t length) {                           \
        const TYPE *values = data;                                                                           \
        ITEM *from = items, *to = spare;                                                                     \
        (void)values;                                                                                        \
        for (int64_t width = 1; width < length; width *= 2) {                                                \
            for (int64_t start = 0; start < length; start += 2 * width) {                                    \
                int64_t middle = start + width < length ? start + width : length;                            \
                int64_t end = middle + width < length ? middle + width : length;                             \
                int64_t left = start, right = middle, next = start;                                          \
                while (left < middle && right < end) {                                                       \
                    /* The right one goes first only when it is less, so equal values keep their order. */   \
                    TYPE a = VALUE(from[left]), b = VALUE(from[right]);                                      \
                    to[next++] = IS_BEFORE(b, a) ? from[right++] : from[left++];                             \
                }                                                                                            \
                while (left < middle) to[next++] = from[left++];                                             \
                while (right < end) to[next++] = from[right++];                                              \
            }                                                                                                \
            ITEM *sorted = to;                                                                               \
            to = from;                                                                                       \
            from = sorted;                                                                                   \
        }                                                                                                    \
        if (from != items) memcpy(items, from, (size_t)length * sizeof(ITEM));                               \
    }
#define ITSELF(item) (item)
#define AT_POSITION(item) values[item]
#define SORTS(SUFFIX, TYPE)                        \
    SORT(sort_##SUFFIX, TYPE, TYPE, ITSELF)        \
    SORT(argsort_##SUFFIX, int64_t, TYPE, AT_POSITION)

SORTS(int8, int8_t)
SORTS(int32, int32_t)
SORTS(int64, int64_t)
SORTS(float32, float)
SORTS(float64, double)

static void (*const KERNELS[][6])(const void *, void *, void *, int64_t) = {
    {NULL, sort_int8, sort_int32, sort_int64, sort_float32, sort_float64},
    {NULL, argsort_int8, argsort_int32, argsort_int64, argsort_float32, argsort_float64}};

static sigil_matrix *arrange(const char *operation, const sigil_matrix *source, int64_t axis, int positions) {
    sigil_matrix_check_axis(operation, source, axis);
    uint8_t dtype = positions ? SIGIL_MATRIX_INT64 : source->dtype;
    sigil_matrix *result =
        sigil_matrix_allocate(operation, (sigil_matrix_dtype)dtype, source->rank, source->shape);
    if (source->size == 0) return result;
    int64_t length = source->shape[axis], step = 1;
    for (int64_t after = axis + 1; after < source->rank; ++after) step *= source->shape[after];
    size_t bytes = sigil_matrix_element_sizes[source->dtype], item = sigil_matrix_element_sizes[dtype];
    /* The items and the room to sort them first, because they can need the larger alignment. */
    uint8_t *items = malloc((size_t)length * (2 * item + bytes));
    if (items == NULL) sigil_abort_oom();
    uint8_t *spare = items + (size_t)length * item, *values = spare + (size_t)length * item;
    for (int64_t start = 0; start < source->size; start += (start + 1) % step == 0 ? (length - 1) * step + 1 : 1) {
        copy_line(positions ? values : items, 1, source->data + (size_t)start * bytes, step, length, bytes);
        for (int64_t index = 0; positions && index < length; ++index) ((int64_t *)(void *)items)[index] = index;
        KERNELS[positions][source->dtype](values, items, spare, length);
        copy_line(result->data + (size_t)start * item, step, items, 1, length, item);
    }
    free(items);
    return result;
}

sigil_matrix *sigil_matrix_sort(const sigil_matrix *source, int64_t axis) {
    return arrange("matrix.sort", source, axis, 0);
}

sigil_matrix *sigil_matrix_argsort(const sigil_matrix *source, int64_t axis) {
    return arrange("matrix.argsort", source, axis, 1);
}

/* search */

#define SEARCH(SUFFIX, TYPE)                                                                                 \
    /* Keeps the first of equal values in a sorted row, and returns how many there are. */                   \
    static int64_t distinct_##SUFFIX(void *data, int64_t length) {                                           \
        TYPE *values = data;                                                                                 \
        int64_t kept = 0;                                                                                    \
        for (int64_t index = 0; index < length; ++index) {                                                   \
            if (kept == 0 || IS_BEFORE(values[kept - 1], values[index])) values[kept++] = values[index];     \
        }                                                                                                    \
        return kept;                                                                                         \
    }                                                                                                        \
    static void search_##SUFFIX(const void *data, int64_t length, const void *wanted, int64_t *result,       \
                                int64_t count) {                                                             \
        const TYPE *values = data;                                                                           \
        for (int64_t index = 0; index < count; ++index) {                                                    \
            TYPE value = ((const TYPE *)wanted)[index];                                                      \
            int64_t low = 0, high = length;                                                                  \
            while (low < high) {                                                                             \
                int64_t middle = low + (high - low) / 2;                                                     \
                if (IS_BEFORE(values[middle], value)) low = middle + 1;                                      \
                else high = middle;                                                                          \
            }                                                                                                \
            result[index] = low;                                                                             \
        }                                                                                                    \
    }

SEARCH(int8, int8_t)
SEARCH(int32, int32_t)
SEARCH(int64, int64_t)
SEARCH(float32, float)
SEARCH(float64, double)

static int64_t (*const DISTINCT[])(void *, int64_t) = {NULL,           distinct_int8,    distinct_int32,
                                                       distinct_int64, distinct_float32, distinct_float64};
static void (*const SEARCHES[])(const void *, int64_t, const void *, int64_t *, int64_t) = {
    NULL, search_int8, search_int32, search_int64, search_float32, search_float64};

/* The distinct values from the smallest to the largest, in one dimension. */
sigil_matrix *sigil_matrix_unique(const sigil_matrix *source) {
    sigil_matrix_dtype dtype = (sigil_matrix_dtype)source->dtype;
    size_t bytes = sigil_matrix_element_sizes[dtype];
    sigil_matrix *flat = sigil_matrix_allocate("matrix.unique", dtype, 1, &source->size);
    memcpy(flat->data, source->data, (size_t)source->size * bytes);
    sigil_matrix *sorted = arrange("matrix.unique", flat, 0, 0);
    sigil_matrix_release(flat);
    int64_t kept = DISTINCT[dtype](sorted->data, sorted->size);
    sigil_matrix *result = sigil_matrix_allocate("matrix.unique", dtype, 1, &kept);
    memcpy(result->data, sorted->data, (size_t)kept * bytes);
    sigil_matrix_release(sorted);
    return result;
}

/* For each value, the number of elements of a sorted vector that come before it. */
sigil_matrix *sigil_matrix_searchsorted(const sigil_matrix *source, const sigil_matrix *values) {
    if (source->rank != 1) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "needs one dimension, not the shape ");
        sigil_matrix_write_shape(&note, source->rank, source->shape);
        sigil_matrix_stop("matrix.searchsorted", &note);
    }
    sigil_matrix *result =
        sigil_matrix_allocate("matrix.searchsorted", SIGIL_MATRIX_INT64, values->rank, values->shape);
    SEARCHES[source->dtype](source->data, source->size, values->data, (int64_t *)(void *)result->data, values->size);
    return result;
}

static int is_nonzero(const sigil_matrix *matrix, int64_t index) {
    if (matrix->dtype == SIGIL_MATRIX_FLOAT32) return ((const float *)(const void *)matrix->data)[index] != 0;
    if (matrix->dtype == SIGIL_MATRIX_FLOAT64) return ((const double *)(const void *)matrix->data)[index] != 0;
    return sigil_matrix_read_integer(matrix->data, index, matrix->dtype) != 0;
}

/* The indices of each element that is not zero, or true: one row for each, with one column for each axis. */
sigil_matrix *sigil_matrix_nonzero(const sigil_matrix *source) {
    int64_t shape[] = {0, source->rank};
    for (int64_t index = 0; index < source->size; ++index) shape[0] += is_nonzero(source, index);
    sigil_matrix *result = sigil_matrix_allocate("matrix.nonzero", SIGIL_MATRIX_INT64, 2, shape);
    int64_t *row = (int64_t *)(void *)result->data;
    for (int64_t index = 0; result->size != 0 && index < source->size; ++index) {
        if (!is_nonzero(source, index)) continue;
        for (int64_t axis = source->rank - 1, rest = index; axis >= 0; --axis) {
            row[axis] = rest % source->shape[axis];
            rest /= source->shape[axis];
        }
        row += source->rank;
    }
    return result;
}
