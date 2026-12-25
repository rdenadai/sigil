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

/* The element types, in the order of MATRIX_ELEMENTS in src/analyzer/types/compatibility.py. A bool takes one byte. */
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

/* The reasons of MatrixError, in the order of the variants of MatrixReason in src/std/numbers/matrix.sl
 * (tests/codegen/test_std_reasons.py compares them). */
typedef enum {
    MATRIX_FINE = -1,
    MATRIX_RAGGED,
    MATRIX_CONVERSION,
    MATRIX_OVERFLOW,
    MATRIX_RANK,
    MATRIX_LENGTH,
    MATRIX_SHAPE,
    MATRIX_SIZE,
    MATRIX_MEMORY
} sigil_matrix_problem;

/* Result[..., MatrixError], as compiled code lays it out. */
typedef struct {
    uint8_t ok;
    void *value;
    struct {
        void *reason;
        sigil_string *message;
    } error;
} sigil_matrix_result;

void sigil_matrix_write(sigil_matrix_note *note, const char *format, ...);
/* Writes `[2, 3]`: a shape, or the indices of an element. */
void sigil_matrix_write_shape(sigil_matrix_note *note, int64_t rank, const int64_t *shape);
/* Writes the indices of the element at a position in row-major order. */
void sigil_matrix_write_position(sigil_matrix_note *note, const sigil_matrix *matrix, int64_t position);
/* Writes that an allocation failed, and returns the problem for it. */
sigil_matrix_problem sigil_matrix_no_memory(int64_t rank, const int64_t *shape, sigil_matrix_note *note);
void sigil_matrix_stop(const char *operation, const sigil_matrix_note *note);
int sigil_matrix_fail(sigil_matrix_result *result, const char *operation, sigil_matrix_problem problem,
                      const sigil_matrix_note *note);

/* Counts the elements of a shape. Returns MATRIX_FINE, or the problem that the note then explains. */
sigil_matrix_problem sigil_matrix_check_shape(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape,
                                              int64_t *size, sigil_matrix_note *note);
/* A new matrix with every element zero, or NULL when there is no memory for the shape, which is valid. */
sigil_matrix *sigil_matrix_try_allocate(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape, int64_t size);
/* As above, with elements that the caller writes before anything else can read them. */
sigil_matrix *sigil_matrix_try_reserve(sigil_matrix_dtype dtype, int64_t rank, const int64_t *shape, int64_t size);
/* As sigil_matrix_try_allocate, but a shape that has no matrix and a failed allocation stop the program; `operation`
 * names what asked. */
sigil_matrix *sigil_matrix_allocate(const char *operation, sigil_matrix_dtype dtype, int64_t rank,
                                    const int64_t *shape);
void sigil_matrix_release(sigil_matrix *matrix);

/* The shape that two operands have together, over their first `left_rank` and `right_rank` axes. Returns MATRIX_FINE,
 * or the problem that the note explains. `shape` has room for the largest rank. */
sigil_matrix_problem sigil_matrix_broadcast(const sigil_matrix *left, int64_t left_rank,
                                            const sigil_matrix *right, int64_t right_rank, int64_t *rank,
                                            int64_t *shape, sigil_matrix_note *note);
/* How far each axis of a result with `rank` axes moves in an operand, which gives its first `axes` axes to it. The last
 * of them moves by `unit` elements, and an axis that is broadcast by 0. */
void sigil_matrix_steps(const sigil_matrix *matrix, int64_t axes, int64_t unit, int64_t rank, int64_t *steps);

/* Stops the program when the matrix does not have the axis. */
void sigil_matrix_check_axis(const char *operation, const sigil_matrix *matrix, int64_t axis);

/* Whether a float with `bits` bits of precision holds the integer. */
int sigil_matrix_is_exact(int64_t value, int bits);
int64_t sigil_matrix_read_integer(const uint8_t *data, int64_t index, int dtype);
/* Stores an integer as another numeric type. Returns 0 when the type cannot hold it exactly. */
int sigil_matrix_store_integer(uint8_t *place, sigil_matrix_dtype kind, int64_t value);

extern const uint8_t sigil_matrix_element_sizes[];
extern const char *const sigil_matrix_dtype_names[];

#endif
