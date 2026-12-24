/* The matrix product and the transposition. */
#include "kernels.h"

/* Adds the product of a `rows` by `inner` and an `inner` by `columns` matrix to `out`. Every element of the result adds
 * its products from the first to the last. Returns the position in `out` that has no result, or -1. */
typedef int64_t (*product_kernel)(void *out, const void *left, const void *right, int64_t rows, int64_t inner,
                                  int64_t columns);

#define KERNEL(NAME, TYPE, BODY)                                                                              \
    static int64_t NAME(void *out, const void *left, const void *right, int64_t rows, int64_t inner,          \
                        int64_t columns) {                                                                    \
        const TYPE *a = left, *b = right;                                                                     \
        TYPE *result = out;                                                                                   \
        for (int64_t i = 0; i < rows; ++i, a += inner, result += columns) {                                   \
            if (columns == 1) {                                                                               \
                TYPE total = 0;                                                                               \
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

KERNEL(product_int8, int8_t, CHECKED_ADD_PRODUCT)
KERNEL(product_int32, int32_t, CHECKED_ADD_PRODUCT)
KERNEL(product_int64, int64_t, CHECKED_ADD_PRODUCT)
KERNEL(product_float32, float, ADD_PRODUCT)
KERNEL(product_float64, double, ADD_PRODUCT)

static const product_kernel KERNELS[] = {NULL,           product_int8,    product_int32,
                                         product_int64, product_float32, product_float64};

/* Returns NULL with a new matrix in `result`, or the code of the problem that the note explains. */
static const char *multiply(const sigil_matrix *left, const sigil_matrix *right, sigil_matrix **result,
                            sigil_matrix_note *note) {
    if (left->rank == 0 || right->rank == 0) {
        sigil_matrix_write(note, "a matrix with the shape [] has no axis to multiply over; use * for a number");
        return "shape";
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
        return "shape";
    }
    int64_t rank, size, shape[SIGIL_MATRIX_MAX_RANK];
    const char *problem = sigil_matrix_broadcast(left, left_batch, right, right_batch, &rank, shape, note);
    if (problem != NULL) return problem;
    int64_t batch_rank = rank;
    if (left->rank != 1) shape[rank++] = rows;
    if (right->rank != 1) shape[rank++] = columns;
    if ((problem = sigil_matrix_check_shape((sigil_matrix_dtype)left->dtype, rank, shape, &size, note)) != NULL) {
        return problem;
    }
    /* Every element starts as zero, which is also the result without an inner element. */
    sigil_matrix *output = sigil_matrix_try_allocate((sigil_matrix_dtype)left->dtype, rank, shape, size);
    if (output == NULL) return sigil_matrix_no_memory(rank, shape, note);
    *result = output;
    if (size == 0 || inner == 0) return NULL;

    int64_t left_steps[SIGIL_MATRIX_MAX_RANK], right_steps[SIGIL_MATRIX_MAX_RANK], index[SIGIL_MATRIX_MAX_RANK] = {0};
    sigil_matrix_steps(left, left_batch, rows * inner, batch_rank, left_steps);
    sigil_matrix_steps(right, right_batch, inner * columns, batch_rank, right_steps);
    size_t bytes = sigil_matrix_element_sizes[left->dtype];
    int64_t left_at = 0, right_at = 0;
    for (int64_t position = 0; position < size; position += rows * columns) {
        int64_t wrong = KERNELS[left->dtype](output->data + (size_t)position * bytes,
                                             left->data + (size_t)left_at * bytes,
                                             right->data + (size_t)right_at * bytes, rows, inner, columns);
        if (wrong >= 0) {
            sigil_matrix_write(note, "integer overflow at ");
            sigil_matrix_write_position(note, output, position + wrong);
            sigil_matrix_write(note, ": the sum of products does not fit in %s", sigil_matrix_dtype_names[left->dtype]);
            sigil_matrix_release(output);
            return "overflow";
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
    return NULL;
}

/* `left.matmul(right)`. */
sigil_matrix *sigil_matrix_matmul(const sigil_matrix *left, const sigil_matrix *right) {
    sigil_matrix_note note = {0};
    sigil_matrix *result = NULL;
    if (multiply(left, right, &result, &note) != NULL) sigil_matrix_stop("matrix.matmul", &note);
    return result;
}

/* `matrix.matmul(left, right)`, which gives a Result. */
void sigil_matrix_product(const sigil_string *name, const sigil_matrix *left, const sigil_matrix *right,
                          sigil_matrix_result *result) {
    sigil_matrix_note note = {0};
    sigil_matrix *value = NULL;
    const char *problem = multiply(left, right, &value, &note);
    if (problem != NULL) {
        sigil_matrix_fail(result, (const char *)sigil_string_bytes(name), problem, &note);
        return;
    }
    result->ok = 1;
    result->value = value;
}

#define COPY_ROW(TYPE)                                                                                          \
    for (int64_t i = 0; i < length; ++i) ((TYPE *)(void *)out)[i] = ((const TYPE *)(const void *)in)[i * step];

static void copy_row(uint8_t *out, const uint8_t *in, int64_t length, int64_t step, size_t bytes) {
    if (bytes == 1) {
        COPY_ROW(uint8_t)
    } else if (bytes == 4) {
        COPY_ROW(uint32_t)
    } else {
        COPY_ROW(uint64_t)
    }
}

/* A copy with the axes in reverse order. */
sigil_matrix *sigil_matrix_transpose(const sigil_matrix *source) {
    int64_t rank = source->rank, shape[SIGIL_MATRIX_MAX_RANK], steps[SIGIL_MATRIX_MAX_RANK] = {0};
    int64_t step = 1;
    for (int64_t axis = 0; axis < rank; ++axis) {
        shape[axis] = source->shape[rank - 1 - axis];
        steps[axis] = step;
        step *= shape[axis];
    }
    sigil_matrix *result =
        sigil_matrix_allocate("matrix.transpose", (sigil_matrix_dtype)source->dtype, rank, rank ? shape : NULL);
    if (source->size == 0) return result;
    size_t bytes = sigil_matrix_element_sizes[source->dtype];
    int64_t length = rank == 0 ? 1 : shape[rank - 1], from = 0, index[SIGIL_MATRIX_MAX_RANK] = {0};
    for (int64_t position = 0; position < source->size; position += length) {
        copy_row(result->data + (size_t)position * bytes, source->data + (size_t)from * bytes, length,
                 rank == 0 ? 1 : steps[rank - 1], bytes);
        for (int64_t axis = rank - 2; axis >= 0; --axis) {
            from += steps[axis];
            if (++index[axis] < shape[axis]) break;
            from -= steps[axis] * shape[axis];
            index[axis] = 0;
        }
    }
    return result;
}
