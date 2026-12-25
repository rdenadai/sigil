#ifndef SIGIL_DURATION_H
#define SIGIL_DURATION_H

#include <stdint.h>

/* std.chrono.time.Duration: the header of an object, then its only field. */
typedef struct {
    uint64_t refcount;
    const void *vtable;
    uint64_t reserved;
    int64_t nanoseconds;
} duration;

#endif
