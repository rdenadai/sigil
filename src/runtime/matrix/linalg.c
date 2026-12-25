/* Equations, least squares, and what they say about a matrix, for std.numbers.linalg. Every matrix here holds float64.
 *
 * The factors are found in a copy whose rows and columns are divided by powers of two. That rounds nothing, keeps the
 * steps in the range of a float64, and a unit such as milligrams for kilograms does not make a matrix look singular. */
#include "kernels.h"

#include <float.h>
#include <math.h>

/* Columns that are worked on together, so what they read again and again stays in the cache. */
#define BLOCK 48

typedef struct {
    uint8_t present;
    sigil_matrix *value;
} optional_matrix;

static double *numbers_of(const sigil_matrix *matrix) { return (double *)(void *)matrix->data; }

static sigil_matrix *new_matrix(const char *operation, int64_t rank, int64_t first, int64_t second) {
    const int64_t shape[] = {first, second};
    return sigil_matrix_allocate(operation, SIGIL_MATRIX_FLOAT64, rank, shape);
}

/* Eight bytes for each row or column: an exponent of two, an index, or an address */
static void *new_slots(const char *operation, int64_t count) {
    void *values = calloc((size_t)count + 1, sizeof(int64_t));
    if (values == NULL) {
        sigil_matrix_note note = {0};
        sigil_matrix_no_memory(1, &count, &note);
        sigil_matrix_stop(operation, &note);
    }
    return values;
}

static int all_finite(const sigil_matrix *matrix) {
    const double *values = numbers_of(matrix);
    for (int64_t index = 0; index < matrix->size; ++index)
        if (!isfinite(values[index])) return 0;
    return 1;
}

static void fill(sigil_matrix *matrix, double value) {
    for (int64_t index = 0; index < matrix->size; ++index) numbers_of(matrix)[index] = value;
}

/* The exponent of the largest of some values: the values divided by this power of two are below 1. */
static int64_t exponent_of(const double *values, int64_t count, int64_t step) {
    double largest = 0;
    int exponent = 0;
    for (int64_t index = 0; index < count; ++index) {
        double value = fabs(values[index * step]);
        if (value > largest && isfinite(value)) largest = value;
    }
    frexp(largest, &exponent);
    return exponent;
}

/* Multiplies by a power of two. An exponent outside an int already gives 0 or infinity before its end. */
static double scaled(double value, int64_t exponent) {
    return ldexp(value, exponent < -5000 ? -5000 : exponent > 5000 ? 5000 : (int)exponent);
}

/* The sums of four places at a time, which the processor can add side by side. */
static double dot(const double *left, const double *right, int64_t count) {
    double sums[4] = {0};
    int64_t index = 0;
    for (; index + 4 <= count; index += 4)
        for (int lane = 0; lane < 4; ++lane) sums[lane] += left[index + lane] * right[index + lane];
    for (; index < count; ++index) sums[0] += left[index] * right[index];
    return (sums[0] + sums[1]) + (sums[2] + sums[3]);
}

static void subtract_multiple(double *restrict target, double factor, const double *restrict source, int64_t count) {
    for (int64_t index = 0; index < count; ++index) target[index] -= factor * source[index];
}

/* A square matrix as L U with its rows in another order. L has ones on its diagonal, which are not stored. */
typedef struct {
    int64_t size;
    double *values;
    int64_t *pivots;  /* step k swapped row k and this one */
    int64_t *rows;    /* the exponents that the rows and columns were divided by */
    int64_t *columns;
    double norm; /* the largest sum of a column, before the factors were found */
    sigil_matrix *storage;
} factors;

static void release_factors(factors *found) {
    sigil_matrix_release(found->storage);
    free(found->pivots);
    free(found->rows);
    free(found->columns);
}

static void swap_rows(double *values, int64_t width, int64_t first, int64_t second) {
    if (first == second) return;
    for (int64_t column = 0; column < width; ++column) {
        double kept = values[first * width + column];
        values[first * width + column] = values[second * width + column];
        values[second * width + column] = kept;
    }
}

/* Finds L and U in place. Returns 0 when a pivot is zero. */
static int eliminate(double *values, int64_t size, int64_t *pivots) {
    for (int64_t start = 0; start < size; start += BLOCK) {
        int64_t stop = start + BLOCK < size ? start + BLOCK : size;
        for (int64_t k = start; k < stop; ++k) {
            int64_t best = k;
            for (int64_t i = k + 1; i < size; ++i)
                if (fabs(values[i * size + k]) > fabs(values[best * size + k])) best = i;
            pivots[k] = best;
            swap_rows(values, size, k, best);
            const double *row = values + k * size;
            if (row[k] == 0) return 0;
            for (int64_t i = k + 1; i < size; ++i) {
                double *below = values + i * size;
                below[k] /= row[k];
                subtract_multiple(below + k + 1, below[k], row + k + 1, stop - k - 1);
            }
        }
        /* The columns after the block, first in the rows of the block, and then in the rows below it */
        for (int64_t i = start + 1; i < size; ++i)
            for (int64_t k = start; k < (i < stop ? i : stop); ++k)
                subtract_multiple(values + i * size + stop, values[i * size + k], values + k * size + stop, size - stop);
    }
    return 1;
}

