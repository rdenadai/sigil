/* The text of a matrix, for print, string and templates. */
#include "matrix.h"

#include <inttypes.h>

/* As NumPy does, a matrix with more cells than this shows only the ends of its long axes. */
enum { MOST_CELLS = 1000, EDGE = 3, DETAILED_AXES = 4 };

static int is_long(const sigil_matrix *matrix) {
    int64_t cells = 1;
    for (int64_t axis = 0; axis < matrix->rank; ++axis) {
        /* An empty axis counts as one: its brackets are still written for every index before it. */
        int64_t length = matrix->shape[axis] == 0 ? 1 : matrix->shape[axis];
        if (length > MOST_CELLS / cells) return 1;
        cells *= length;
    }
    return 0;
}

static void put_element(const sigil_matrix *matrix, int64_t index) {
    char text[SIGIL_FLOAT_TEXT_SIZE];
    const void *data = matrix->data;
    switch ((sigil_matrix_dtype)matrix->dtype) {
        case SIGIL_MATRIX_INT8: sigil_put_format("%" PRId8, ((const int8_t *)data)[index]); break;
        case SIGIL_MATRIX_INT32: sigil_put_format("%" PRId32, ((const int32_t *)data)[index]); break;
        case SIGIL_MATRIX_INT64: sigil_put_format("%" PRId64, ((const int64_t *)data)[index]); break;
        case SIGIL_MATRIX_FLOAT32:
            sigil_float_text(text, ((const float *)data)[index], 1);
            sigil_put(text);
            break;
        case SIGIL_MATRIX_FLOAT64:
            sigil_float_text(text, ((const double *)data)[index], 0);
            sigil_put(text);
            break;
        case SIGIL_MATRIX_BYTE: sigil_put_format("%" PRIu8, ((const uint8_t *)data)[index]); break;
        default: sigil_put(((const uint8_t *)data)[index] ? "true" : "false");
    }
}

static void put_axis(const sigil_matrix *matrix, int64_t axis, int64_t offset, int shortened) {
    if (axis == matrix->rank) {
        put_element(matrix, offset);
        return;
    }
    int64_t length = matrix->shape[axis];
    /* Only the last axes show both ends, or the text would double with every dimension. */
    int64_t head = matrix->rank - axis > DETAILED_AXES ? 1 : EDGE;
    int64_t tail = matrix->rank - axis > DETAILED_AXES ? 0 : EDGE;
    int skips = shortened && length > head + tail;
    sigil_put_char('[');
    for (int64_t index = 0; index < length; ++index) {
        if (index != 0) {
            sigil_put(axis + 1 == matrix->rank ? ", " : ",\n");
            for (int64_t depth = 0; axis + 1 != matrix->rank && depth <= axis; ++depth) sigil_put_char(' ');
        }
        if (skips && index == head) {
            sigil_put("...");
            index = length - tail - 1;
            continue;
        }
        put_axis(matrix, axis + 1, offset * length + index, shortened);
    }
    sigil_put_char(']');
}

void sigil_matrix_print_item(const void *address) {
    const sigil_matrix *matrix = *(sigil_matrix *const *)address;
    put_axis(matrix, 0, 0, is_long(matrix));
}
