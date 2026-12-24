/* Copies with the same elements in another shape or order. */
#include "kernels.h"

#include "../lists_internal.h"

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

/* A copy whose axis i is the axis `axes[i]` of the source. */
static sigil_matrix *permute(const char *operation, const sigil_matrix *source, const int64_t *axes) {
    int64_t rank = source->rank, shape[SIGIL_MATRIX_MAX_RANK] = {0}, steps[SIGIL_MATRIX_MAX_RANK] = {0};
    int64_t own[SIGIL_MATRIX_MAX_RANK] = {0};
    for (int64_t axis = rank - 1, step = 1; axis >= 0; --axis) {
        own[axis] = step;
        step *= source->shape[axis];
    }
    for (int64_t axis = 0; axis < rank; ++axis) {
        shape[axis] = source->shape[axes[axis]];
        steps[axis] = own[axes[axis]];
    }
    sigil_matrix *result = sigil_matrix_allocate(operation, (sigil_matrix_dtype)source->dtype, rank, shape);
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

sigil_matrix *sigil_matrix_transpose(const sigil_matrix *source) {
    int64_t axes[SIGIL_MATRIX_MAX_RANK];
    for (int64_t axis = 0; axis < source->rank; ++axis) axes[axis] = source->rank - 1 - axis;
    return permute("matrix.transpose", source, axes);
}

sigil_matrix *sigil_matrix_permute_axes(const sigil_matrix *source, const sigil_list *axes) {
    const int64_t *order = (const int64_t *)axes->data;
    uint64_t seen = 0;
    int valid = (int64_t)axes->length == source->rank;
    for (int64_t axis = 0; valid && axis < source->rank; ++axis) {
        valid = order[axis] >= 0 && order[axis] < source->rank && (seen >> order[axis] & 1) == 0;
        if (valid) seen |= (uint64_t)1 << order[axis];
    }
    if (!valid) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "the axes ");
        sigil_matrix_write_shape(&note, (int64_t)axes->length, order);
        sigil_matrix_write(&note, " do not name each axis of the shape ");
        sigil_matrix_write_shape(&note, source->rank, source->shape);
        sigil_matrix_write(&note, " once");
        sigil_matrix_stop("matrix.permute_axes", &note);
    }
    return permute("matrix.permute_axes", source, order);
}

/* A copy with another shape for the same number of elements. */
static sigil_matrix *with_shape(const char *operation, const sigil_matrix *source, int64_t rank, const int64_t *shape) {
    sigil_matrix *result = sigil_matrix_allocate(operation, (sigil_matrix_dtype)source->dtype, rank, shape);
    memcpy(result->data, source->data, (size_t)source->size * sigil_matrix_element_sizes[source->dtype]);
    return result;
}

sigil_matrix *sigil_matrix_reshape(const sigil_matrix *source, const sigil_list *shape) {
    const int64_t *lengths = (const int64_t *)shape->data;
    int64_t rank = (int64_t)shape->length, size;
    sigil_matrix_note note = {0};
    if (sigil_matrix_check_shape((sigil_matrix_dtype)source->dtype, rank, lengths, &size, &note) !=
        MATRIX_FINE) {
        sigil_matrix_stop("matrix.reshape", &note);
    }
    if (size != source->size) {
        sigil_matrix_write(&note, "the shape ");
        sigil_matrix_write_shape(&note, source->rank, source->shape);
        sigil_matrix_write(&note, " has %" PRId64 " elements, and ", source->size);
        sigil_matrix_write_shape(&note, rank, lengths);
        sigil_matrix_write(&note, " needs %" PRId64, size);
        sigil_matrix_stop("matrix.reshape", &note);
    }
    return with_shape("matrix.reshape", source, rank, lengths);
}

