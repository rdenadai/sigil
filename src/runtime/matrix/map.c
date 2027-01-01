/* Functions of one element: signs, bounds, mathematics, tests, and conversions. */
#include "kernels.h"

#include <math.h>
#include <stdio.h>

static sigil_matrix *like(const char *operation, const sigil_matrix *source, int dtype) {
    return sigil_matrix_allocate(operation, (sigil_matrix_dtype)dtype, source->rank, source->shape);
}

/* signs */

#define FOR_EACH(TYPE, ASSIGN)                                       \
    {                                                                \
        const TYPE *a = (const void *)source->data;                  \
        TYPE *result = (void *)output->data;                         \
        for (; i < source->size; ++i) ASSIGN                         \
        break;                                                       \
    }
#define NEGATE_INTEGER                                                      \
    {                                                                       \
        if ((!absolute || a[i] < 0) && __builtin_sub_overflow(0, a[i], &result[i])) break; \
        if (absolute && a[i] >= 0) result[i] = a[i];                        \
    }

static sigil_matrix *negate(const char *operation, const sigil_matrix *source, int absolute) {
    sigil_matrix *output = like(operation, source, source->dtype);
    int64_t i = 0;
    switch (source->dtype) {
        /* Only `abs` gets here with bytes, which are their own. */
        case SIGIL_MATRIX_BYTE: FOR_EACH(uint8_t, result[i] = a[i];)
        case SIGIL_MATRIX_INT8: FOR_EACH(int8_t, NEGATE_INTEGER)
        case SIGIL_MATRIX_INT32: FOR_EACH(int32_t, NEGATE_INTEGER)
        case SIGIL_MATRIX_INT64: FOR_EACH(int64_t, NEGATE_INTEGER)
        case SIGIL_MATRIX_FLOAT32: FOR_EACH(float, result[i] = absolute ? __builtin_fabsf(a[i]) : -a[i];)
        default: FOR_EACH(double, result[i] = absolute ? __builtin_fabs(a[i]) : -a[i];)
    }
    if (i < source->size) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "integer overflow at ");
        sigil_matrix_write_position(&note, source, i);
        sigil_matrix_write(&note, ": the opposite of %" PRId64 " does not fit in %s",
                           sigil_matrix_read_integer(source->data, i, source->dtype),
                           sigil_matrix_dtype_names[source->dtype]);
        sigil_matrix_stop(operation, &note);
    }
    return output;
}

sigil_matrix *sigil_matrix_negate(const sigil_matrix *source) {
    return negate("matrix.negate", source, 0);
}

sigil_matrix *sigil_matrix_abs(const sigil_matrix *source) {
    return negate("matrix.abs", source, 1);
}

/* bounds */

#define CLIP(TYPE)                                                                        \
    {                                                                                     \
        const TYPE *a = (const void *)source->data;                                       \
        const TYPE low = *(const TYPE *)lower, high = *(const TYPE *)upper;               \
        TYPE *result = (void *)output->data;                                              \
        valid = low <= high; /* false when one of them is NaN */                          \
        for (int64_t i = 0; valid && i < source->size; ++i) {                             \
            result[i] = a[i] < low ? low : a[i] > high ? high : a[i]; /* NaN stays NaN */ \
        }                                                                                 \
        break;                                                                            \
    }

sigil_matrix *sigil_matrix_clip(const sigil_matrix *source, const void *lower, const void *upper) {
    sigil_matrix *output = like("matrix.clip", source, source->dtype);
    int valid;
    switch (source->dtype) {
        case SIGIL_MATRIX_BYTE: CLIP(uint8_t)
        case SIGIL_MATRIX_INT8: CLIP(int8_t)
        case SIGIL_MATRIX_INT32: CLIP(int32_t)
        case SIGIL_MATRIX_INT64: CLIP(int64_t)
        case SIGIL_MATRIX_FLOAT32: CLIP(float)
        default: CLIP(double)
    }
    if (!valid) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "the lower bound must not be above the upper one");
        sigil_matrix_stop("matrix.clip", &note);
    }
    return output;
}

/* mathematics */

/* In the order of MATRIX_FUNCTIONS in src/analyzer/matrix/methods.py. The result is the one of std.numbers.math: a
 * float32 goes through float64 and is rounded once. rint sends ties to the even integer. */
static const struct {
    const char *name;
    double (*apply)(double);
} FUNCTIONS[] = {
    {"matrix.sqrt", sqrt},   {"matrix.exp", exp},     {"matrix.expm1", expm1}, {"matrix.log", log},
    {"matrix.log1p", log1p}, {"matrix.log2", log2},   {"matrix.log10", log10}, {"matrix.sin", sin},
    {"matrix.cos", cos},     {"matrix.tan", tan},     {"matrix.asin", asin},   {"matrix.acos", acos},
    {"matrix.atan", atan},   {"matrix.floor", floor}, {"matrix.ceil", ceil},   {"matrix.trunc", trunc},
    {"matrix.round", rint},
};

sigil_matrix *sigil_matrix_map(int32_t function, const sigil_matrix *source) {
    sigil_matrix *output = like(FUNCTIONS[function].name, source, source->dtype);
    double (*const apply)(double) = FUNCTIONS[function].apply;
    if (source->dtype == SIGIL_MATRIX_FLOAT32) {
        const float *a = (const void *)source->data;
        for (int64_t i = 0; i < source->size; ++i) ((float *)(void *)output->data)[i] = (float)apply((double)a[i]);
    } else {
        const double *a = (const void *)source->data;
        for (int64_t i = 0; i < source->size; ++i) ((double *)(void *)output->data)[i] = apply(a[i]);
    }
    return output;
}

