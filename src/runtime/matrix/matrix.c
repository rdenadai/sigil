/* The storage of Matrix[T]: creation, element access, copies, and equality. */
#include "../portability.h"
#include "matrix.h"

#include "../hash.h"
#include "../lists_internal.h"

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>

const uint8_t sigil_matrix_element_sizes[] = {1, 1, 4, 8, 4, 8, 1};
const char *const sigil_matrix_dtype_names[] = {"bool", "int8", "int32", "int64", "float32", "float64", "byte"};

/* errors */

void sigil_matrix_write(sigil_matrix_note *note, const char *format, ...) {
    size_t left = sizeof(note->text) - note->length;
    va_list arguments;
    va_start(arguments, format);
    int written = vsnprintf(note->text + note->length, left, format, arguments);
    va_end(arguments);
    if (written > 0) note->length += (size_t)written < left ? (size_t)written : left - 1;
}

void sigil_matrix_write_shape(sigil_matrix_note *note, int64_t rank, const int64_t *shape) {
    sigil_matrix_write(note, "[");
    for (int64_t axis = 0; axis < rank; ++axis) {
        sigil_matrix_write(note, axis == 0 ? "%" PRId64 : ", %" PRId64, shape[axis]);
    }
    sigil_matrix_write(note, "]");
}

/* The position of the call that runs, for its report. A method and an operator say theirs. A function of
 * std.numbers.matrix is Sigil code around one native, so the program says the position of the call, and the native
 * takes it: a call through a function value has none. */
static SIGIL_THREAD_LOCAL const char *running_file, *called_file;
static SIGIL_THREAD_LOCAL sigil_place running_place, called_place;

void sigil_matrix_at(const char *file, sigil_place place) {
    running_file = file;
    running_place = place;
}

void sigil_matrix_call_at(const char *file, sigil_place place) {
    called_file = file;
    called_place = place;
}

void sigil_matrix_take_call(void) {
    sigil_matrix_at(called_file, called_place);
    called_place = 0;
}

void sigil_matrix_stop(const char *operation, const sigil_matrix_note *note) {
    sigil_report_at(running_file, running_place, "Runtime error: %s: %s", operation, note->text);
    sigil_stop(1);
}

int sigil_matrix_fail(sigil_matrix_result *result, const char *operation, sigil_matrix_problem problem,
                      const sigil_matrix_note *note) {
    char message[sizeof(note->text) + 64];
    snprintf(message, sizeof(message), "%s: %s", operation, note->text);
    result->ok = 0;
    result->error.reason = sigil_enum_unit((uint64_t)problem);
    result->error.message = sigil_string_from_input((const uint8_t *)message, strlen(message));
    return 0;
}

/* The indices of the element at a position in row-major order. */
void sigil_matrix_write_position(sigil_matrix_note *note, const sigil_matrix *matrix, int64_t position) {
    int64_t indices[SIGIL_MATRIX_MAX_RANK];
    for (int64_t axis = matrix->rank - 1; axis >= 0; --axis) {
        indices[axis] = position % matrix->shape[axis];
        position /= matrix->shape[axis];
    }
    sigil_matrix_write_shape(note, matrix->rank, indices);
}

sigil_matrix_problem sigil_matrix_no_memory(int64_t rank, const int64_t *shape, sigil_matrix_note *note) {
    sigil_matrix_write(note, "not enough memory for the shape ");
    sigil_matrix_write_shape(note, rank, shape);
    return MATRIX_MEMORY;
}

void sigil_matrix_check_axis(const char *operation, const sigil_matrix *matrix, int64_t axis) {
    if (axis >= 0 && axis < matrix->rank) return;
    sigil_matrix_note note = {0};
    sigil_matrix_write(&note, "axis %" PRId64 " out of range for the shape ", axis);
    sigil_matrix_write_shape(&note, matrix->rank, matrix->shape);
    sigil_matrix_stop(operation, &note);
}

/* integers of any width */