sigil_matrix *sigil_matrix_squeeze(const sigil_matrix *source, int64_t axis) {
    sigil_matrix_check_axis("matrix.squeeze", source, axis);
    if (source->shape[axis] != 1) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "axis %" PRId64 " has length %" PRId64 " and not 1 in the shape ", axis,
                           source->shape[axis]);
        sigil_matrix_write_shape(&note, source->rank, source->shape);
        sigil_matrix_stop("matrix.squeeze", &note);
    }
    int64_t shape[SIGIL_MATRIX_MAX_RANK] = {0};
    for (int64_t from = 0, to = 0; from < source->rank; ++from) {
        if (from != axis) shape[to++] = source->shape[from];
    }
    return with_shape("matrix.squeeze", source, source->rank - 1, shape);
}

/* Stops the program when a new axis cannot have this position. */
static void check_new_axis(const char *operation, const sigil_matrix *matrix, int64_t axis) {
    if (axis >= 0 && axis <= matrix->rank) return;
    sigil_matrix_note note = {0};
    sigil_matrix_write(&note, "axis %" PRId64 " out of range for a new axis of the shape ", axis);
    sigil_matrix_write_shape(&note, matrix->rank, matrix->shape);
    sigil_matrix_stop(operation, &note);
}

/* Writes the shape with an axis more. The room for it is the largest rank and one. */
static void insert_axis(const sigil_matrix *source, int64_t axis, int64_t length, int64_t *shape) {
    for (int64_t to = 0; to <= source->rank; ++to) {
        shape[to] = to == axis ? length : source->shape[to < axis ? to : to - 1];
    }
}

sigil_matrix *sigil_matrix_expand_dims(const sigil_matrix *source, int64_t axis) {
    int64_t shape[SIGIL_MATRIX_MAX_RANK + 1];
    check_new_axis("matrix.expand_dims", source, axis);
    insert_axis(source, axis, 1, shape);
    return with_shape("matrix.expand_dims", source, source->rank + 1, shape);
}

/* The number of bytes from one position along an axis to the next. */
static size_t stride(const sigil_matrix *matrix, int64_t axis) {
    size_t bytes = sigil_matrix_element_sizes[matrix->dtype];
    for (int64_t after = axis + 1; after < matrix->rank; ++after) bytes *= (size_t)matrix->shape[after];
    return bytes;
}

sigil_matrix *sigil_matrix_flip(const sigil_matrix *source, int64_t axis) {
    sigil_matrix_check_axis("matrix.flip", source, axis);
    sigil_matrix *result =
        sigil_matrix_allocate("matrix.flip", (sigil_matrix_dtype)source->dtype, source->rank, source->shape);
    if (source->size == 0) return result;
    size_t step = stride(source, axis), length = (size_t)source->shape[axis];
    size_t bytes = (size_t)source->size * sigil_matrix_element_sizes[source->dtype];
    for (size_t start = 0; start < bytes; start += length * step) {
        for (size_t index = 0; index < length; ++index) {
            memcpy(result->data + start + index * step, source->data + start + (length - 1 - index) * step, step);
        }
    }
    return result;
}

sigil_matrix *sigil_matrix_repeat(const sigil_matrix *source, int64_t count, int64_t axis) {
    sigil_matrix_check_axis("matrix.repeat", source, axis);
    if (count < 0) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "the count is %" PRId64 ", and it must be 0 or more", count);
        sigil_matrix_stop("matrix.repeat", &note);
    }
    int64_t shape[SIGIL_MATRIX_MAX_RANK] = {0};
    memcpy(shape, source->shape, (size_t)source->rank * sizeof(int64_t));
    if (__builtin_mul_overflow(shape[axis], count, &shape[axis])) shape[axis] = INT64_MAX; /* too many for a shape */
    sigil_matrix *result =
        sigil_matrix_allocate("matrix.repeat", (sigil_matrix_dtype)source->dtype, source->rank, shape);
    if (result->size == 0) return result;
    size_t step = stride(source, axis), bytes = (size_t)source->size * sigil_matrix_element_sizes[source->dtype];
    uint8_t *to = result->data;
    for (size_t from = 0; from < bytes; from += step) {
        for (int64_t copy = 0; copy < count; ++copy, to += step) memcpy(to, source->data + from, step);
    }
    return result;
}

