/* A matrix from nested lists. The values come from outside the program, so a problem is an `Err`, not a stop. */
#include "matrix.h"

#include "../lists_internal.h"

#include <inttypes.h>
#include <stdio.h>

/* Result[Matrix[T], MatrixError] */
typedef struct {
    uint8_t ok;
    sigil_matrix *matrix;
    struct {
        sigil_string *code;
        sigil_string *message;
    } error;
} matrix_result;

typedef struct {
    const char *operation;
    sigil_matrix_dtype target;
    sigil_matrix_dtype source;
    int64_t rank;
    int64_t shape[SIGIL_MATRIX_MAX_RANK];
    int64_t path[SIGIL_MATRIX_MAX_RANK]; /* the indices of the list or value that is being read */
    uint8_t *next;                       /* where the next element goes */
    matrix_result *result;
} reader;

static const char *const NAMES[] = {"bool", "int8", "int32", "int64", "float32", "float64"};

static int failed(reader *state, int64_t depth, const char *code, const char *before, const char *after) {
    char message[1024];
    int length = snprintf(message, sizeof(message), "%s: %s at [", state->operation, before);
    for (int64_t axis = 0; axis < depth && length < (int)sizeof(message) - 300; ++axis) {
        length += snprintf(message + length, sizeof(message) - (size_t)length, axis == 0 ? "%" PRId64 : ", %" PRId64,
                           state->path[axis]);
    }
    snprintf(message + length, sizeof(message) - (size_t)length, "]%s", after);
    state->result->ok = 0;
    state->result->error.code = sigil_string_from_input((const uint8_t *)code, strlen(code));
    state->result->error.message = sigil_string_from_input((const uint8_t *)message, strlen(message));
    return 0;
}

/* Every list of one depth must be as long as the first one. */
static int check_shape(reader *state, const sigil_list *list, int64_t axis) {
    if ((int64_t)list->length != state->shape[axis]) {
        char before[64], after[96];
        snprintf(before, sizeof(before), "the row");
        snprintf(after, sizeof(after), " has length %" PRIu64 ", but the first row has length %" PRId64, list->length,
                 state->shape[axis]);
        return failed(state, axis, "ragged", before, after);
    }
    if (axis + 1 == state->rank) return 1;
    for (uint64_t index = 0; index < list->length; ++index) {
        state->path[axis] = (int64_t)index;
        if (!check_shape(state, *(sigil_list *const *)sigil_list_at(list, index), axis + 1)) return 0;
    }
    return 1;
}

/* Whether a float with `bits` bits of precision holds the integer. */
static int is_exact(int64_t value, int bits) {
    uint64_t magnitude = value < 0 ? 0 - (uint64_t)value : (uint64_t)value;
    while (magnitude != 0 && (magnitude & 1) == 0) magnitude >>= 1;
    return magnitude >> bits == 0;
}

static int64_t read_integer(const void *item, sigil_matrix_dtype kind) {
    switch (kind) {
        case SIGIL_MATRIX_INT8: return *(const int8_t *)item;
        case SIGIL_MATRIX_INT32: return *(const int32_t *)item;
        case SIGIL_MATRIX_INT64: return *(const int64_t *)item;
        default: return *(const uint8_t *)item;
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

static int store_values(reader *state, const sigil_list *list, size_t step) {
    if (state->source == state->target) {
        if (list->length != 0) memcpy(state->next, list->data, (size_t)list->length * step);
        state->next += (size_t)list->length * step;
        return 1;
    }
    for (uint64_t index = 0; index < list->length; ++index, state->next += step) {
        const void *item = sigil_list_at(list, index);
        if (state->source == SIGIL_MATRIX_FLOAT32) {
            *(double *)state->next = *(const float *)item;
            continue;
        }
        int64_t value = read_integer(item, state->source);
        if (!store_integer(state->next, state->target, value)) {
            char before[64], after[64];
            state->path[state->rank - 1] = (int64_t)index;
            snprintf(before, sizeof(before), "the value %" PRId64, value);
            snprintf(after, sizeof(after), " has no exact %s", NAMES[state->target]);
            return failed(state, state->rank, "conversion", before, after);
        }
    }
    return 1;
}

static int store_rows(reader *state, const sigil_list *list, int64_t axis, size_t step) {
    if (axis + 1 == state->rank) return store_values(state, list, step);
    for (uint64_t index = 0; index < list->length; ++index) {
        state->path[axis] = (int64_t)index;
        if (!store_rows(state, *(sigil_list *const *)sigil_list_at(list, index), axis + 1, step)) return 0;
    }
    return 1;
}

/* `rank` is the depth of the list type, so `[]` as a list of rows has the shape (0, 0). */
void sigil_matrix_nest(const sigil_string *operation, const sigil_list *values, int32_t target, int32_t source,
                       int64_t rank, matrix_result *result) {
    static const uint8_t steps[] = {1, 1, 4, 8, 4, 8};
    reader state = {.operation = (const char *)sigil_string_bytes(operation),
                    .target = (sigil_matrix_dtype)target,
                    .source = (sigil_matrix_dtype)source,
                    .rank = rank,
                    .result = result};
    memset(result, 0, sizeof(*result));
    if (rank > SIGIL_MATRIX_MAX_RANK) {
        sigil_matrix_error(state.operation, "a matrix has at most %d dimensions", SIGIL_MATRIX_MAX_RANK);
        sigil_matrix_stop();
    }
    const sigil_list *first = values;
    for (int64_t axis = 0; axis < rank && first != NULL; ++axis) {
        state.shape[axis] = (int64_t)first->length;
        first = first->length == 0 || axis + 1 == rank ? NULL : *(sigil_list *const *)sigil_list_at(first, 0);
    }
    if (!check_shape(&state, values, 0)) return;
    sigil_matrix *matrix = sigil_matrix_allocate(state.operation, state.target, rank, state.shape);
    state.next = matrix->data;
    if (!store_rows(&state, values, 0, steps[target])) {
        sigil_matrix_release(matrix);
        return;
    }
    result->ok = 1;
    result->matrix = matrix;
}
