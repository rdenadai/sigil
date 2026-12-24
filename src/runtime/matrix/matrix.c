/* The storage of Matrix[T]: creation, element access, copies, and equality. */
#include "matrix.h"

#include "../lists_internal.h"

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>

static const uint8_t ELEMENT_SIZES[] = {1, 1, 4, 8, 4, 8, 1};

void sigil_matrix_error(const char *operation, const char *format, ...) {
    va_list arguments;
    fprintf(stderr, "Runtime error: %s: ", operation);
    va_start(arguments, format);
    vfprintf(stderr, format, arguments);
    va_end(arguments);
}

void sigil_matrix_put_shape(int64_t rank, const int64_t *shape) {
    fputc('[', stderr);
    for (int64_t axis = 0; axis < rank; ++axis) fprintf(stderr, axis == 0 ? "%" PRId64 : ", %" PRId64, shape[axis]);
    fputc(']', stderr);
}

void sigil_matrix_stop(void) {
    fputc('\n', stderr);
    exit(1);
}

/* creation */

/* The bytes of the elements. The product leaves out dimensions of zero, so the offset of every axis fits too. */
static size_t checked_bytes(const char *operation, sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape,
                            int64_t *size) {
    uint64_t bytes = ELEMENT_SIZES[dtype];
    *size = 1;
    if (rank > SIGIL_MATRIX_MAX_RANK) {
        sigil_matrix_error(operation, "a matrix has at most %d dimensions, not %" PRId64, SIGIL_MATRIX_MAX_RANK, rank);
        sigil_matrix_stop();
    }
    for (int64_t axis = 0; axis < rank; ++axis) {
        if (shape[axis] < 0) {
            sigil_matrix_error(operation, "dimension %" PRId64 " of the shape is negative: ", axis);
            sigil_matrix_put_shape(rank, shape);
            sigil_matrix_stop();
        }
        if (shape[axis] != 0 && bytes > (uint64_t)PTRDIFF_MAX / (uint64_t)shape[axis]) {
            sigil_matrix_error(operation, "too many elements for the shape ");
            sigil_matrix_put_shape(rank, shape);
            sigil_matrix_stop();
        }
        if (shape[axis] != 0) bytes *= (uint64_t)shape[axis];
        if (shape[axis] == 0) *size = 0;
    }
    if (*size == 0) return 0;
    *size = (int64_t)(bytes / ELEMENT_SIZES[dtype]);
    return (size_t)bytes;
}

sigil_matrix *sigil_matrix_allocate(const char *operation, sigil_matrix_dtype dtype, int64_t rank,
                                    const int64_t *shape) {
    int64_t size;
    size_t bytes = checked_bytes(operation, dtype, rank, shape, &size);
    size_t header = (sizeof(sigil_matrix) + (size_t)rank * sizeof(int64_t) + 15) & ~(size_t)15;
    sigil_matrix *matrix = bytes > SIZE_MAX - header ? NULL : calloc(1, header + bytes);
    if (matrix == NULL) {
        sigil_matrix_error(operation, "not enough memory for the shape ");
        sigil_matrix_put_shape(rank, shape);
        sigil_matrix_stop();
    }
    matrix->refcount = 1;
    matrix->rank = rank;
    matrix->size = size;
    matrix->dtype = (uint8_t)dtype;
    matrix->data = (uint8_t *)matrix + header;
    if (rank != 0) memcpy(matrix->shape, shape, (size_t)rank * sizeof(int64_t));
    return matrix;
}

static size_t data_bytes(const sigil_matrix *matrix) {
    return (size_t)matrix->size * ELEMENT_SIZES[matrix->dtype];
}

static sigil_matrix *from_list(const sigil_string *operation, const sigil_list *shape, int32_t dtype) {
    return sigil_matrix_allocate((const char *)sigil_string_bytes(operation), (sigil_matrix_dtype)dtype,
                                 (int64_t)shape->length, (const int64_t *)shape->data);
}

