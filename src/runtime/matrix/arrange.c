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

sigil_matrix *sigil_matrix_reshape(const sigil_matrix *source, const sigil_list *shape) {
    const int64_t *lengths = (const int64_t *)shape->data;
    int64_t rank = (int64_t)shape->length, size;
    sigil_matrix_note note = {0};
    if (sigil_matrix_check_shape((sigil_matrix_dtype)source->dtype, rank, lengths, &size, &note)) {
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
    sigil_matrix *result =
        sigil_matrix_allocate("matrix.reshape", (sigil_matrix_dtype)source->dtype, rank, lengths);
    memcpy(result->data, source->data, (size_t)size * sigil_matrix_element_sizes[source->dtype]);
    return result;
}
