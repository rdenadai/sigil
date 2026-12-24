/* Arithmetic on every element, with broadcasting. */
#if defined(__GNUC__) && !defined(__clang__)
/* A build without --optimize compiles the runtime without optimizations, and these loops would then be slower than the
 * same loops in Sigil. The results stay the same: every operation is rounded on its own, on every processor. */
#pragma GCC optimize("O3", "no-strict-aliasing", "fp-contract=off")
#endif

#include "matrix.h"

#include <inttypes.h>

/* In the order of MATRIX_OPERATIONS in src/analyzer/matrix/operators.py. */
typedef enum { ADD, SUBTRACT, MULTIPLY, DIVIDE } operation;

static const char *const SYMBOLS[] = {"+", "-", "*", "/"};

/* broadcasting */

const char *sigil_matrix_broadcast(const sigil_matrix *left, int64_t left_rank, const sigil_matrix *right,
                                   int64_t right_rank, int64_t *rank, int64_t *shape, sigil_matrix_note *note) {
    *rank = left_rank > right_rank ? left_rank : right_rank;
    for (int64_t axis = 0; axis < *rank; ++axis) {
        /* Shapes line up at their last axis, and a missing one counts as 1. */
        int64_t first = axis - (*rank - left_rank), second = axis - (*rank - right_rank);
        int64_t one = first < 0 ? 1 : left->shape[first], other = second < 0 ? 1 : right->shape[second];
        if (one != other && one != 1 && other != 1) {
            sigil_matrix_write(note, "the shapes ");
            sigil_matrix_write_shape(note, left->rank, left->shape);
            sigil_matrix_write(note, " and ");
            sigil_matrix_write_shape(note, right->rank, right->shape);
            sigil_matrix_write(note, " do not fit together: axis %" PRId64 " of the result would need length %" PRId64
                                     " and %" PRId64, axis, one, other);
            return "shape";
        }
        shape[axis] = one == 1 ? other : one;
    }
    return NULL;
}

void sigil_matrix_steps(const sigil_matrix *matrix, int64_t axes, int64_t unit, int64_t rank, int64_t *steps) {
    int64_t step = unit;
    for (int64_t axis = rank - 1; axis >= 0; --axis) {
        int64_t own = axis - (rank - axes);
        int64_t length = own < 0 ? 1 : matrix->shape[own];
        steps[axis] = length == 1 ? 0 : step;
        step *= length;
    }
}

/* kernels
 *
 * Each one computes `count` elements and returns how many it finished: fewer mean that the next one has no result.
 * An operand moves by one element or, when it is broadcast, not at all. The output can be one of the operands. */

typedef int64_t (*binary_kernel)(void *out, const void *left, const void *right, int left_moves, int right_moves,
                                 int64_t count);

/* One loop for each case, so that the C compiler can use vector instructions. */
#define FOR_EACH_PAIR(BODY)                                    \
    if (left_moves && right_moves) {                           \
        for (int64_t i = 0; i < count; ++i) BODY(a[i], b[i])   \
    } else if (left_moves) {                                   \
        for (int64_t i = 0; i < count; ++i) BODY(a[i], *b)     \
    } else {                                                   \
        for (int64_t i = 0; i < count; ++i) BODY(*a, b[i])     \
    }

#define KERNEL(NAME, RESULT, TYPE, BODY)                                                                          \
    static int64_t NAME(void *out, const void *left, const void *right, int left_moves, int right_moves,          \
                        int64_t count) {                                                                          \
        RESULT *result = out;                                                                                     \
        const TYPE *a = left, *b = right;                                                                         \
        FOR_EACH_PAIR(BODY)                                                                                       \
        return count;                                                                                             \
    }

#define PLUS(x, y) result[i] = (x) + (y);
#define MINUS(x, y) result[i] = (x) - (y);
#define TIMES(x, y) result[i] = (x) * (y);
#define OVER(x, y) result[i] = (x) / (y);
/* The output can be an operand, which the error message still reads, so a wrong value is not written. */
#define CHECKED(COMPUTE, x, y)                 \
    {                                          \
        __typeof__(*result) value;             \
        if (COMPUTE(x, y, &value)) return i;   \
        result[i] = value;                     \
    }
#define CHECKED_PLUS(x, y) CHECKED(__builtin_add_overflow, x, y)
#define CHECKED_MINUS(x, y) CHECKED(__builtin_sub_overflow, x, y)
#define CHECKED_TIMES(x, y) CHECKED(__builtin_mul_overflow, x, y)
#define QUOTIENT(x, y) result[i] = (double)(x) / (double)(y);
#define EXACT_QUOTIENT(x, y)                                                     \
    {                                                                            \
        if (!sigil_matrix_is_exact(x, 53) || !sigil_matrix_is_exact(y, 53)) return i; \
        result[i] = (double)(x) / (double)(y);                                   \
    }

