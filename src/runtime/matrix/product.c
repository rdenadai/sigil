/* The matrix product. */
#include "kernels.h"

/* Adds the product of a `rows` by `inner` and an `inner` by `columns` matrix to `out`. Every element of the result adds
 * its products from the first to the last. Returns the position in `out` that has no result, or -1. */
typedef int64_t (*product_kernel)(void *out, const void *left, const void *right, int64_t rows, int64_t inner,
                                  int64_t columns);

/* The elements of the operands have TYPE, and those of the result TOTAL. */
#define KERNEL(NAME, TYPE, TOTAL, BODY)                                                                       \
    static int64_t NAME(void *out, const void *left, const void *right, int64_t rows, int64_t inner,          \
                        int64_t columns) {                                                                    \
        const TYPE *a = left, *b = right;                                                                     \
        TOTAL *result = out;                                                                                  \
        for (int64_t i = 0; i < rows; ++i, a += inner, result += columns) {                                   \
            if (columns == 1) {                                                                               \
                TOTAL total = 0;                                                                              \
                for (int64_t k = 0; k < inner; ++k) BODY(total, a[k], b[k], i)                                \
                *result = total;                                                                              \
                continue;                                                                                     \
            }                                                                                                 \
            /* The rows of `right` lie next to each other in memory, and its columns do not. */               \
            for (int64_t k = 0; k < inner; ++k) {                                                             \
                const TYPE *row = b + k * columns;                                                            \
                for (int64_t j = 0; j < columns; ++j) BODY(result[j], a[k], row[j], i * columns + j)          \
            }                                                                                                 \
        }                                                                                                     \
        return -1;                                                                                            \
    }

#define ADD_PRODUCT(total, x, y, at) total += (x) * (y);
#define CHECKED_ADD_PRODUCT(total, x, y, at)                                                                    \
    {                                                                                                           \
        __typeof__(total) one;                                                                                  \
        if (__builtin_mul_overflow(x, y, &one) || __builtin_add_overflow(total, one, &total)) return at;        \
    }

KERNEL(product_int8, int8_t, int8_t, CHECKED_ADD_PRODUCT)
KERNEL(product_int32, int32_t, int32_t, CHECKED_ADD_PRODUCT)
KERNEL(product_int64, int64_t, int64_t, CHECKED_ADD_PRODUCT)
KERNEL(product_float32, float, float, ADD_PRODUCT)
KERNEL(product_float64, double, double, ADD_PRODUCT)
/* Bytes multiply in int32: an inner length of 33025 cannot overflow. */
KERNEL(product_byte, uint8_t, int32_t, CHECKED_ADD_PRODUCT)

static const product_kernel KERNELS[] = {NULL,           product_int8,    product_int32, product_int64,
                                         product_float32, product_float64, product_byte};