/* Returns 0 when the matrix is singular. The factors have to be released in both cases. */
static int factor(const char *operation, const sigil_matrix *matrix, factors *found) {
    int64_t size = matrix->shape[0];
    found->size = size;
    found->storage = new_matrix(operation, 2, size, size);
    found->values = numbers_of(found->storage);
    found->pivots = new_slots(operation, size);
    found->rows = new_slots(operation, size);
    found->columns = new_slots(operation, size);
    found->norm = 0;
    for (int64_t i = 0; i < size; ++i) {
        const double *source = numbers_of(matrix) + i * size;
        found->rows[i] = exponent_of(source, size, 1);
        for (int64_t j = 0; j < size; ++j) found->values[i * size + j] = scaled(source[j], -found->rows[i]);
    }
    for (int64_t j = 0; j < size; ++j) {
        double sum = 0;
        found->columns[j] = exponent_of(found->values + j, size, size);
        for (int64_t i = 0; i < size; ++i) {
            /* From the matrix itself: the value in the copy can have lost digits below the range of a float64. */
            double value = scaled(numbers_of(matrix)[i * size + j], -found->rows[i] - found->columns[j]);
            found->values[i * size + j] = value;
            sum += fabs(value);
        }
        found->norm = sum > found->norm ? sum : found->norm;
    }
    return eliminate(found->values, size, found->pivots);
}

/* Solves L U x = b in place, for `width` columns of `values` that lie `stride` apart from one row to the next. */
static void substitute(const factors *found, double *values, int64_t stride, int64_t width) {
    int64_t size = found->size;
    for (int64_t i = 1; i < size; ++i)
        for (int64_t k = 0; k < i; ++k)
            subtract_multiple(values + i * stride, found->values[i * size + k], values + k * stride, width);
    for (int64_t i = size - 1; i >= 0; --i) {
        for (int64_t k = i + 1; k < size; ++k)
            subtract_multiple(values + i * stride, found->values[i * size + k], values + k * stride, width);
        for (int64_t j = 0; j < width; ++j) values[i * stride + j] /= found->values[i * size + i];
    }
}

/* Solves the equations for one column, with the rows of `x` in the order of the matrix, or for its transpose. */
static void solve_column(const factors *found, double *x, int transposed) {
    int64_t size = found->size;
    if (!transposed) {
        for (int64_t k = 0; k < size; ++k) swap_rows(x, 1, k, found->pivots[k]);
        substitute(found, x, 1, 1);
        return;
    }
    for (int64_t k = 0; k < size; ++k) {
        x[k] /= found->values[k * size + k];
        subtract_multiple(x + k + 1, x[k], found->values + k * size + k + 1, size - k - 1);
    }
    for (int64_t k = size - 1; k > 0; --k) subtract_multiple(x, x[k], found->values + k * size, k);
    for (int64_t k = size - 1; k >= 0; --k) swap_rows(x, 1, k, found->pivots[k]);
}

static double sum_of_sizes(const double *values, int64_t count) {
    double sum = 0;
    for (int64_t index = 0; index < count; ++index) sum += fabs(values[index]);
    return sum;
}

/* How much of the precision is left in an answer: 1 for all of it, and below the distance between two numbers for none.
 * The norm of the inverse is estimated without the inverse, as Hager and Higham do. */
static double condition(const char *operation, const factors *found) {
    int64_t size = found->size, last = -1;
    if (size == 0) return 1;
    double inverse = 0;
    sigil_matrix *storage = new_matrix(operation, 1, size, 0);
    double *x = numbers_of(storage);
    for (int64_t i = 0; i < size; ++i) x[i] = 1.0 / (double)size;
    for (int round = 0; round < 5; ++round) {
        solve_column(found, x, 0);
        double sum = sum_of_sizes(x, size);
        if (!(sum > inverse)) break;
        inverse = sum;
        for (int64_t i = 0; i < size; ++i) x[i] = x[i] < 0 ? -1 : 1;
        solve_column(found, x, 1);
        int64_t largest = 0;
        for (int64_t i = 1; i < size; ++i)
            if (fabs(x[i]) > fabs(x[largest])) largest = i;
        if (largest == last) break;
        last = largest;
        for (int64_t i = 0; i < size; ++i) x[i] = i == largest;
    }
    /* A second question, for the few matrices that hide from the first ones */
    for (int64_t i = 0; i < size; ++i) x[i] = (i % 2 == 0 ? 1 : -1) * (1 + (double)i / (double)(size > 1 ? size - 1 : 1));
    solve_column(found, x, 0);
    double other = 2 * sum_of_sizes(x, size) / (3 * (double)size);
    inverse = other > inverse ? other : inverse;
    sigil_matrix_release(storage);
    return 1 / found->norm / inverse;
}

