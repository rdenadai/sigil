/* Matrices whose elements follow from their positions. */
#include "kernels.h"

#include <math.h>

static double read_float(const void *value, int32_t dtype) {
    return dtype == SIGIL_MATRIX_FLOAT32 ? (double)*(const float *)value : *(const double *)value;
}

/* Rounds to the element type, so a test of the result is a test of what the matrix holds. */
static double rounded(double value, int32_t dtype) {
    return dtype == SIGIL_MATRIX_FLOAT32 ? (double)(float)value : value;
}

static void store_float(sigil_matrix *matrix, int64_t index, double value) {
    if (matrix->dtype == SIGIL_MATRIX_FLOAT32) ((float *)(void *)matrix->data)[index] = (float)value;
    else ((double *)(void *)matrix->data)[index] = value;
}

static void refuse_step(const char *problem) {
    sigil_matrix_note note = {0};
    sigil_matrix_write(&note, "%s", problem);
    sigil_matrix_stop("matrix.arange", &note);
}

static sigil_matrix *float_range(double start, double stop, double step, int32_t dtype) {
    if (!isfinite(start) || !isfinite(stop) || !isfinite(step)) refuse_step("start, stop, and step must be finite");
    double wanted = ceil((stop - start) / step);
    /* The quotient is rounded, so it can count one element too many or too few. A count above 2**53 has no matrix. */
    int64_t count = wanted > 0x1p53 ? INT64_MAX : wanted > 0 ? (int64_t)wanted : 0;
#define IS_BEFORE_STOP(index)                                                            \
    (step > 0 ? rounded(start + (double)(index) * step, dtype) < stop                    \
              : rounded(start + (double)(index) * step, dtype) > stop)
    if (count != INT64_MAX && IS_BEFORE_STOP(count)) ++count;
    while (count != INT64_MAX && count > 0 && !IS_BEFORE_STOP(count - 1)) --count;
    sigil_matrix *result =
        sigil_matrix_allocate("matrix.arange", (sigil_matrix_dtype)dtype, 1, &count);
    for (int64_t index = 0; index < count; ++index) store_float(result, index, start + (double)index * step);
    return result;
}

/* `matrix.arange(start, stop, step)`: start, start + step, and so on, for as long as they are before stop. */
sigil_matrix *sigil_matrix_arange(const void *start, const void *stop, const void *step, int32_t dtype) {
    if (dtype == SIGIL_MATRIX_FLOAT32 || dtype == SIGIL_MATRIX_FLOAT64) {
        double by = read_float(step, dtype);
        if (by == 0) refuse_step("the step is 0");
        return float_range(read_float(start, dtype), read_float(stop, dtype), by, dtype);
    }
    int64_t first = sigil_matrix_read_integer(start, 0, dtype), last = sigil_matrix_read_integer(stop, 0, dtype);
    int64_t by = sigil_matrix_read_integer(step, 0, dtype);
    if (by == 0) refuse_step("the step is 0");
    uint64_t count = 0;
    if (by > 0 && first < last) count = ((uint64_t)last - (uint64_t)first - 1) / (uint64_t)by + 1;
    if (by < 0 && first > last) count = ((uint64_t)first - (uint64_t)last - 1) / (0 - (uint64_t)by) + 1;
    int64_t length = count > INT64_MAX ? INT64_MAX : (int64_t)count;
    sigil_matrix *result = sigil_matrix_allocate("matrix.arange", (sigil_matrix_dtype)dtype, 1, &length);
    for (int64_t index = 0; index < length; ++index) {
        int64_t value = (int64_t)((uint64_t)first + (uint64_t)index * (uint64_t)by);
        sigil_matrix_store_integer(result->data + (size_t)index * sigil_matrix_element_sizes[dtype],
                                   (sigil_matrix_dtype)dtype, value);
    }
    return result;
}

/* `matrix.linspace(start, stop, count)`, with both ends when there are two elements or more. */
sigil_matrix *sigil_matrix_linspace(const void *start, const void *stop, int64_t count, int32_t dtype) {
    double first = read_float(start, dtype), last = read_float(stop, dtype);
    sigil_matrix *result = sigil_matrix_allocate("matrix.linspace", (sigil_matrix_dtype)dtype, 1, &count);
    double parts = count > 1 ? (double)(count - 1) : 1, step = (last - first) / parts;
    if (isinf(step)) step = last / parts - first / parts; /* the distance is too large, but a part of it can fit */
    for (int64_t index = 0; index < count; ++index) {
        store_float(result, index, index != 0 && index == count - 1 ? last : first + (double)index * step);
    }
    return result;
}

/* `matrix.eye(size)`: ones on the diagonal of a square, and zeros around it. */
sigil_matrix *sigil_matrix_eye(int64_t size, int32_t dtype) {
    int64_t shape[] = {size, size};
    sigil_matrix *result = sigil_matrix_allocate("matrix.eye", (sigil_matrix_dtype)dtype, 2, shape);
    for (int64_t index = 0; index < size; ++index) {
        uint8_t *place = result->data + (size_t)(index * size + index) * sigil_matrix_element_sizes[dtype];
        if (dtype == SIGIL_MATRIX_BOOL) *place = 1;
        else sigil_matrix_store_integer(place, (sigil_matrix_dtype)dtype, 1);
    }
    return result;
}