sigil_matrix *sigil_matrix_fill(const sigil_string *operation, const sigil_list *shape, const void *value,
                                int32_t dtype) {
    sigil_matrix *matrix = from_list(operation, shape, dtype);
    size_t step = ELEMENT_SIZES[dtype];
    for (int64_t index = 0; index < matrix->size; ++index) memcpy(matrix->data + (size_t)index * step, value, step);
    return matrix;
}

/* `one` is 0 for a matrix of zeros and 1 for one of ones. */
sigil_matrix *sigil_matrix_create(const sigil_string *operation, const sigil_list *shape, int32_t one, int32_t dtype) {
    if (!one) return from_list(operation, shape, dtype);
    const int8_t byte = 1;
    const int64_t integer = 1;
    const int32_t small = 1;
    const float single = 1;
    const double wide = 1;
    const void *values[] = {&byte, &byte, &small, &integer, &single, &wide};
    return sigil_matrix_fill(operation, shape, values[dtype], dtype);
}

sigil_matrix *sigil_matrix_literal(int32_t dtype, int64_t rank, const int64_t *shape, const void *values) {
    sigil_matrix *matrix = sigil_matrix_allocate("m![]", (sigil_matrix_dtype)dtype, rank, shape);
    if (matrix->size != 0) memcpy(matrix->data, values, data_bytes(matrix));
    return matrix;
}

/* ownership */

void sigil_matrix_retain(sigil_matrix *matrix) {
    if (matrix != NULL) ++matrix->refcount;
}

void sigil_matrix_release(sigil_matrix *matrix) {
    if (matrix != NULL && --matrix->refcount == 0) free(matrix);
}

sigil_matrix *sigil_matrix_copy(const sigil_matrix *source) {
    sigil_matrix *copy =
        sigil_matrix_allocate("matrix.copy", (sigil_matrix_dtype)source->dtype, source->rank, source->shape);
    memcpy(copy->data, source->data, data_bytes(source));
    return copy;
}

uint8_t sigil_matrix_freeze(sigil_matrix *matrix) {
    if (matrix != NULL) matrix->frozen = 1;
    return matrix != NULL;
}

/* The copy that a record or a tuple keeps. A frozen matrix never changes, so it can be shared. */
sigil_matrix *sigil_matrix_copy_frozen(sigil_matrix *source) {
    if (source == NULL) return NULL;
    if (source->frozen) {
        sigil_matrix_retain(source);
        return source;
    }
    sigil_matrix *copy = sigil_matrix_copy(source);
    copy->frozen = 1;
    return copy;
}

/* element access */

/* Explains why `count` indices do not select an element, and stops the program. The compiler tests the indices in
 * place and only calls this when one of them is wrong. */
void sigil_matrix_access_error(const sigil_matrix *matrix, const int64_t *indices, int64_t count, uint8_t write) {
    const char *operation = write ? "matrix.set" : "matrix.get";
    if (write && sigil_refuse_frozen(matrix->frozen, "matrix")) exit(1);
    if (count != matrix->rank) {
        sigil_matrix_error(operation, "got %" PRId64 " %s for the shape ", count, count == 1 ? "index" : "indices");
        sigil_matrix_put_shape(matrix->rank, matrix->shape);
        sigil_matrix_stop();
    }
    int64_t axis = 0;
    while (axis < count && indices[axis] >= 0 && indices[axis] < matrix->shape[axis]) ++axis;
    sigil_matrix_error(operation, "index %" PRId64 " out of range for axis %" PRId64 " with length %" PRId64,
                       axis < count ? indices[axis] : 0, axis, axis < count ? matrix->shape[axis] : 0);
    sigil_matrix_stop();
}

/* The address of an element whose indices are in a list that the program built. */
void *sigil_matrix_element(const sigil_matrix *matrix, const sigil_list *indices, uint8_t write) {
    const int64_t *values = (const int64_t *)indices->data;
    int64_t count = (int64_t)indices->length;
    int64_t offset = 0;
    uint8_t valid = count == matrix->rank && !(write && matrix->frozen);
    for (int64_t axis = 0; valid && axis < count; ++axis) {
        valid = values[axis] >= 0 && values[axis] < matrix->shape[axis];
        if (valid) offset = offset * matrix->shape[axis] + values[axis];
    }
    if (!valid) sigil_matrix_access_error(matrix, values, count, write);
    return matrix->data + (size_t)offset * ELEMENT_SIZES[matrix->dtype];
}