/* The `x` with a x = b, or nothing for a matrix that is singular as far as numbers `epsilon` apart can tell. */
void sigil_linalg_solve(const sigil_matrix *a, const sigil_matrix *b, double epsilon, optional_matrix *result) {
    const char *operation = "linalg.solve";
    int64_t size = a->shape[0], width = b->rank == 1 ? 1 : b->shape[1];
    memset(result, 0, sizeof(*result));
    if (!all_finite(a)) {
        result->value = new_matrix(operation, b->rank, size, width);
        result->present = 1;
        fill(result->value, NAN);
        return;
    }
    factors found;
    /* A NaN is not below the limit either, and comes from numbers beyond the range of a float64. */
    if (!factor(operation, a, &found) || !(condition(operation, &found) >= epsilon)) {
        release_factors(&found);
        return;
    }
    sigil_matrix *answer = new_matrix(operation, b->rank, size, width);
    double *x = numbers_of(answer);
    int64_t *exponents = new_slots(operation, width);
    for (int64_t j = 0; j < width; ++j) {
        exponents[j] = INT64_MIN;
        for (int64_t i = 0; i < size; ++i) {
            double value = numbers_of(b)[i * width + j];
            int exponent = 0;
            if (value == 0 || !isfinite(value)) continue;
            frexp(value, &exponent);
            if (exponent - found.rows[i] > exponents[j]) exponents[j] = exponent - found.rows[i];
        }
        if (exponents[j] == INT64_MIN) exponents[j] = 0;
    }
    for (int64_t i = 0; i < size; ++i)
        for (int64_t j = 0; j < width; ++j)
            x[i * width + j] = scaled(numbers_of(b)[i * width + j], -found.rows[i] - exponents[j]);
    for (int64_t k = 0; k < size; ++k) swap_rows(x, width, k, found.pivots[k]);
    for (int64_t j = 0; j < width; j += BLOCK) substitute(&found, x + j, width, j + BLOCK < width ? BLOCK : width - j);
    for (int64_t i = 0; i < size; ++i)
        for (int64_t j = 0; j < width; ++j)
            x[i * width + j] = scaled(x[i * width + j], exponents[j] - found.columns[i]);
    free(exponents);
    release_factors(&found);
    result->value = answer;
    result->present = 1;
}

double sigil_linalg_determinant(const sigil_matrix *a) {
    if (!all_finite(a)) return NAN;
    factors found;
    double product = 0;
    if (factor("linalg.determinant", a, &found)) {
        int64_t exponent = 0;
        product = 1;
        for (int64_t k = 0; k < found.size; ++k) {
            int part = 0;
            double pivot = found.values[k * found.size + k];
            product = frexp(product * (found.pivots[k] == k ? pivot : -pivot), &part);
            exponent += part + found.rows[k] + found.columns[k];
        }
        product = scaled(product, exponent);
    }
    release_factors(&found);
    return product;
}

/* Makes the columns below the diagonal zero by reflections, taking the longest column first, and does the same to the
 * columns after the first `count`. The columns are swapped with their `order`. Returns the number of columns before all
 * that is left is noise beside the first one. */
static int64_t reflect(double **columns, int64_t *order, int64_t height, int64_t count, int64_t all, double epsilon) {
    double limit = 0;
    int64_t steps = height < count ? height : count;
    for (int64_t k = 0; k < steps; ++k) {
        int64_t longest = k;
        double square = -1;
        for (int64_t j = k; j < count; ++j) {
            double length = dot(columns[j] + k, columns[j] + k, height - k);
            if (length > square) square = length, longest = j;
        }
        double norm = sqrt(square);
        if (k == 0) limit = norm * epsilon * (double)(height > count ? height : count);
        if (norm <= limit) return k;
        double *axis = columns[longest];
        int64_t index = order[longest];
        columns[longest] = columns[k], order[longest] = order[k];
        columns[k] = axis, order[k] = index;
        double first = axis[k], part = 1 / (norm * (norm + fabs(first)));
        axis[k] = first < 0 ? first - norm : first + norm;
        for (int64_t j = k + 1; j < all; ++j)
            subtract_multiple(columns[j] + k, dot(axis + k, columns[j] + k, height - k) * part, axis + k, height - k);
        axis[k] = first < 0 ? norm : -norm;
    }
    return steps;
}

