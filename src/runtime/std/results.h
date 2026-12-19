#ifndef SIGIL_STD_RESULTS_H
#define SIGIL_STD_RESULTS_H

#include "../runtime_internal.h"

/* Result boxes that the natives of std.io, std.net and std.fs return.
 *
 * A native that waits returns a cold Task whose result is a box the awaiting code
 * copies. One of std.fs writes the Result through its last argument. Both have the
 * layout the compiler gives to the Sigil types: a Result is {ok, success, error}
 * and a record is its fields in order. */

/* IoError and NetError */
typedef struct {
    sigil_string *code;
    sigil_string *message;
} std_error;

/* Result[None, IoError] and Result[None, NetError] */
typedef struct {
    uint8_t ok;
    uint8_t none;
    std_error error;
} none_result;

static inline void *allocate(size_t size) {
    void *value = calloc(1, size);
    if (value == NULL) sigil_abort_oom();
    return value;
}

static inline sigil_string *text(const char *value) {
    return sigil_string_from_input((const uint8_t *)value, strlen(value));
}

static inline void release_error(std_error *error) {
    sigil_string_release(error->code);
    sigil_string_release(error->message);
}

static inline void release_none_result(void *value) {
    none_result *result = value;
    release_error(&result->error);
    free(result);
}

#endif