KERNEL(add_int8, int8_t, int8_t, CHECKED_PLUS)
KERNEL(add_int32, int32_t, int32_t, CHECKED_PLUS)
KERNEL(add_int64, int64_t, int64_t, CHECKED_PLUS)
KERNEL(add_float32, float, float, PLUS)
KERNEL(add_float64, double, double, PLUS)
KERNEL(subtract_int8, int8_t, int8_t, CHECKED_MINUS)
KERNEL(subtract_int32, int32_t, int32_t, CHECKED_MINUS)
KERNEL(subtract_int64, int64_t, int64_t, CHECKED_MINUS)
KERNEL(subtract_float32, float, float, MINUS)
KERNEL(subtract_float64, double, double, MINUS)
KERNEL(multiply_int8, int8_t, int8_t, CHECKED_TIMES)
KERNEL(multiply_int32, int32_t, int32_t, CHECKED_TIMES)
KERNEL(multiply_int64, int64_t, int64_t, CHECKED_TIMES)
KERNEL(multiply_float32, float, float, TIMES)
KERNEL(multiply_float64, double, double, TIMES)
KERNEL(divide_int8, double, int8_t, QUOTIENT)
KERNEL(divide_int32, double, int32_t, QUOTIENT)
KERNEL(divide_int64, double, int64_t, EXACT_QUOTIENT)
KERNEL(divide_float32, float, float, OVER)
KERNEL(divide_float64, double, double, OVER)

/* By operation and element type. The compiler rejects arithmetic on bool. */
static const binary_kernel KERNELS[][6] = {
    {NULL, add_int8, add_int32, add_int64, add_float32, add_float64},
    {NULL, subtract_int8, subtract_int32, subtract_int64, subtract_float32, subtract_float64},
    {NULL, multiply_int8, multiply_int32, multiply_int64, multiply_float32, multiply_float64},
    {NULL, divide_int8, divide_int32, divide_int64, divide_float32, divide_float64},
};

/* operators */

static int is_float(uint8_t dtype) {
    return dtype == SIGIL_MATRIX_FLOAT32 || dtype == SIGIL_MATRIX_FLOAT64;
}

static const char *explain(operation kind, const sigil_matrix *result, int64_t position, const sigil_matrix *left,
                           int64_t left_at, const sigil_matrix *right, int64_t right_at, sigil_matrix_note *note) {
    int64_t x = sigil_matrix_read_integer(left->data, left_at, left->dtype);
    int64_t y = sigil_matrix_read_integer(right->data, right_at, right->dtype);
    if (kind == DIVIDE) {
        sigil_matrix_write(note, "the value %" PRId64, sigil_matrix_is_exact(x, 53) ? y : x);
    } else {
        sigil_matrix_write(note, "integer overflow");
    }
    sigil_matrix_write(note, " at ");
    sigil_matrix_write_position(note, result, position);
    if (kind == DIVIDE) {
        sigil_matrix_write(note, " has no exact float64");
        return "conversion";
    }
    sigil_matrix_write(note, ": %" PRId64 " %s %" PRId64 " does not fit in %s", x, SYMBOLS[kind], y,
                       sigil_matrix_dtype_names[left->dtype]);
    return "overflow";
}

/* An operand that only this expression holds gives its storage to the result. */
static int can_reuse(const sigil_matrix *operand, uint8_t dtype, int64_t rank, const int64_t *shape) {
    return operand->refcount == 1 && !operand->frozen && operand->dtype == dtype && operand->rank == rank &&
           memcmp(operand->shape, shape, (size_t)rank * sizeof(int64_t)) == 0;
}

