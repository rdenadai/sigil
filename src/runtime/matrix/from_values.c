/* A matrix from lists and arrays. The values come from outside the program, so a problem is an `Err`, not a stop. */
#include "matrix.h"

#include "../lists_internal.h"

#include <inttypes.h>

typedef struct {
    const char *operation;
    sigil_matrix_dtype target;
    sigil_matrix_dtype source;
    int64_t depth;  /* how many lists or arrays hold one value */
    int64_t arrays; /* a bit for each level that is an array */
    int64_t shape[SIGIL_MATRIX_MAX_RANK];
    int64_t path[SIGIL_MATRIX_MAX_RANK]; /* the indices of what is being read */
    uint8_t *next;                       /* where the next element goes */
    sigil_matrix_result *result;
} reader;

static const char *const NAMES[] = {"bool", "int8", "int32", "int64", "float32", "float64"};

static int64_t level_length(const reader *state, const void *values, int64_t level) {
    return (int64_t)(state->arrays >> level & 1 ? sigil_array_len(values) : ((const sigil_list *)values)->length);
}

static const uint8_t *level_data(const reader *state, const void *values, int64_t level) {
    return state->arrays >> level & 1 ? sigil_array_data(values) : ((const sigil_list *)values)->data;
}

static const void *child(const reader *state, const void *values, int64_t level, int64_t index) {
    return ((const void *const *)(const void *)level_data(state, values, level))[index];
}

/* Every list of one level must be as long as the first one. */
static int check_lengths(reader *state, const void *values, int64_t level) {
    int64_t length = level_length(state, values, level);
    if (length != state->shape[level]) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "the row at ");
        sigil_matrix_write_shape(&note, level, state->path);
        sigil_matrix_write(&note, " has length %" PRId64 ", but the first row has length %" PRId64, length,
                           state->shape[level]);
        return sigil_matrix_fail(state->result, state->operation, "ragged", &note);
    }
    for (int64_t index = 0; level + 1 < state->depth && index < length; ++index) {
        state->path[level] = index;
        if (!check_lengths(state, child(state, values, level, index), level + 1)) return 0;
    }
    return 1;
}

/* Whether a float with `bits` bits of precision holds the integer. */
static int is_exact(int64_t value, int bits) {
    uint64_t magnitude = value < 0 ? 0 - (uint64_t)value : (uint64_t)value;
    while (magnitude != 0 && (magnitude & 1) == 0) magnitude >>= 1;
    return magnitude >> bits == 0;
}

static int64_t read_integer(const uint8_t *data, int64_t index, sigil_matrix_dtype kind) {
    switch (kind) {
        case SIGIL_MATRIX_INT8: return ((const int8_t *)data)[index];
        case SIGIL_MATRIX_INT32: return ((const int32_t *)(const void *)data)[index];
        case SIGIL_MATRIX_INT64: return ((const int64_t *)(const void *)data)[index];
        default: return data[index];
    }
}

static int store_integer(uint8_t *place, sigil_matrix_dtype kind, int64_t value) {
    switch (kind) {
        case SIGIL_MATRIX_INT8:
            *(int8_t *)place = (int8_t)value;
            return value >= INT8_MIN && value <= INT8_MAX;
        case SIGIL_MATRIX_INT32:
            *(int32_t *)place = (int32_t)value;
            return value >= INT32_MIN && value <= INT32_MAX;
        case SIGIL_MATRIX_FLOAT32:
            *(float *)place = (float)value;
            return is_exact(value, 24);
        case SIGIL_MATRIX_FLOAT64:
            *(double *)place = (double)value;
            return is_exact(value, 53);
        default:
            *(int64_t *)place = value;
            return 1;
    }
}

static int store_values(reader *state, const uint8_t *data, int64_t length) {
    size_t step = sigil_matrix_element_sizes[state->target];
    if (state->source == state->target) {
        if (length != 0) memcpy(state->next, data, (size_t)length * step);
        state->next += (size_t)length * step;
        return 1;
    }
    for (int64_t index = 0; index < length; ++index, state->next += step) {
        if (state->source == SIGIL_MATRIX_FLOAT32) {
            *(double *)state->next = ((const float *)(const void *)data)[index];
            continue;
        }
        int64_t value = read_integer(data, index, state->source);
        if (!store_integer(state->next, state->target, value)) {
            sigil_matrix_note note = {0};
            state->path[state->depth - 1] = index;
            sigil_matrix_write(&note, "the value %" PRId64 " at ", value);
            sigil_matrix_write_shape(&note, state->depth, state->path);
            sigil_matrix_write(&note, " has no exact %s", NAMES[state->target]);
            return sigil_matrix_fail(state->result, state->operation, "conversion", &note);
        }
    }
    return 1;
}