/* conversion to lists */

static sigil_list *new_list(const sigil_type_ops *ops, const void *values, int64_t length) {
    sigil_list *list = sigil_list_new(ops, values, (uint64_t)length);
    if (list == NULL) sigil_abort_oom();
    return list;
}

sigil_list *sigil_matrix_shape(const sigil_matrix *matrix, const sigil_type_ops *ops) {
    return new_list(ops, matrix->shape, matrix->rank);
}

sigil_list *sigil_matrix_to_list(const sigil_matrix *matrix, const sigil_type_ops *ops) {
    return new_list(ops, matrix->data, matrix->size);
}

sigil_list *sigil_matrix_to_rows(const sigil_matrix *matrix, const sigil_type_ops *row_ops,
                                 const sigil_type_ops *ops) {
    if (matrix->rank != 2) {
        sigil_matrix_error("matrix.to_rows", "needs a matrix with 2 dimensions, but the shape is ");
        sigil_matrix_put_shape(matrix->rank, matrix->shape);
        sigil_matrix_stop();
    }
    sigil_list *rows = new_list(row_ops, NULL, 0);
    size_t step = (size_t)matrix->shape[1] * ELEMENT_SIZES[matrix->dtype];
    for (int64_t index = 0; index < matrix->shape[0]; ++index) {
        sigil_list *row = new_list(ops, matrix->data + (size_t)index * step, matrix->shape[1]);
        if (!sigil_list_append(rows, &row)) sigil_abort_oom();
        sigil_list_release(row);
    }
    return rows;
}

/* equality */

#define SAME_FLOATS(type)                                                                         \
    do {                                                                                          \
        const type *first = (const type *)left->data, *second = (const type *)right->data;        \
        for (int64_t index = 0; index < left->size; ++index) {                                    \
            if (first[index] != second[index]) return 0; /* also when one of them is NaN */       \
        }                                                                                         \
    } while (0)

/* One answer for the whole matrix, as for a list: the same shape and the same elements. */
uint8_t sigil_matrix_equals(const sigil_matrix *left, const sigil_matrix *right) {
    if (left == NULL || right == NULL) return left == right;
    if (left->dtype != right->dtype || left->rank != right->rank) return 0;
    if (memcmp(left->shape, right->shape, (size_t)left->rank * sizeof(int64_t)) != 0) return 0;
    if (left->dtype == SIGIL_MATRIX_FLOAT32) SAME_FLOATS(float);
    else if (left->dtype == SIGIL_MATRIX_FLOAT64) SAME_FLOATS(double);
    else return memcmp(left->data, right->data, data_bytes(left)) == 0;
    return 1;
}

static uint64_t hash_bytes(uint64_t hash, const void *bytes, size_t length) {
    for (size_t index = 0; index < length; ++index) hash = (hash ^ ((const uint8_t *)bytes)[index]) * 1099511628211ULL;
    return hash;
}

uint64_t sigil_matrix_hash(const sigil_matrix *matrix) {
    if (matrix == NULL) return 0;
    uint64_t hash = hash_bytes(1469598103934665603ULL, matrix->shape, (size_t)matrix->rank * sizeof(int64_t));
    if (matrix->dtype != SIGIL_MATRIX_FLOAT32 && matrix->dtype != SIGIL_MATRIX_FLOAT64) {
        return hash_bytes(hash, matrix->data, data_bytes(matrix));
    }
    for (int64_t index = 0; index < matrix->size; ++index) {
        double value = matrix->dtype == SIGIL_MATRIX_FLOAT32 ? ((const float *)matrix->data)[index]
                                                             : ((const double *)matrix->data)[index];
        if (value == 0) value = 0; /* 0.0 and -0.0 are equal */
        hash = hash_bytes(hash, &value, sizeof(value));
    }
    return hash;
}