/* Returns NULL with a new reference in `result`, or the code of the problem that the note explains. */
static const char *combine(operation kind, sigil_matrix *left, sigil_matrix *right, int reuse, sigil_matrix **result,
                           sigil_matrix_note *note) {
    int64_t rank, size, shape[SIGIL_MATRIX_MAX_RANK];
    uint8_t dtype = kind == DIVIDE && !is_float(left->dtype) ? SIGIL_MATRIX_FLOAT64 : left->dtype;
    const char *problem = sigil_matrix_broadcast(left, left->rank, right, right->rank, &rank, shape, note);
    if (problem == NULL) problem = sigil_matrix_check_shape(dtype, rank, shape, &size, note);
    if (problem != NULL) return problem;
    sigil_matrix *output = NULL;
    if (reuse && can_reuse(left, dtype, rank, shape)) output = left;
    else if (reuse && can_reuse(right, dtype, rank, shape)) output = right;
    if (output != NULL) ++output->refcount;
    else if ((output = sigil_matrix_try_reserve(dtype, rank, shape, size)) == NULL) {
        return sigil_matrix_no_memory(rank, shape, note);
    }
    *result = output;
    if (size == 0) return NULL;

    /* Neighbouring axes that each operand walks through in one run are one axis, so most calls are a single loop. */
    int64_t lengths[SIGIL_MATRIX_MAX_RANK] = {1}, left_steps[SIGIL_MATRIX_MAX_RANK], right_steps[SIGIL_MATRIX_MAX_RANK];
    int64_t left_run[SIGIL_MATRIX_MAX_RANK] = {0}, right_run[SIGIL_MATRIX_MAX_RANK] = {0};
    sigil_matrix_steps(left, left->rank, 1, rank, left_steps);
    sigil_matrix_steps(right, right->rank, 1, rank, right_steps);
    int64_t axes = 0; /* `lengths` starts at the last axis */
    for (int64_t axis = rank - 1; axis >= 0; --axis) {
        if (shape[axis] == 1) continue;
        if (axes != 0 && left_steps[axis] == left_run[axes - 1] * lengths[axes - 1] &&
            right_steps[axis] == right_run[axes - 1] * lengths[axes - 1]) {
            lengths[axes - 1] *= shape[axis];
            continue;
        }
        lengths[axes] = shape[axis];
        left_run[axes] = left_steps[axis];
        right_run[axes++] = right_steps[axis];
    }
    binary_kernel kernel = KERNELS[kind][left->dtype];
    size_t in = sigil_matrix_element_sizes[left->dtype], out = sigil_matrix_element_sizes[dtype];
    int64_t index[SIGIL_MATRIX_MAX_RANK] = {0}, left_at = 0, right_at = 0;
    for (int64_t position = 0; position < size;) {
        int64_t done = kernel(output->data + (size_t)position * out, left->data + (size_t)left_at * in,
                              right->data + (size_t)right_at * in, left_run[0] != 0, right_run[0] != 0, lengths[0]);
        if (done != lengths[0]) {
            problem = explain(kind, output, position + done, left, left_at + (left_run[0] != 0 ? done : 0), right,
                              right_at + (right_run[0] != 0 ? done : 0), note);
            sigil_matrix_release(output);
            return problem;
        }
        position += done;
        for (int64_t axis = 1; axis < axes; ++axis) {
            left_at += left_run[axis];
            right_at += right_run[axis];
            if (++index[axis] < lengths[axis]) break;
            left_at -= left_run[axis] * lengths[axis];
            right_at -= right_run[axis] * lengths[axis];
            index[axis] = 0;
        }
    }
    return NULL;
}

/* `left + right`. A NULL operand stands for the number at `scalar`, which has the element type of the other one. The
 * caller holds one reference to each operand, so a count of 1 means that nothing else can see it. */
sigil_matrix *sigil_matrix_operate(int32_t kind, sigil_matrix *left, sigil_matrix *right, uint8_t *scalar) {
    static const char *const names[] = {"matrix +", "matrix -", "matrix *", "matrix /"};
    const sigil_matrix *known = left != NULL ? left : right;
    sigil_matrix number = {.refcount = 2, .size = 1, .dtype = known->dtype, .data = scalar};
    sigil_matrix_note note = {0};
    sigil_matrix *result;
    if (combine((operation)kind, left != NULL ? left : &number, right != NULL ? right : &number, 1, &result, &note)) {
        sigil_matrix_stop(names[kind], &note);
    }
    return result;
}

/* `matrix.add(left, right)` and the others, which give a Result. */
void sigil_matrix_combine(const sigil_string *name, int32_t kind, sigil_matrix *left, sigil_matrix *right,
                          sigil_matrix_result *result) {
    sigil_matrix_note note = {0};
    sigil_matrix *value;
    const char *problem = combine((operation)kind, left, right, 0, &value, &note);
    if (problem != NULL) {
        sigil_matrix_fail(result, (const char *)sigil_string_bytes(name), problem, &note);
        return;
    }
    result->ok = 1;
    result->value = value;
}

/* one operand */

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
    sigil_matrix *output =
        sigil_matrix_allocate(operation, (sigil_matrix_dtype)source->dtype, source->rank, source->shape);
    int64_t i = 0;
    switch (source->dtype) {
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
