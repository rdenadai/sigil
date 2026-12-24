#ifndef SIGIL_MATRIX_H
#define SIGIL_MATRIX_H

#include "../runtime_internal.h"

/* The numeric matrix of Matrix[T], in one allocation: this header, the shape, and the elements in row-major order.
 * src/codegen/matrix/layout.py declares the same fields, because the compiler reads and writes elements in place. */
typedef struct sigil_matrix {
    uint64_t refcount;
    int64_t rank;
    int64_t size; /* the number of elements */
    uint8_t dtype;
    uint8_t frozen;
    uint8_t *data;
    int64_t shape[];
} sigil_matrix;

/* The element types, in the order of MATRIX_ELEMENTS in src/analyzer/types.py. A bool takes one byte. */
typedef enum {
    SIGIL_MATRIX_BOOL,
    SIGIL_MATRIX_INT8,
    SIGIL_MATRIX_INT32,
    SIGIL_MATRIX_INT64,
    SIGIL_MATRIX_FLOAT32,
    SIGIL_MATRIX_FLOAT64,
    SIGIL_MATRIX_BYTE /* only the element of a list that a matrix is built from */
} sigil_matrix_dtype;

/* Kept in step with MAX_MATRIX_RANK in src/parser/matrices.py. */
#define SIGIL_MATRIX_MAX_RANK 32

/* The text of an error while it is built. A shape of the largest rank fits. */
typedef struct {
    size_t length;
    char text[1024];
} sigil_matrix_note;

/* Result[..., MatrixError], as compiled code lays it out. */
typedef struct {
    uint8_t ok;
    void *value;
    struct {
        sigil_string *code;
        sigil_string *message;
    } error;
} sigil_matrix_result;

void sigil_matrix_write(sigil_matrix_note *note, const char *format, ...);
/* Writes `[2, 3]`: a shape, or the indices of an element. */
void sigil_matrix_write_shape(sigil_matrix_note *note, int64_t rank, const int64_t *shape);
void sigil_matrix_stop(const char *operation, const sigil_matrix_note *note);
int sigil_matrix_fail(sigil_matrix_result *result, const char *operation, const char *code,
                      const sigil_matrix_note *note);

/* Counts the elements of a shape. Returns NULL, or the code of the problem that the note then explains. */
const char *sigil_matrix_check_shape(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape, int64_t *size,
                                     sigil_matrix_note *note);
/* A new matrix with every element zero, or NULL when there is no memory for the shape, which is valid. */
sigil_matrix *sigil_matrix_try_allocate(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape, int64_t size);
/* As above, but a shape that has no matrix and a failed allocation stop the program; `operation` names what asked. */
sigil_matrix *sigil_matrix_allocate(const char *operation, sigil_matrix_dtype dtype, int64_t rank,
                                    const int64_t *shape);
void sigil_matrix_release(sigil_matrix *matrix);

extern const uint8_t sigil_matrix_element_sizes[];

#endif
