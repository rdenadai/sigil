#ifndef SIGIL_STD_RESULTS_H
#define SIGIL_STD_RESULTS_H

#include "../runtime_internal.h"

/* Result boxes that the natives of std.files.io, std.network.net and std.files.fs return.
 *
 * A native that waits returns a cold Task whose result is a box the awaiting code
 * copies. One of std.files.fs writes the Result through its last argument. Both have the
 * layout the compiler gives to the Sigil types: a Result is {ok, success, error}
 * and a record is its fields in order. */

/* The reasons of the errors, in the order of the variants in src/std/ (tests/codegen/test_std_reasons.py compares
 * them). An OTHER is Other { errno }. */
enum {
    IO_NOT_FOUND,
    IO_PERMISSION_DENIED,
    IO_ALREADY_EXISTS,
    IO_IS_DIRECTORY,
    IO_NOT_DIRECTORY,
    IO_NOT_EMPTY,
    IO_NO_SPACE,
    IO_INVALID_DATA,
    IO_INVALID_ARGUMENT,
    IO_CLOSED,
    IO_OTHER
};
enum {
    NET_INVALID_ARGUMENT,
    NET_DNS_FAILED,
    NET_CONNECTION_REFUSED,
    NET_CONNECTION_RESET,
    NET_NETWORK_UNREACHABLE,
    NET_TIMED_OUT,
    NET_CLOSED,
    NET_BACKPRESSURE,
    NET_ADDRESS_IN_USE,
    NET_PERMISSION_DENIED,
    NET_TLS_FAILED,
    NET_OTHER
};
enum {
    PROCESS_INVALID_ARGUMENT,
    PROCESS_NOT_FOUND,
    PROCESS_PERMISSION_DENIED,
    PROCESS_CLOSED,
    PROCESS_BACKPRESSURE,
    PROCESS_OTHER
};
enum {
    SHARED_INVALID_ARGUMENT,
    SHARED_NOT_FOUND,
    SHARED_ALREADY_EXISTS,
    SHARED_PERMISSION_DENIED,
    SHARED_OTHER
};
enum { WORKER_TRAPPED, WORKER_CANCELLED, WORKER_FAILED, WORKER_CLOSED, WORKER_INVALID_ARGUMENT, WORKER_OTHER };
enum { RANDOM_INVALID_ARGUMENT, RANDOM_UNAVAILABLE };

/* Why something failed: the number of a reason, and for an Other its errno, or 0 when the system gave none. */
typedef struct {
    int32_t reason;
    int32_t number; /* NO_NUMBER for a reason without fields */
} cause;

enum { NO_NUMBER = -1 };

static inline cause because(int32_t reason) {
    return (cause){reason, NO_NUMBER};
}

static inline cause because_other(int32_t reason, int32_t number) {
    return (cause){reason, number};
}

/* IoError, NetError, ProcessError, SharedError, WorkerError and RandomError */
typedef struct {
    void *reason;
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

/* Takes over the message. */
static inline std_error new_error(cause why, sigil_string *message) {
    void *reason = why.number == NO_NUMBER ? sigil_enum_unit((uint64_t)why.reason)
                                           : sigil_enum_with_number((uint64_t)why.reason, why.number);
    return (std_error){reason, message};
}

static inline void release_error(std_error *error) {
    sigil_enum_release(error->reason);
    sigil_string_release(error->message);
}

static inline void release_none_result(void *value) {
    none_result *result = value;
    release_error(&result->error);
    free(result);
}

#endif
