#ifndef SIGIL_STD_STREAMS_H
#define SIGIL_STD_STREAMS_H

#include "results.h"

#include <stdio.h>
#include <uv.h>

/* The byte streams of std.net and std.process (SEP-040, SEP-044): read, write and close over a libuv
 * stream handle, a TCP connection or a pipe to a child process.
 * Everything here runs on the loop thread. */

typedef struct sigil_stream sigil_stream;

enum { STREAM_READS = 1, STREAM_WRITES = 2 };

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
/* A pipe that uv_spawn connects to a child. Its errors use the codes of ProcessError. */
sigil_stream *sigil_stream_new_pipe(uint8_t access);
uv_stream_t *sigil_stream_handle(sigil_stream *stream);
/* Close without draining: pending reads fail, unfinished writes are cancelled. */
void sigil_stream_abandon(sigil_stream *stream);
void sigil_stream_retain(sigil_stream *stream);
void sigil_stream_release(sigil_stream *stream);

#endif
