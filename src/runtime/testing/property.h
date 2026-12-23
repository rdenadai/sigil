#ifndef SIGIL_TESTING_PROPERTY_H
#define SIGIL_TESTING_PROPERTY_H

#include "../runtime_internal.h"

/* Property tests (SEP-054). Every random decision of a case is one choice: a number from 0 to
 * `last`, where a smaller number means a simpler value. The list of its choices alone rebuilds a case. */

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
} shape_kind;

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
