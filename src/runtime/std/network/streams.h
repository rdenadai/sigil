#ifndef SIGIL_STD_STREAMS_H
#define SIGIL_STD_STREAMS_H

#include "../results.h"
#include "tls.h"

#include <stdio.h>
#include <uv.h>

/* The byte streams of std.network.net and std.system.process (SEP-040, SEP-044): read, write and close over a libuv
 * stream handle, a TCP connection or a pipe to a child process.
 * Everything here runs on the loop thread. */

typedef struct sigil_stream sigil_stream;

/* Result[TcpStream, NetError] */
typedef struct {
    uint8_t ok;
    sigil_stream *stream;
    std_error error;
} stream_result;

enum { STREAM_READS = 1, STREAM_WRITES = 2 };

/* An error that is not a Sigil value yet, or a zeroed one when nothing failed. */
typedef struct {
    uint8_t happened;
    cause why;
    char message[320];
} failure;

static inline failure failed(cause why, const char *operation, const char *reason) {
    failure result = {.happened = 1, .why = why};
    /* A long reason is cut at the size of the message, which is enough to report it. */
    if (snprintf(result.message, sizeof(result.message), "%s: %s", operation, reason) < 0)
        result.message[0] = '\0';
    return result;
}

static inline std_error failure_error(const failure *error) {
    return new_error(error->why, text(error->message));
}

/* The errno of a libuv status. libuv has some of its own, such as those of getaddrinfo, below -3000. */
static inline int32_t system_number(int status) {
    return status < 0 && status > -3000 ? -status : 0;
}

/* The reason of a NetError for a libuv status. */
cause sigil_net_cause(int status);

/* A TCP stream with no Sigil alias yet. Its native handle holds it until the close callback. */
sigil_stream *sigil_stream_new_tcp(void);
/* Remember who is at the other end. The system forgets it when the connection ends. */
void sigil_stream_set_peer(sigil_stream *stream, const struct sockaddr *address);
/* Speak TLS from the first byte on. The stream frees the session. */
void sigil_stream_secure(sigil_stream *stream, tls_session *session);
/* Greet the other side now, and tell how it ended: with a zeroed failure, or with why and a reason without the
 * operation. An abandoned stream tells nothing. */
void sigil_stream_greet(sigil_stream *stream, void (*greeted)(void *owner, const failure *error), void *owner);
/* A pipe that uv_spawn connects to a child. Its errors have the reasons of ProcessError. */
sigil_stream *sigil_stream_new_pipe(uint8_t access);
uv_stream_t *sigil_stream_handle(sigil_stream *stream);
/* Close without draining: pending reads fail, unfinished writes are cancelled. */
void sigil_stream_abandon(sigil_stream *stream);
void sigil_stream_retain(sigil_stream *stream);
void sigil_stream_release(sigil_stream *stream);
/* Free a stream_result of a Task. */
void sigil_stream_release_result(void *value);

#endif