int sigil_matrix_is_exact(int64_t value, int bits) {
    uint64_t magnitude = value < 0 ? 0 - (uint64_t)value : (uint64_t)value;
    while (magnitude != 0 && (magnitude & 1) == 0) magnitude >>= 1;
    return magnitude >> bits == 0;
}

int64_t sigil_matrix_read_integer(const uint8_t *data, int64_t index, int kind) {
    switch (kind) {
        case SIGIL_MATRIX_INT8: return ((const int8_t *)data)[index];
        case SIGIL_MATRIX_INT32: return ((const int32_t *)(const void *)data)[index];
        case SIGIL_MATRIX_INT64: return ((const int64_t *)(const void *)data)[index];
        default: return data[index];
    }
}

int sigil_matrix_store_integer(uint8_t *place, sigil_matrix_dtype kind, int64_t value) {
    switch (kind) {
        case SIGIL_MATRIX_INT8:
            *(int8_t *)place = (int8_t)value;
            return value >= INT8_MIN && value <= INT8_MAX;
        case SIGIL_MATRIX_INT32:
            *(int32_t *)place = (int32_t)value;
            return value >= INT32_MIN && value <= INT32_MAX;
        case SIGIL_MATRIX_BYTE:
            *place = (uint8_t)value;
            return value >= 0 && value <= UINT8_MAX;
        case SIGIL_MATRIX_FLOAT32:
            *(float *)place = (float)value;
            return sigil_matrix_is_exact(value, 24);
        case SIGIL_MATRIX_FLOAT64:
            *(double *)place = (double)value;
            return sigil_matrix_is_exact(value, 53);
        default:
            *(int64_t *)place = value;
            return 1;
    }
}

/* creation */

sigil_matrix_problem sigil_matrix_check_shape(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape,
                                              int64_t *size, sigil_matrix_note *note) {
    /* The product leaves out dimensions of zero, so the offset of every axis fits too. The header needs room. */
    const uint64_t most = (uint64_t)PTRDIFF_MAX - 4096;
    uint64_t bytes = sigil_matrix_element_sizes[dtype];
    int empty = 0;
    if (rank > SIGIL_MATRIX_MAX_RANK) {
        sigil_matrix_write(note, "a matrix has at most %d dimensions, not %" PRId64, SIGIL_MATRIX_MAX_RANK, rank);
        return MATRIX_SHAPE;
    }
    for (int64_t axis = 0; axis < rank; ++axis) {
        if (shape[axis] < 0) {
            sigil_matrix_write(note, "dimension %" PRId64 " is negative in the shape ", axis);
            sigil_matrix_write_shape(note, rank, shape);
            return MATRIX_SHAPE;
        }
        if (shape[axis] == 0) {
            empty = 1;
        } else if (bytes > most / (uint64_t)shape[axis]) {
            sigil_matrix_write(note, "too many elements for the shape ");
            sigil_matrix_write_shape(note, rank, shape);
            return MATRIX_SIZE;
        } else {
            bytes *= (uint64_t)shape[axis];
        }
    }
    *size = empty ? 0 : (int64_t)(bytes / sigil_matrix_element_sizes[dtype]);
    return MATRIX_FINE;
}

static size_t header_bytes(int64_t rank) {
    return (sizeof(sigil_matrix) + (size_t)rank * sizeof(int64_t) + 15) & ~(size_t)15;
}

static sigil_matrix *start(sigil_matrix *matrix, sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape,
                           int64_t size) {
    if (matrix == NULL) return NULL;
    matrix->refcount = 1;
    matrix->rank = rank;
    matrix->size = size;
    matrix->frozen = 0;
    matrix->dtype = (uint8_t)dtype;
    matrix->data = (uint8_t *)matrix + header_bytes(rank);
    if (rank != 0) memcpy(matrix->shape, shape, (size_t)rank * sizeof(int64_t));
    return matrix;
}

