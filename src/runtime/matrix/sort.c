/* Sorting along one axis, and searching. */
#include "kernels.h"

#include <math.h>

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

SORTS(byte, uint8_t)
SORTS(int8, int8_t)
SORTS(int32, int32_t)
SORTS(int64, int64_t)
SORTS(float32, float)
SORTS(float64, double)

static void (*const KERNELS[][7])(const void *, void *, void *, int64_t) = {
    {NULL, sort_int8, sort_int32, sort_int64, sort_float32, sort_float64, sort_byte},
    {NULL, argsort_int8, argsort_int32, argsort_int64, argsort_float32, argsort_float64, argsort_byte}};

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
    uint8_t *items = malloc((size_t)length * (2 * item + (positions ? bytes : 0)));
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

/* A global reduction can sort the contiguous copy directly. */
static sigil_matrix *sorted_flat(const char *operation, const sigil_matrix *source) {
    sigil_matrix_dtype dtype = (sigil_matrix_dtype)source->dtype;
    sigil_matrix *sorted = sigil_matrix_allocate(operation, dtype, 1, &source->size);
    if (source->size == 0) return sorted;
    size_t bytes = (size_t)source->size * sigil_matrix_element_sizes[dtype];
    memcpy(sorted->data, source->data, bytes);
    if (source->size > 1) {
        void *spare = malloc(bytes);
        if (spare == NULL) sigil_abort_oom();
        KERNELS[0][dtype](NULL, sorted->data, spare, source->size);
        free(spare);
    }
    return sorted;
}

/* quantiles */

static double number_at(const char *operation, const sigil_matrix *sorted, int64_t position) {
    if (sorted->dtype == SIGIL_MATRIX_FLOAT32) return ((const float *)(const void *)sorted->data)[position];
    if (sorted->dtype == SIGIL_MATRIX_FLOAT64) return ((const double *)(const void *)sorted->data)[position];
    int64_t value = sigil_matrix_read_integer(sorted->data, position, sorted->dtype);
    if (!sigil_matrix_is_exact(value, 53)) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "the value %" PRId64 " has no exact float64", value);
        sigil_matrix_stop(operation, &note);
    }
    return (double)value;
}

/* The value at `part` of the way through a sorted line of `length` elements that are `step` apart. Between two of them
 * it is on the line from one to the other. */
static double value_at(const char *operation, const sigil_matrix *sorted, int64_t start, int64_t step, int64_t length,
                       double part) {
    double last = number_at(operation, sorted, start + (length - 1) * step);
    if (last != last) return last;
    double place = part * (double)(length - 1);
    int64_t below = (int64_t)place;
    double low = number_at(operation, sorted, start + below * step), rest = place - (double)below;
    if (rest == 0) return low;
    double high = number_at(operation, sorted, start + (below + 1) * step), gap = high - low;
    if (low == high) return low;
    /* The gap between two very large numbers can be too large itself. */
    if (isinf(gap)) return low * (1 - rest) + high * rest;
    /* From the nearer end, so that both ends are exact. */
    return rest < 0.5 ? low + gap * rest : high - gap * (1 - rest);
}

/* Private to stats.describe, which sorts a nonempty float64 vector once for all three quartiles. */
double sigil_matrix_sorted_quantile(const sigil_matrix *ordered, double part) {
    if (ordered->size == 0 || !(part >= 0 && part <= 1)) abort();
    return value_at("matrix.quantile", ordered, 0, 1, ordered->size, part);
}

/* `source.quantile(part, axis)`, or `median`. The result goes to `out` when there is no axis. */
sigil_matrix *sigil_matrix_quantile(const sigil_matrix *source, uint8_t whole, int64_t axis, uint8_t median,
                                    double part, uint8_t *out) {
    const char *operation = median ? "matrix.median" : "matrix.quantile";
    sigil_matrix_note note = {0};
    if (!(part >= 0 && part <= 1)) {
        sigil_matrix_write(&note, "the part is %g, and it must be from 0 to 1", part);
        sigil_matrix_stop(operation, &note);
    }
    int narrow = source->dtype == SIGIL_MATRIX_FLOAT32;
    int64_t shape[SIGIL_MATRIX_MAX_RANK] = {1}, step = 1, length = source->size;
    sigil_matrix *result = NULL;
    if (!whole) {
        sigil_matrix_check_axis(operation, source, axis);
        memcpy(shape, source->shape, (size_t)source->rank * sizeof(int64_t));
        length = shape[axis];
        shape[axis] = 1;
        for (int64_t after = axis + 1; after < source->rank; ++after) step *= shape[after];
        result = sigil_matrix_allocate(operation, narrow ? SIGIL_MATRIX_FLOAT32 : SIGIL_MATRIX_FLOAT64, source->rank,
                                       shape);
        if (result->size == 0) return result;
        out = result->data;
    }
    if (length == 0) {
        sigil_matrix_write(&note, "no elements to reduce in the shape ");
        sigil_matrix_write_shape(&note, source->rank, source->shape);
        sigil_matrix_stop(operation, &note);
    }
    sigil_matrix *sorted = whole ? sorted_flat(operation, source) : arrange(operation, source, axis, 0);
    int64_t count = whole ? 1 : result->size;
    for (int64_t index = 0; index < count; ++index) {
        int64_t start = index / step * step * length + index % step;
        double value = value_at(operation, sorted, start, step, length, part);
        if (narrow) ((float *)(void *)out)[index] = (float)value;
        else ((double *)(void *)out)[index] = value;
    }
    sigil_matrix_release(sorted);
    return result;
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

SEARCH(byte, uint8_t)
SEARCH(int8, int8_t)
SEARCH(int32, int32_t)
SEARCH(int64, int64_t)
SEARCH(float32, float)
SEARCH(float64, double)

static int64_t (*const DISTINCT[])(void *, int64_t) = {
    NULL, distinct_int8, distinct_int32, distinct_int64, distinct_float32, distinct_float64, distinct_byte};
static void (*const SEARCHES[])(const void *, int64_t, const void *, int64_t *, int64_t) = {
    NULL, search_int8, search_int32, search_int64, search_float32, search_float64, search_byte};

/* The distinct values from the smallest to the largest, in one dimension. */
sigil_matrix *sigil_matrix_unique(const sigil_matrix *source) {
    sigil_matrix_dtype dtype = (sigil_matrix_dtype)source->dtype;
    size_t bytes = sigil_matrix_element_sizes[dtype];
    sigil_matrix *sorted = sorted_flat("matrix.unique", source);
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
