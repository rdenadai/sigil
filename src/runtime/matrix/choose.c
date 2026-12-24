/* Functions of the elements of several matrices that need more than two operands or a tolerance, with broadcasting. */
#include "kernels.h"

#include <math.h>

/* Computes one row of the result. An operand moves by one element for each step of `moves`. */
typedef void (*row_kernel)(uint8_t *out, const uint8_t *const *in, const int64_t *moves, int64_t length,
                           const double *limits);

static sigil_matrix *for_each_row(const char *name, uint8_t dtype, const sigil_matrix *const *operands, int count,
                                  row_kernel kernel, const double *limits) {
    sigil_matrix_note note = {0};
    int64_t rank = 0, shape[SIGIL_MATRIX_MAX_RANK] = {0};
    /* Only the shape of this one is read. */
    sigil_matrix *known = sigil_matrix_try_reserve(SIGIL_MATRIX_BOOL, 0, shape, 0);
    for (int side = 0; side < count; ++side) {
        if (known == NULL) sigil_abort_oom();
        const sigil_matrix *next = operands[side];
        if (sigil_matrix_broadcast(known, known->rank, next, next->rank, &rank, shape, &note) != MATRIX_FINE) {
            sigil_matrix_stop(name, &note);
        }
        sigil_matrix_release(known);
        known = sigil_matrix_try_reserve(SIGIL_MATRIX_BOOL, rank, shape, 0);
    }
    if (known == NULL) sigil_abort_oom();
    sigil_matrix_release(known);
    sigil_matrix *result = sigil_matrix_allocate(name, (sigil_matrix_dtype)dtype, rank, shape);
    if (result->size == 0) return result;

    int64_t steps[3][SIGIL_MATRIX_MAX_RANK] = {{0}}, index[SIGIL_MATRIX_MAX_RANK] = {0}, moves[3] = {0};
    const uint8_t *in[3] = {NULL};
    for (int side = 0; side < count; ++side) {
        sigil_matrix_steps(operands[side], operands[side]->rank, 1, rank, steps[side]);
        moves[side] = rank == 0 ? 0 : steps[side][rank - 1];
        in[side] = operands[side]->data;
    }
    int64_t length = rank == 0 ? 1 : shape[rank - 1];
    size_t bytes = sigil_matrix_element_sizes[dtype];
    for (int64_t position = 0; position < result->size; position += length) {
        kernel(result->data + (size_t)position * bytes, in, moves, length, limits);
        for (int64_t axis = rank - 2; axis >= 0; --axis) {
            int64_t turns = ++index[axis] < shape[axis] ? 1 : 1 - shape[axis];
            for (int side = 0; side < count; ++side) {
                in[side] += steps[side][axis] * turns * sigil_matrix_element_sizes[operands[side]->dtype];
            }
            if (turns == 1) break;
            index[axis] = 0;
        }
    }
    return result;
}

#define CHOOSE(NAME, TYPE)                                                                                   \
    static void NAME(uint8_t *out, const uint8_t *const *in, const int64_t *moves, int64_t length,           \
                     const double *limits) {                                                                 \
        const TYPE *a = (const void *)in[1], *b = (const void *)in[2];                                       \
        (void)limits;                                                                                        \
        for (int64_t i = 0; i < length; ++i) {                                                               \
            ((TYPE *)(void *)out)[i] = in[0][i * moves[0]] ? a[i * moves[1]] : b[i * moves[2]];              \
        }                                                                                                    \
    }

CHOOSE(choose_1, uint8_t)
CHOOSE(choose_4, uint32_t)
CHOOSE(choose_8, uint64_t)

/* `matrix.where(mask, first, second)`. */
sigil_matrix *sigil_matrix_where(const sigil_matrix *mask, const sigil_matrix *first, const sigil_matrix *second) {
    const sigil_matrix *operands[] = {mask, first, second};
    size_t bytes = sigil_matrix_element_sizes[first->dtype];
    row_kernel kernel = bytes == 1 ? choose_1 : bytes == 4 ? choose_4 : choose_8;
    return for_each_row("matrix.where", first->dtype, operands, 3, kernel, NULL);
}

static uint8_t is_close(double a, double b, double relative, double absolute) {
    if (a == b) return 1; /* also two equal infinities */
    if (isinf(a) || isinf(b)) return 0;
    double largest = fmax(fabs(a), fabs(b));
    return fabs(a - b) <= fmax(relative * largest, absolute); /* false for NaN */
}

#define CLOSE(NAME, TYPE)                                                                                    \
    static void NAME(uint8_t *out, const uint8_t *const *in, const int64_t *moves, int64_t length,           \
                     const double *limits) {                                                                 \
        const TYPE *a = (const void *)in[0], *b = (const void *)in[1];                                       \
        for (int64_t i = 0; i < length; ++i) {                                                               \
            out[i] = is_close((double)a[i * moves[0]], (double)b[i * moves[1]], limits[0], limits[1]);       \
        }                                                                                                    \
    }

CLOSE(close_float32, float)
CLOSE(close_float64, double)

/* `matrix.isclose(left, right, rtol, atol)`. */
sigil_matrix *sigil_matrix_isclose(const sigil_matrix *left, const sigil_matrix *right, double relative,
                                   double absolute) {
    if (!(relative >= 0) || !(absolute >= 0)) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "a tolerance must be 0 or more");
        sigil_matrix_stop("matrix.isclose", &note);
    }
    const sigil_matrix *operands[] = {left, right};
    const double limits[] = {relative, absolute};
    row_kernel kernel = left->dtype == SIGIL_MATRIX_FLOAT32 ? close_float32 : close_float64;
    return for_each_row("matrix.isclose", SIGIL_MATRIX_BOOL, operands, 2, kernel, limits);
}