sigil_matrix *sigil_matrix_try_allocate(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape, int64_t size) {
    return start(calloc(1, header_bytes(rank) + (size_t)size * sigil_matrix_element_sizes[dtype]), dtype, rank, shape,
                 size);
}

sigil_matrix *sigil_matrix_try_reserve(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape, int64_t size) {
    return start(malloc(header_bytes(rank) + (size_t)size * sigil_matrix_element_sizes[dtype]), dtype, rank, shape,
                 size);
}

sigil_matrix *sigil_matrix_allocate(const char *operation, sigil_matrix_dtype dtype, int64_t rank,
                                    const int64_t *shape) {
    sigil_matrix_note note = {0};
    int64_t size;
    if (sigil_matrix_check_shape(dtype, rank, shape, &size, &note) != MATRIX_FINE) {
        sigil_matrix_stop(operation, &note);
    }
    sigil_matrix *matrix = sigil_matrix_try_allocate(dtype, rank, shape, size);
    if (matrix == NULL) {
        sigil_matrix_no_memory(rank, shape, &note);
        sigil_matrix_stop(operation, &note);
    }
    return matrix;
}

static size_t data_bytes(const sigil_matrix *matrix) {
    return (size_t)matrix->size * sigil_matrix_element_sizes[matrix->dtype];
}

static sigil_matrix *from_list(const sigil_string *operation, const sigil_list *shape, int32_t dtype) {
    return sigil_matrix_allocate((const char *)sigil_string_bytes(operation), (sigil_matrix_dtype)dtype,
                                 (int64_t)shape->length, (const int64_t *)shape->data);
}

sigil_matrix *sigil_matrix_fill(const sigil_string *operation, const sigil_list *shape, const void *value,
                                int32_t dtype) {
    sigil_matrix *matrix = from_list(operation, shape, dtype);
    size_t step = sigil_matrix_element_sizes[dtype];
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
    const void *values[] = {&byte, &byte, &small, &integer, &single, &wide, &byte};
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

/* The same matrix for another worker (SEP-045), which stays frozen. */
void *sigil_matrix_share(void *matrix) {
    const sigil_matrix *source = matrix;
    sigil_matrix *copy =
        sigil_matrix_try_allocate((sigil_matrix_dtype)source->dtype, source->rank, source->shape, source->size);
    if (copy == NULL) sigil_abort_oom();
    memcpy(copy->data, source->data, data_bytes(source));
    copy->frozen = source->frozen;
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
    if (write && matrix->frozen) {
        sigil_report_at(running_file, running_place, "cannot change a frozen matrix");
        sigil_stop(1);
    }
    sigil_matrix_note note = {0};
    if (count != matrix->rank) {
        sigil_matrix_write(&note, "got %" PRId64 " %s for the shape ", count, count == 1 ? "index" : "indices");
        sigil_matrix_write_shape(&note, matrix->rank, matrix->shape);
        sigil_matrix_stop(operation, &note);
    }
    int64_t axis = 0;
    while (axis < count - 1 && indices[axis] >= 0 && indices[axis] < matrix->shape[axis]) ++axis;
    sigil_matrix_write(&note, "index %" PRId64 " out of range for axis %" PRId64 " with length %" PRId64, indices[axis],
                       axis, matrix->shape[axis]);
    sigil_matrix_stop(operation, &note);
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
    return matrix->data + (size_t)offset * sigil_matrix_element_sizes[matrix->dtype];
}

/* The shape as a list that the program may change. */
sigil_list *sigil_matrix_shape(const sigil_matrix *matrix, const sigil_type_ops *ops) {
    sigil_list *shape = sigil_list_new(ops, matrix->shape, (uint64_t)matrix->rank);
    if (shape == NULL) sigil_abort_oom();
    return shape;
}

/* len(matrix): the number of rows, the size of the first dimension. */
int64_t sigil_matrix_rows(const sigil_matrix *matrix) {
    return matrix->shape[0];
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
    if (sigil_hash_secret_on) return sigil_hash_combine(hash, sigil_hash_bytes(bytes, length));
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
