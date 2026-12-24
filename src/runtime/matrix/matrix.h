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

/* A new matrix with every element zero. A shape that has no matrix, and a failed allocation, stop the program;
 * `operation` names what asked for it. */
sigil_matrix *sigil_matrix_allocate(const char *operation, sigil_matrix_dtype dtype, int64_t rank,
                                    const int64_t *shape);
void sigil_matrix_release(sigil_matrix *matrix);
/* Starts the line of an error on stderr; finish it with sigil_matrix_stop. */
void sigil_matrix_error(const char *operation, const char *format, ...);
void sigil_matrix_put_shape(int64_t rank, const int64_t *shape);
void sigil_matrix_stop(void);

#endif
