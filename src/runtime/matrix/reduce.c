/* Reductions of a whole matrix or of one axis, which keeps the length 1, and running totals. */
#include "kernels.h"

#include <math.h>

/* In the order of MATRIX_REDUCTIONS in src/analyzer/matrix/methods.py. */
typedef enum { SUM, PROD, MIN, MAX, MEAN, ARGMIN, ARGMAX, ALL, ANY } reduction;

static const char *const NAMES[] = {"matrix.sum",    "matrix.prod",   "matrix.min", "matrix.max", "matrix.mean",
                                    "matrix.argmin", "matrix.argmax", "matrix.all", "matrix.any"};

/* kernels
 *
 * The values are `length` rows of `width` elements, and column j is reduced into total[j]. Every column is read from
 * the first row to the last, so the rounding does not depend on the shape around it. Returns the position of the value
 * that has no result, or -1. */
typedef int64_t (*kernel)(void *out, const void *in, int64_t length, int64_t width);

#define KERNEL(NAME, TOTAL, TYPE, START, BODY)                                           \
    static int64_t NAME(void *out, const void *in, int64_t length, int64_t width) {      \
        TOTAL *total = out;                                                              \
        const TYPE *value = in;                                                          \
        for (int64_t j = 0; j < width; ++j) total[j] = START;                            \
        if (width == 1) {                                                                \
            TOTAL one = *total;                                                          \
            for (int64_t i = 0; i < length; ++i) BODY(one, value[i], i, i, value[one])   \
            *total = one;                                                                \
            return -1;                                                                   \
        }                                                                                \
        for (int64_t i = 0; i < length; ++i) {                                           \
            const TYPE *row = value + i * width;                                         \
            for (int64_t j = 0; j < width; ++j) BODY(total[j], row[j], i, i * width + j, value[total[j] * width + j]) \
        }                                                                                \
        return -1;                                                                       \
    }

/* `t` is the total so far, `x` the next value, `row` its row, and `at` its position. `best` is the value that a total
 * points to when it is a row, for argmin and argmax. */
#define ADD(t, x, row, at, best) t += x;
#define TIMES(t, x, row, at, best) t *= x;
#define CHECKED_ADD(t, x, row, at, best) if (__builtin_add_overflow(t, x, &t)) return at;
#define CHECKED_TIMES(t, x, row, at, best) if (__builtin_mul_overflow(t, x, &t)) return at;
#define EXACT_ADD(t, x, row, at, best)                  \
    {                                                   \
        if (!sigil_matrix_is_exact(x, 53)) return at;   \
        t += (double)x;                                 \
    }
/* The first NaN stays: nothing is less than it, and it is not less than anything. */
#define LEAST(t, x, row, at, best) t = x < t || x != x ? x : t;
#define GREATEST(t, x, row, at, best) t = x > t || x != x ? x : t;
#define FIRST_LEAST(t, x, row, at, best) if (x < best || (x != x && best == best)) t = row;
#define FIRST_GREATEST(t, x, row, at, best) if (x > best || (x != x && best == best)) t = row;
#define AND(t, x, row, at, best) t &= x;
#define OR(t, x, row, at, best) t |= x;