static int store_level(reader *state, const void *values, int64_t level) {
    int64_t length = level_length(state, values, level);
    if (level + 1 == state->depth) return store_values(state, level_data(state, values, level), length);
    for (int64_t index = 0; index < length; ++index) {
        state->path[level] = index;
        if (!store_level(state, child(state, values, level, index), level + 1)) return 0;
    }
    return 1;
}

static void read_matrix(reader *state, const void *values, int64_t rank, const int64_t *shape, int64_t size) {
    sigil_matrix *matrix = sigil_matrix_try_allocate(state->target, rank, shape, size);
    if (matrix == NULL) {
        sigil_matrix_note note = {0};
        sigil_matrix_write(&note, "not enough memory for the shape ");
        sigil_matrix_write_shape(&note, rank, shape);
        sigil_matrix_fail(state->result, state->operation, "memory", &note);
        return;
    }
    state->next = matrix->data;
    if (store_level(state, values, 0)) {
        state->result->ok = 1;
        state->result->value = matrix;
    } else {
        sigil_matrix_release(matrix);
    }
}

/* Each level of the values is one dimension. A dimension below an empty list has length 0. */
void sigil_matrix_nest(const sigil_string *operation, const void *values, int32_t target, int32_t source,
                       int64_t depth, int64_t arrays, sigil_matrix_result *result) {
    reader state = {.operation = (const char *)sigil_string_bytes(operation),
                    .target = (sigil_matrix_dtype)target,
                    .source = (sigil_matrix_dtype)source,
                    .depth = depth,
                    .arrays = arrays,
                    .result = result};
    sigil_matrix_note note = {0};
    int64_t size;
    memset(result, 0, sizeof(*result));
    if (depth <= SIGIL_MATRIX_MAX_RANK) {
        const void *first = values;
        for (int64_t level = 0; level < depth && first != NULL; ++level) {
            state.shape[level] = level_length(&state, first, level);
            first = state.shape[level] == 0 || level + 1 == depth ? NULL : child(&state, first, level, 0);
        }
        if (!check_lengths(&state, values, 0)) return;
    }
    const char *problem = sigil_matrix_check_shape(state.target, depth, state.shape, &size, &note);
    if (problem != NULL) {
        sigil_matrix_fail(result, state.operation, problem, &note);
        return;
    }
    read_matrix(&state, values, depth, state.shape, size);
}

/* The values in row-major order, with the shape beside them. */
void sigil_matrix_flat(const sigil_string *operation, const void *values, const sigil_list *shape, int32_t target,
                       int32_t source, int64_t depth, int64_t arrays, sigil_matrix_result *result) {
    reader state = {.operation = (const char *)sigil_string_bytes(operation),
                    .target = (sigil_matrix_dtype)target,
                    .source = (sigil_matrix_dtype)source,
                    .depth = depth,
                    .arrays = arrays,
                    .result = result};
    const int64_t *dimensions = (const int64_t *)(const void *)shape->data;
    int64_t rank = (int64_t)shape->length, length = level_length(&state, values, 0), size;
    sigil_matrix_note note = {0};
    memset(result, 0, sizeof(*result));
    const char *problem = sigil_matrix_check_shape(state.target, rank, dimensions, &size, &note);
    if (problem == NULL && size != length) {
        problem = "length";
        sigil_matrix_write(&note, "the length is %" PRId64 ", but the shape ", length);
        sigil_matrix_write_shape(&note, rank, dimensions);
        sigil_matrix_write(&note, " holds %" PRId64 " element%s", size, size == 1 ? "" : "s");
    }
    if (problem != NULL) {
        sigil_matrix_fail(result, state.operation, problem, &note);
        return;
    }
    read_matrix(&state, values, rank, dimensions, size);
}