/* The columns of `a` and `b` as rows of a new matrix, each divided by a power of two. */
static double **columns_of(const char *operation, const sigil_matrix *a, const sigil_matrix *b, int64_t *exponents,
                           sigil_matrix **storage) {
    int64_t height = a->shape[0], width = a->shape[1], more = b->rank == 1 ? 1 : b->shape[1];
    double **columns = new_slots(operation, width + more);
    *storage = new_matrix(operation, 2, width + more, height);
    for (int64_t j = 0; j < width + more; ++j) {
        const double *source = j < width ? numbers_of(a) + j : numbers_of(b) + (j - width);
        int64_t step = j < width ? width : more;
        columns[j] = numbers_of(*storage) + j * height;
        exponents[j] = exponent_of(source, height, step);
        for (int64_t i = 0; i < height; ++i) columns[j][i] = scaled(source[i * step], -exponents[j]);
    }
    return columns;
}

/* The `x` that brings a x closest to b, or nothing when a column of `a` says nothing new. */
void sigil_linalg_least_squares(const sigil_matrix *a, const sigil_matrix *b, double epsilon, optional_matrix *result) {
    const char *operation = "linalg.least_squares";
    int64_t height = a->shape[0], count = a->shape[1], width = b->rank == 1 ? 1 : b->shape[1];
    memset(result, 0, sizeof(*result));
    sigil_matrix *answer = new_matrix(operation, b->rank, count, width), *storage;
    if (!all_finite(a)) {
        fill(answer, NAN);
        result->value = answer;
        result->present = 1;
        return;
    }
    int64_t *order = new_slots(operation, count), *exponents = new_slots(operation, count + width);
    for (int64_t j = 0; j < count; ++j) order[j] = j;
    double **columns = columns_of(operation, a, b, exponents, &storage);
    if (reflect(columns, order, height, count, count + width, epsilon) == count) {
        for (int64_t j = 0; j < width; ++j) {
            double *values = columns[count + j];
            for (int64_t k = count - 1; k >= 0; --k) {
                values[k] /= columns[k][k];
                subtract_multiple(values, values[k], columns[k], k);
                numbers_of(answer)[order[k] * width + j] = scaled(values[k], exponents[count + j] - exponents[order[k]]);
            }
        }
        result->value = answer;
        result->present = 1;
    } else {
        sigil_matrix_release(answer);
    }
    sigil_matrix_release(storage);
    free(columns);
    free(exponents);
    free(order);
}

/* How many rows are no sum of the others, as far as numbers `epsilon` apart can tell. A small column is noise here, so
 * all of them are divided by the same power of two. */
int64_t sigil_linalg_rank(const sigil_matrix *a, double epsilon) {
    const char *operation = "linalg.rank";
    int64_t height = a->shape[0], width = a->shape[1], exponent = exponent_of(numbers_of(a), a->size, 1);
    int64_t *order = new_slots(operation, width);
    double **columns = new_slots(operation, width);
    sigil_matrix *storage = new_matrix(operation, 2, width, height);
    for (int64_t j = 0; j < width; ++j) {
        columns[j] = numbers_of(storage) + j * height;
        for (int64_t i = 0; i < height; ++i) columns[j][i] = scaled(numbers_of(a)[i * width + j], -exponent);
    }
    int64_t rank = reflect(columns, order, height, width, width, epsilon);
    sigil_matrix_release(storage);
    free(columns);
    free(order);
    return rank;
}

double sigil_linalg_norm(const sigil_matrix *a) {
    const double *values = numbers_of(a);
    double square = dot(values, values, a->size);
    if (square > 1e-280 && square < 1e300) return sqrt(square);
    /* The squares may be outside the range of a float64. */
    int64_t exponent = exponent_of(values, a->size, 1);
    int infinite = 0;
    square = 0;
    for (int64_t index = 0; index < a->size; ++index) {
        double value = scaled(values[index], -exponent);
        if (isnan(value)) return value;
        infinite |= isinf(value);
        square += value * value;
    }
    return infinite ? INFINITY : scaled(sqrt(square), exponent);
}

/* The nearest float32 of each element */
sigil_matrix *sigil_linalg_narrow(const sigil_matrix *a) {
    sigil_matrix *result = sigil_matrix_allocate("linalg.narrow", SIGIL_MATRIX_FLOAT32, a->rank, a->shape);
    for (int64_t index = 0; index < a->size; ++index)
        ((float *)(void *)result->data)[index] = (float)numbers_of(a)[index];
    return result;
}
