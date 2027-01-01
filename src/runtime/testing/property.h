#ifndef SIGIL_TESTING_PROPERTY_H
#define SIGIL_TESTING_PROPERTY_H

#include "../portability.h"
#include "../runtime_internal.h"

/* Property tests (SEP-054). Every random decision of a case is one choice: a number from 0 to
 * `last`, where a smaller number means a simpler value. The list of its choices alone rebuilds a case. */

/* Where the choices of a value start, to make another one in its place. */
uint64_t sigil_choices_mark(void);
/* Drop the choices since the mark, because they gave a value that its condition refuses. A replayed case ends here. */
void sigil_choices_reject(uint64_t mark);
/* Make values as in a case of this size, if it is larger than the case. Returns the size asked for before. */
uint64_t sigil_grow_values(uint64_t size);
/* Whether the case has made refused values for too long. */
uint8_t sigil_refused_too_long(void);
/* End the program: no value of the type satisfies the condition, as far as this many attempts can tell.
 * Without an attempt the condition contradicts itself. */
SIGIL_NORETURN void sigil_no_valid_value(const char *type, const char *condition, uint64_t attempts);
double sigil_draw_float64(double low, double high);

/* The next choice. `fresh` is the number a new case makes up; a replayed case reads its own instead. */
uint64_t sigil_choice(uint64_t last, uint64_t fresh);
/* Whether new choices are made up, so that `fresh` matters. */
uint8_t sigil_choices_are_fresh(void);
uint64_t sigil_random(void);
/* A random number from 0 to `last`. */
uint64_t sigil_random_up_to(uint64_t last);
/* The largest collection of this case. */
uint64_t sigil_case_size(void);

/* Draw a number from `low` to `high`. */
int64_t sigil_choose_integer(int64_t low, int64_t high);
/* The number that a solver found for the next argument. Returns 0 when there is none. */
uint8_t sigil_next_suggestion(int64_t *number);
/* Make the choices that draw this number, or the nearest one from `low` to `high`. */
int64_t sigil_choose_given_integer(int64_t number, int64_t low, int64_t high);

typedef enum {
    SHAPE_OPAQUE, /* shown by its type name */
    SHAPE_NONE,
    SHAPE_BOOL,
    SHAPE_BYTE,
    SHAPE_CHAR,
    SHAPE_INT8,
    SHAPE_INT32,
    SHAPE_INT64,
    SHAPE_FLOAT32,
    SHAPE_FLOAT64,
    SHAPE_STRING,
    SHAPE_LIST,
    SHAPE_SET,
    SHAPE_MAP,
    SHAPE_ARRAY,
    SHAPE_VARIADIC_TUPLE,
    SHAPE_TUPLE,
    SHAPE_OPTION,
    SHAPE_RESULT,
    SHAPE_UNION,
    SHAPE_RECORD,
    SHAPE_CELL, /* a pointer to a large field of a record */
    SHAPE_NATIVE_UNION, /* a uint32_t tag followed by separate fields at their native sizes */
    SHAPE_ENUM,         /* one pointer to a cell; the parts are the fields of each variant */
} shape_kind;

/* The condition of a refinement type, and what the compiler could read in it: a range for numbers, whose
 * integers are `step * n + remainder`, and a length for texts and tuples. Values outside never satisfy the
 * condition; for the others `holds` decides. */
typedef struct {
    uint8_t (*holds)(const void *value);
    const char *name;
    const char *condition; /* as the program writes it */
    int64_t low, high, step, remainder;
    double low_float, high_float; /* infinite without a limit */
    uint64_t shortest, longest;
} refinement;

/* How the values of a type lie in memory. The compiler emits one constant per type; the order of the
 * fields and the numbers of shape_kind are those of src/codegen/properties.py. */
typedef struct shape {
    uint64_t kind;
    const sigil_type_ops *ops; /* NULL for a type that no container holds */
    const char *name;          /* the type, as Sigil writes it */
    uint64_t length;           /* the elements of an array */
    uint64_t count;            /* the parts: element types, union members or record fields */
    const struct shape *const *parts;
    const uint64_t *offsets;        /* where each part starts, for the kinds that hold their parts inline */
    const char *const *field_names; /* SHAPE_RECORD */
    const refinement *refinement;   /* NULL for a type without a condition */
} shape;

void sigil_generate(const shape *shape, void *value, unsigned depth);

typedef struct {
    char *bytes;
    size_t length;
    size_t capacity;
} text_buffer;
/* Append the value to `text` as Sigil source. */
void sigil_show(const shape *shape, const void *value, text_buffer *text);
void sigil_text_add(text_buffer *text, const char *bytes, size_t length);

#endif