sigil_matrix *sigil_matrix_pow(const sigil_matrix *source, double exponent) {
    sigil_matrix *output = like("matrix.pow", source, source->dtype);
    if (source->dtype == SIGIL_MATRIX_FLOAT32) {
        const float *a = (const void *)source->data;
        for (int64_t i = 0; i < source->size; ++i) {
            ((float *)(void *)output->data)[i] = (float)pow((double)a[i], exponent);
        }
    } else {
        const double *a = (const void *)source->data;
        for (int64_t i = 0; i < source->size; ++i) ((double *)(void *)output->data)[i] = pow(a[i], exponent);
    }
    return output;
}

/* tests */

#define TEST(TYPE)                                                                                               \
    {                                                                                                            \
        const TYPE *a = (const void *)source->data;                                                              \
        for (int64_t i = 0; i < source->size; ++i) output->data[i] = finite ? a[i] - a[i] == 0 : a[i] != a[i];   \
    }

/* `matrix.is_finite(source)`, or `matrix.is_nan(source)`. */
sigil_matrix *sigil_matrix_test(const sigil_string *name, uint8_t finite, const sigil_matrix *source) {
    sigil_matrix *output = like((const char *)sigil_string_bytes(name), source, SIGIL_MATRIX_BOOL);
    if (source->dtype == SIGIL_MATRIX_FLOAT32) TEST(float)
    else TEST(double)
    return output;
}

sigil_matrix *sigil_matrix_negated(const sigil_matrix *mask) {
    sigil_matrix *output = like("matrix.negated", mask, SIGIL_MATRIX_BOOL);
    for (int64_t i = 0; i < mask->size; ++i) output->data[i] = mask->data[i] ^ 1;
    return output;
}

/* conversion */

/* Stores a float as another type. Returns 0 when an integer type cannot hold it, or when float32 has no finite value
 * for it. A float32 is the nearest one, as in `float32(value)`. */
static int store_float(uint8_t *place, sigil_matrix_dtype kind, double value) {
    if (kind == SIGIL_MATRIX_FLOAT64) {
        *(double *)(void *)place = value;
        return 1;
    }
    if (kind == SIGIL_MATRIX_FLOAT32) {
        *(float *)(void *)place = (float)value;
        return !isinf(*(float *)(void *)place) || isinf(value);
    }
    /* Both limits are powers of two, so they are exact. NaN is not in the range. */
    if (!(value >= -0x1p63 && value < 0x1p63) || trunc(value) != value) return 0;
    return sigil_matrix_store_integer(place, kind, (int64_t)value);
}

void sigil_matrix_convert(const sigil_matrix *source, int32_t dtype, sigil_matrix_result *result) {
    sigil_matrix_note note = {0};
    int64_t size;
    sigil_matrix_problem problem =
        sigil_matrix_check_shape((sigil_matrix_dtype)dtype, source->rank, source->shape, &size, &note);
    sigil_matrix *output = NULL;
    if (problem == MATRIX_FINE) {
        output = sigil_matrix_try_reserve((sigil_matrix_dtype)dtype, source->rank, source->shape, size);
        if (output == NULL) problem = sigil_matrix_no_memory(source->rank, source->shape, &note);
    }
    if (problem != MATRIX_FINE) {
        sigil_matrix_fail(result, "matrix.convert", problem, &note);
        return;
    }
    int floating = source->dtype == SIGIL_MATRIX_FLOAT32 || source->dtype == SIGIL_MATRIX_FLOAT64;
    size_t step = sigil_matrix_element_sizes[dtype];
    for (int64_t i = 0; i < size; ++i) {
        uint8_t *place = output->data + (size_t)i * step;
        double value = 0;
        if (floating) {
            value = source->dtype == SIGIL_MATRIX_FLOAT32 ? (double)((const float *)(const void *)source->data)[i]
                                                          : ((const double *)(const void *)source->data)[i];
            if (store_float(place, (sigil_matrix_dtype)dtype, value)) continue;
        } else if (sigil_matrix_store_integer(place, (sigil_matrix_dtype)dtype,
                                              sigil_matrix_read_integer(source->data, i, source->dtype))) {
            continue;
        }
        char text[SIGIL_FLOAT_TEXT_SIZE];
        if (floating) sigil_float_text(text, value, source->dtype == SIGIL_MATRIX_FLOAT32);
        else snprintf(text, sizeof(text), "%" PRId64, sigil_matrix_read_integer(source->data, i, source->dtype));
        sigil_matrix_write(&note, "the value %s at ", text);
        sigil_matrix_write_position(&note, source, i);
        sigil_matrix_write(&note, dtype == SIGIL_MATRIX_FLOAT32 && floating ? " is out of range for %s"
                                                                          : " has no exact %s",
                           sigil_matrix_dtype_names[dtype]);
        sigil_matrix_release(output);
        sigil_matrix_fail(result, "matrix.convert", MATRIX_CONVERSION, &note);
        return;
    }
    result->ok = 1;
    result->value = output;
}