#define NUMBER_KERNELS(SUFFIX, TYPE, PLUS, MULTIPLIED)          \
    KERNEL(sum_##SUFFIX, TYPE, TYPE, 0, PLUS)                   \
    KERNEL(prod_##SUFFIX, TYPE, TYPE, 1, MULTIPLIED)            \
    KERNEL(min_##SUFFIX, TYPE, TYPE, value[j], LEAST)           \
    KERNEL(max_##SUFFIX, TYPE, TYPE, value[j], GREATEST)        \
    KERNEL(argmin_##SUFFIX, int64_t, TYPE, 0, FIRST_LEAST)      \
    KERNEL(argmax_##SUFFIX, int64_t, TYPE, 0, FIRST_GREATEST)

/* A total of bytes is an int64. */
KERNEL(sum_byte, int64_t, uint8_t, 0, CHECKED_ADD)
KERNEL(prod_byte, int64_t, uint8_t, 1, CHECKED_TIMES)
KERNEL(min_byte, uint8_t, uint8_t, value[j], LEAST)
KERNEL(max_byte, uint8_t, uint8_t, value[j], GREATEST)
KERNEL(argmin_byte, int64_t, uint8_t, 0, FIRST_LEAST)
KERNEL(argmax_byte, int64_t, uint8_t, 0, FIRST_GREATEST)
NUMBER_KERNELS(int8, int8_t, CHECKED_ADD, CHECKED_TIMES)
NUMBER_KERNELS(int32, int32_t, CHECKED_ADD, CHECKED_TIMES)
NUMBER_KERNELS(int64, int64_t, CHECKED_ADD, CHECKED_TIMES)
NUMBER_KERNELS(float32, float, ADD, TIMES)
NUMBER_KERNELS(float64, double, ADD, TIMES)
/* The mean of integers adds them as float64. The division comes after the kernel. */
KERNEL(total_byte, double, uint8_t, 0, ADD)
KERNEL(total_int8, double, int8_t, 0, ADD)
KERNEL(total_int32, double, int32_t, 0, ADD)
KERNEL(total_int64, double, int64_t, 0, EXACT_ADD)
KERNEL(all_bool, uint8_t, uint8_t, 1, AND)
KERNEL(any_bool, uint8_t, uint8_t, 0, OR)

#define FOR_NUMBERS(NAME) {NULL, NAME##_int8, NAME##_int32, NAME##_int64, NAME##_float32, NAME##_float64, NAME##_byte}

/* By reduction and element type. The compiler rejects the others. */
static const kernel KERNELS[][7] = {
    FOR_NUMBERS(sum),
    FOR_NUMBERS(prod),
    FOR_NUMBERS(min),
    FOR_NUMBERS(max),
    {NULL, total_int8, total_int32, total_int64, sum_float32, sum_float64, total_byte},
    FOR_NUMBERS(argmin),
    FOR_NUMBERS(argmax),
    {all_bool},
    {any_bool},
};

static uint8_t result_dtype(reduction kind, uint8_t dtype) {
    if (kind == ARGMIN || kind == ARGMAX) return SIGIL_MATRIX_INT64;
    if (dtype == SIGIL_MATRIX_BYTE && (kind == SUM || kind == PROD)) return SIGIL_MATRIX_INT64;
    return kind == MEAN && dtype != SIGIL_MATRIX_FLOAT32 ? SIGIL_MATRIX_FLOAT64 : dtype;
}

static void divide_by(uint8_t *data, int64_t count, uint8_t dtype, int64_t length) {
    for (int64_t index = 0; index < count; ++index) {
        if (dtype == SIGIL_MATRIX_FLOAT32) ((float *)(void *)data)[index] /= (float)length;
        else ((double *)(void *)data)[index] /= (double)length;
    }
}

static void stop(const char *operation, reduction kind, const sigil_matrix *source, int64_t position) {
    sigil_matrix_note note = {0};
    if (kind == MEAN) {
        sigil_matrix_write(&note, "the value %" PRId64 " at ",
                           sigil_matrix_read_integer(source->data, position, source->dtype));
        sigil_matrix_write_position(&note, source, position);
        sigil_matrix_write(&note, " has no exact float64");
    } else {
        sigil_matrix_write(&note, "integer overflow at ");
        sigil_matrix_write_position(&note, source, position);
        sigil_matrix_write(&note, ": the %s does not fit in %s", kind == SUM ? "sum" : "product",
                           sigil_matrix_dtype_names[result_dtype(kind, source->dtype)]);
    }
    sigil_matrix_stop(operation, &note);
}

/* Reduces `outer` blocks, each with `length` rows of `width` elements. */
static void reduce(reduction kind, const sigil_matrix *source, uint8_t *out, int64_t outer, int64_t length,
                   int64_t width) {
    if (length == 0 && outer * width != 0 && kind >= MIN && kind <= ARGMAX) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "no elements to reduce in the shape ");
        sigil_matrix_write_shape(&note, source->rank, source->shape);
        sigil_matrix_stop(NAMES[kind], &note);
    }
    uint8_t dtype = result_dtype(kind, source->dtype);
    size_t out_step = (size_t)width * sigil_matrix_element_sizes[dtype];
    int64_t block = length * width;
    size_t in_step = (size_t)block * sigil_matrix_element_sizes[source->dtype];
    for (int64_t index = 0; index < outer && width != 0; ++index) {
        int64_t wrong = KERNELS[kind][source->dtype](out + (size_t)index * out_step,
                                                     source->data + (size_t)index * in_step, length, width);
        if (wrong >= 0) stop(NAMES[kind], kind, source, index * block + wrong);
    }
    if (kind == MEAN) divide_by(out, outer * width, dtype, length);
}

/* Writes the result of the whole matrix to `out`. */
void sigil_matrix_reduce(int32_t kind, const sigil_matrix *source, uint8_t *out) {
    reduce((reduction)kind, source, out, 1, source->size, 1);
}

sigil_matrix *sigil_matrix_reduce_axis(int32_t kind, const sigil_matrix *source, int64_t axis) {
    sigil_matrix_check_axis(NAMES[kind], source, axis);
    int64_t shape[SIGIL_MATRIX_MAX_RANK];
    memcpy(shape, source->shape, (size_t)source->rank * sizeof(int64_t));
    shape[axis] = 1;
    sigil_matrix *result = sigil_matrix_allocate(
        NAMES[kind], (sigil_matrix_dtype)result_dtype((reduction)kind, source->dtype), source->rank, shape);
    if (result->size == 0) return result;
    int64_t outer = 1;
    for (int64_t before = 0; before < axis; ++before) outer *= shape[before];
    reduce((reduction)kind, source, result->data, outer, source->shape[axis], result->size / outer);
    return result;
}

/* variance */

/* Writes the variance, or its square root, of each column of `outer` blocks to `out`. The program computes in float64
 * and rounds the result for a float32 matrix. */
static void spread(const char *operation, const sigil_matrix *source, uint8_t *out, int64_t outer, int64_t length,
                   int64_t width, int64_t ddof, int root) {
    sigil_matrix_note note = {0};
    if (outer * width == 0) return;
    if (ddof < 0 || length <= ddof) {
        if (ddof < 0) sigil_matrix_write(&note, "ddof is %" PRId64 ", and it must be 0 or more", ddof);
        else sigil_matrix_write(&note, "ddof %" PRId64 " needs more than %" PRId64 " elements, not %" PRId64, ddof, ddof, length);
        sigil_matrix_stop(operation, &note);
    }
    int narrow = source->dtype == SIGIL_MATRIX_FLOAT32;
    int direct = source->dtype == SIGIL_MATRIX_FLOAT64;
    double *mean = malloc(((size_t)width * 2 + (direct ? 0 : (size_t)source->size)) * sizeof(double));
    if (mean == NULL) sigil_abort_oom();
    double *squares = mean + width, *converted = squares + width;
    const double *values = direct ? (const double *)(const void *)source->data : converted;
    for (int64_t at = 0; !direct && at < source->size; ++at) {
        if (narrow) {
            converted[at] = (double)((const float *)(const void *)source->data)[at];
        } else {
            int64_t value = sigil_matrix_read_integer(source->data, at, source->dtype);
            if (!sigil_matrix_is_exact(value, 53)) stop(operation, MEAN, source, at);
            converted[at] = (double)value;
        }
    }
    for (int64_t block = 0; block < outer; ++block, values += length * width) {
        for (int64_t j = 0; j < width; ++j) mean[j] = squares[j] = 0;
        for (int64_t i = 0; i < length; ++i) {
            for (int64_t j = 0; j < width; ++j) mean[j] += values[i * width + j];
        }
        for (int64_t j = 0; j < width; ++j) mean[j] /= (double)length;
        for (int64_t i = 0; i < length; ++i) {
            for (int64_t j = 0; j < width; ++j) {
                double distance = values[i * width + j] - mean[j];
                squares[j] += distance * distance;
            }
        }
        for (int64_t j = 0; j < width; ++j) {
            double result = squares[j] / (double)(length - ddof);
            if (root) result = sqrt(result);
            if (narrow) ((float *)(void *)out)[block * width + j] = (float)result;
            else ((double *)(void *)out)[block * width + j] = result;
        }
    }
    free(mean);
}

/* `source.var(axis, ddof)`, or `std` with `root`. The result goes to `out` when there is no axis. */
sigil_matrix *sigil_matrix_spread(const sigil_matrix *source, uint8_t whole, int64_t axis, int64_t ddof, uint8_t root,
                                  uint8_t *out) {
    const char *operation = root ? "matrix.std" : "matrix.var";
    if (whole) {
        spread(operation, source, out, 1, source->size, 1, ddof, root);
        return NULL;
    }
    sigil_matrix_check_axis(operation, source, axis);
    int64_t shape[SIGIL_MATRIX_MAX_RANK], outer = 1;
    memcpy(shape, source->shape, (size_t)source->rank * sizeof(int64_t));
    shape[axis] = 1;
    sigil_matrix *result = sigil_matrix_allocate(
        operation, (sigil_matrix_dtype)result_dtype(MEAN, source->dtype), source->rank, shape);
    if (result->size == 0) return result;
    for (int64_t before = 0; before < axis; ++before) outer *= shape[before];
    spread(operation, source, result->data, outer, source->shape[axis], result->size / outer, ddof, root);
    return result;
}

/* running totals */

#define RUN(NAME, TOTAL, TYPE, BODY)                                                                   \
    static int64_t NAME(void *out, const void *in, int64_t length, int64_t width) {                    \
        TOTAL *total = out;                                                                            \
        const TYPE *value = in;                                                                        \
        for (int64_t at = 0; at < length * width; ++at) {                                              \
            if (at < width) {                                                                          \
                total[at] = value[at];                                                                 \
            } else {                                                                                   \
                TOTAL next = total[at - width];                                                        \
                BODY(next, value[at], 0, at, 0)                                                        \
                total[at] = next;                                                                      \
            }                                                                                          \
        }                                                                                              \
        return -1;                                                                                     \
    }

#define RUN_KERNELS(SUFFIX, TYPE, PLUS, MULTIPLIED) \
    RUN(running_sum_##SUFFIX, TYPE, TYPE, PLUS)     \
    RUN(running_prod_##SUFFIX, TYPE, TYPE, MULTIPLIED)

RUN(running_sum_byte, int64_t, uint8_t, CHECKED_ADD)
RUN(running_prod_byte, int64_t, uint8_t, CHECKED_TIMES)

RUN_KERNELS(int8, int8_t, CHECKED_ADD, CHECKED_TIMES)
RUN_KERNELS(int32, int32_t, CHECKED_ADD, CHECKED_TIMES)
RUN_KERNELS(int64, int64_t, CHECKED_ADD, CHECKED_TIMES)
RUN_KERNELS(float32, float, ADD, TIMES)
RUN_KERNELS(float64, double, ADD, TIMES)

static sigil_matrix *accumulate(const char *operation, reduction kind, const sigil_matrix *source, int64_t axis) {
    static const kernel runs[][7] = {FOR_NUMBERS(running_sum), FOR_NUMBERS(running_prod)};
    sigil_matrix_check_axis(operation, source, axis);
    uint8_t dtype = result_dtype(kind, source->dtype);
    sigil_matrix *result = sigil_matrix_allocate(operation, (sigil_matrix_dtype)dtype, source->rank, source->shape);
    if (source->size == 0) return result;
    int64_t length = source->shape[axis], width = 1;
    for (int64_t after = axis + 1; after < source->rank; ++after) width *= source->shape[after];
    size_t bytes = sigil_matrix_element_sizes[source->dtype], out = sigil_matrix_element_sizes[dtype];
    for (int64_t start = 0; start < source->size; start += length * width) {
        int64_t wrong = runs[kind][source->dtype](result->data + (size_t)start * out,
                                                  source->data + (size_t)start * bytes, length, width);
        if (wrong >= 0) stop(operation, kind, source, start + wrong);
    }
    return result;
}

sigil_matrix *sigil_matrix_cumsum(const sigil_matrix *source, int64_t axis) {
    return accumulate("matrix.cumsum", SUM, source, axis);
}

sigil_matrix *sigil_matrix_cumprod(const sigil_matrix *source, int64_t axis) {
    return accumulate("matrix.cumprod", PROD, source, axis);
}