sigil_matrix *sigil_matrix_diagonal(const sigil_matrix *source) {
    if (source->rank != 2) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "needs two dimensions, not the shape ");
        sigil_matrix_write_shape(&note, source->rank, source->shape);
        sigil_matrix_stop("matrix.diagonal", &note);
    }
    int64_t length = source->shape[0] < source->shape[1] ? source->shape[0] : source->shape[1];
    sigil_matrix *result = sigil_matrix_allocate("matrix.diagonal", (sigil_matrix_dtype)source->dtype, 1, &length);
    copy_row(result->data, source->data, length, source->shape[1] + 1, sigil_matrix_element_sizes[source->dtype]);
    return result;
}

/* Whether the shapes are equal, or differ only at the axis `except`. */
static int have_same_shape(const sigil_matrix *left, const sigil_matrix *right, int64_t except) {
    if (left->rank != right->rank) return 0;
    for (int64_t axis = 0; axis < left->rank; ++axis) {
        if (axis != except && left->shape[axis] != right->shape[axis]) return 0;
    }
    return 1;
}

/* `matrix.concatenate(matrices, axis)`, and with `stacked` `matrix.stack(matrices, axis)`, whose axis is a new one. */
sigil_matrix *sigil_matrix_join(const sigil_string *name, const sigil_list *matrices, int64_t axis, int32_t stacked) {
    const char *operation = (const char *)sigil_string_bytes(name);
    sigil_matrix_note note = {0};
    if (matrices->length == 0) {
        sigil_matrix_write(&note, "the list has no matrix");
        sigil_matrix_stop(operation, &note);
    }
    const sigil_matrix *const *parts = (const sigil_matrix *const *)(const void *)matrices->data;
    const sigil_matrix *first = parts[0];
    if (stacked) check_new_axis(operation, first, axis);
    else sigil_matrix_check_axis(operation, first, axis);
    int64_t length = 0;
    for (uint64_t index = 0; index < matrices->length; ++index) {
        if (!have_same_shape(first, parts[index], stacked ? -1 : axis)) {
            sigil_matrix_write(&note, "the shapes ");
            sigil_matrix_write_shape(&note, first->rank, first->shape);
            sigil_matrix_write(&note, " and ");
            sigil_matrix_write_shape(&note, parts[index]->rank, parts[index]->shape);
            sigil_matrix_write(&note, stacked ? " are not equal" : " differ at another axis than %" PRId64, axis);
            sigil_matrix_stop(operation, &note);
        }
        int64_t more = stacked ? 1 : parts[index]->shape[axis];
        if (__builtin_add_overflow(length, more, &length)) length = INT64_MAX;
    }
    int64_t shape[SIGIL_MATRIX_MAX_RANK + 1];
    if (stacked) {
        insert_axis(first, axis, length, shape);
    } else {
        memcpy(shape, first->shape, (size_t)first->rank * sizeof(int64_t));
        shape[axis] = length;
    }
    sigil_matrix *result =
        sigil_matrix_allocate(operation, (sigil_matrix_dtype)first->dtype, first->rank + stacked, shape);
    if (result->size == 0) return result;
    int64_t rounds = 1;
    for (int64_t before = 0; before < axis; ++before) rounds *= shape[before];
    uint8_t *to = result->data;
    for (int64_t round = 0; round < rounds; ++round) {
        for (uint64_t index = 0; index < matrices->length; ++index) {
            const sigil_matrix *part = parts[index];
            size_t bytes = (size_t)(part->size / rounds) * sigil_matrix_element_sizes[part->dtype];
            memcpy(to, part->data + (size_t)round * bytes, bytes);
            to += bytes;
        }
    }
    return result;
}
