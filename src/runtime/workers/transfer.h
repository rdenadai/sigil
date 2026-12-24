#ifndef SIGIL_TRANSFER_H
#define SIGIL_TRANSFER_H

#include "../runtime_internal.h"

/* How a value crosses from one worker to another (SEP-045): as a deep copy, or as it is when nothing else refers
 * to any part of it. The compiler describes each type that crosses with constants of these structs. */

typedef enum {
    SHAPE_STRING,
    SHAPE_COMPLEX,
    SHAPE_LIST, /* also a tuple of any length */
    SHAPE_SET,
    SHAPE_ARRAY,
    SHAPE_MAP,    /* parts: the key and the value */
    SHAPE_STRUCT, /* a record or a fixed tuple */
    SHAPE_OPTION,
    SHAPE_RESULT, /* parts: the success and the error */
    SHAPE_UNION,  /* one part for each member */
    SHAPE_HANDLE,
    SHAPE_ENUM, /* one part for each variant: its fields */
    SHAPE_MATRIX, /* `share` copies it */
} sigil_shape_kind;

typedef struct sigil_shape sigil_shape;

typedef struct {
    uint64_t offset;
    /* NULL when the bytes of the value are all of it. */
    const sigil_shape *shape;
} sigil_shape_part;

struct sigil_shape {
    uint32_t kind;
    uint32_t part_count;
    const sigil_shape_part *parts;
    /* SHAPE_HANDLE: a new handle to the same native object, for another worker. SHAPE_MATRIX: a copy. */
    void *(*share)(void *handle);
    /* SHAPE_HANDLE: called by the worker that gets the handle, or NULL. */
    void (*adopt)(void *handle);
};

/* A type whose values cross. */
typedef struct {
    const sigil_type_ops *ops;
    const sigil_shape *shape;
    uint8_t has_channel_ends;
} sigil_message_type;

/* The slot holds a value that the caller owns. Afterwards nothing outside the slot refers to any part of it. */
void sigil_transfer(const sigil_message_type *type, void *slot);
/* The value has arrived at the worker that calls this. */
void sigil_message_adopt(const sigil_message_type *type, void *slot);
void sigil_message_release(const sigil_message_type *type, void *slot);

#endif