/* Returns MATRIX_FINE with a new matrix in `result`, or the problem that the note explains. */
static sigil_matrix_problem multiply(const sigil_matrix *left, const sigil_matrix *right, sigil_matrix **result,
                                     sigil_matrix_note *note) {
    if (left->rank == 0 || right->rank == 0) {
        sigil_matrix_write(note, "a matrix with the shape [] has no axis to multiply over; use * for a number");
        return MATRIX_SHAPE;
    }
    /* A vector is one row on the left and one column on the right, and that axis is not in the result. */
    int64_t left_batch = left->rank > 2 ? left->rank - 2 : 0, right_batch = right->rank > 2 ? right->rank - 2 : 0;
    int64_t rows = left->rank == 1 ? 1 : left->shape[left->rank - 2], inner = left->shape[left->rank - 1];
    int64_t columns = right->rank == 1 ? 1 : right->shape[right->rank - 1];
    int64_t height = right->rank == 1 ? right->shape[0] : right->shape[right->rank - 2];
    if (inner != height) {
        sigil_matrix_write(note, "the shapes ");
        sigil_matrix_write_shape(note, left->rank, left->shape);
        sigil_matrix_write(note, " and ");
        sigil_matrix_write_shape(note, right->rank, right->shape);
        sigil_matrix_write(note, " do not fit together: a row of the first has length %" PRId64
                                 " and a column of the second %" PRId64, inner, height);
        return MATRIX_SHAPE;
    }
    int64_t rank, size, shape[SIGIL_MATRIX_MAX_RANK];
    sigil_matrix_problem problem = sigil_matrix_broadcast(left, left_batch, right, right_batch, &rank, shape, note);
    if (problem != MATRIX_FINE) return problem;
    int64_t batch_rank = rank;
    sigil_matrix_dtype dtype = left->dtype == SIGIL_MATRIX_BYTE ? SIGIL_MATRIX_INT32 : (sigil_matrix_dtype)left->dtype;
    if (left->rank != 1) shape[rank++] = rows;
    if (right->rank != 1) shape[rank++] = columns;
    problem = sigil_matrix_check_shape(dtype, rank, shape, &size, note);
    if (problem != MATRIX_FINE) return problem;
    /* Every element starts as zero, which is also the result without an inner element. */
    sigil_matrix *output = sigil_matrix_try_allocate(dtype, rank, shape, size);
    if (output == NULL) return sigil_matrix_no_memory(rank, shape, note);
    *result = output;
    if (size == 0 || inner == 0) return MATRIX_FINE;

    int64_t left_steps[SIGIL_MATRIX_MAX_RANK], right_steps[SIGIL_MATRIX_MAX_RANK], index[SIGIL_MATRIX_MAX_RANK] = {0};
    sigil_matrix_steps(left, left_batch, rows * inner, batch_rank, left_steps);
    sigil_matrix_steps(right, right_batch, inner * columns, batch_rank, right_steps);
    size_t bytes = sigil_matrix_element_sizes[left->dtype], out = sigil_matrix_element_sizes[dtype];
    int64_t left_at = 0, right_at = 0;
    for (int64_t position = 0; position < size; position += rows * columns) {
        int64_t wrong = KERNELS[left->dtype](output->data + (size_t)position * out,
                                             left->data + (size_t)left_at * bytes,
                                             right->data + (size_t)right_at * bytes, rows, inner, columns);
        if (wrong >= 0) {
            sigil_matrix_write(note, "integer overflow at ");
            sigil_matrix_write_position(note, output, position + wrong);
            sigil_matrix_write(note, ": the sum of products does not fit in %s", sigil_matrix_dtype_names[dtype]);
            sigil_matrix_release(output);
            return MATRIX_OVERFLOW;
        }
        for (int64_t axis = batch_rank - 1; axis >= 0; --axis) {
            left_at += left_steps[axis];
            right_at += right_steps[axis];
            if (++index[axis] < shape[axis]) break;
            left_at -= left_steps[axis] * shape[axis];
            right_at -= right_steps[axis] * shape[axis];
            index[axis] = 0;
        }
    }
    return MATRIX_FINE;
}

/* `left.matmul(right)`. */
sigil_matrix *sigil_matrix_matmul(const sigil_matrix *left, const sigil_matrix *right) {
    sigil_matrix_note note = {0};
    sigil_matrix *result = NULL;
    if (multiply(left, right, &result, &note) != MATRIX_FINE) sigil_matrix_stop("matrix.matmul", &note);
    return result;
}

/* `matrix.matmul(left, right)`, which gives a Result. */
void sigil_matrix_product(const sigil_string *name, const sigil_matrix *left, const sigil_matrix *right,
                          sigil_matrix_result *result) {
    sigil_matrix_note note = {0};
    sigil_matrix *value = NULL;
    sigil_matrix_problem problem = multiply(left, right, &value, &note);
    if (problem != MATRIX_FINE) {
        sigil_matrix_fail(result, (const char *)sigil_string_bytes(name), problem, &note);
        return;
    }
    result->ok = 1;
    result->value = value;
}
