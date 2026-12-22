#ifndef SIGIL_STD_STREAMS_H
#define SIGIL_STD_STREAMS_H

#include "results.h"

#include <stdio.h>
#include <uv.h>

/* The byte streams of std.net (SEP-040): read, write and close over a libuv stream handle.
 * Everything here runs on the loop thread. */

typedef struct sigil_stream sigil_stream;

/* An error that is not a Sigil value yet. `code` is NULL when nothing failed. */
typedef struct {
    const char *code;
    char message[320];
} failure;

static inline failure failed(const char *code, const char *operation, const char *reason) {
    failure result = {.code = code};
    snprintf(result.message, sizeof(result.message), "%s: %s", operation, reason);
    return result;
}

static inline std_error failure_error(const failure *error) {
    return (std_error){text(error->code), text(error->message)};
}

/* The NetError code of a libuv status. */
const char *sigil_net_error_code(int status);

/* A TCP stream with no Sigil alias yet. Its native handle holds it until the close callback. */
sigil_stream *sigil_stream_new_tcp(void);
uv_stream_t *sigil_stream_handle(sigil_stream *stream);
/* Close without draining: pending reads fail, unfinished writes are cancelled. */
void sigil_stream_abandon(sigil_stream *stream);
void sigil_stream_retain(sigil_stream *stream);
void sigil_stream_release(sigil_stream *stream);

#endif
