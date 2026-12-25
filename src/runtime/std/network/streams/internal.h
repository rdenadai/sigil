#ifndef SIGIL_STD_STREAMS_INTERNAL_H
#define SIGIL_STD_STREAMS_INTERNAL_H

#include "../../../lists_internal.h"
#include "../../../tasks/tasks.h"
#include "../streams.h"

/* What the files of the streams share: streams.c opens and closes them, reads.c and writes.c move the
 * bytes, and secure.c puts TLS in between when a stream has a session of it. */

/* A write goes to libuv one chunk at a time, so a cancelled write stops at the next chunk. */
enum { CHUNK = 64 * 1024, CHUNK_LIMIT = 16 };

/* DRAINING: net.close waits for the accepted writes. CLOSING: uv_close was called. */
enum { OPEN, DRAINING, CLOSING, CLOSED };

typedef struct reader {
    sigil_task *task;
    sigil_stream *stream;
    int32_t count;
    const sigil_type_ops *byte_ops;
    uint8_t collect; /* read to the end, into `collected` */
    uint8_t *collected;
    size_t collected_size;
    size_t capacity;
    struct reader *previous;
    struct reader *next;
} reader;

/* An admitted write: the snapshot of its data, in FIFO order. */
typedef struct outgoing {
    sigil_task *task; /* NULL once cancelled */
    uint8_t *bytes;
    size_t size;
    size_t offset;
    uint8_t oversized;
    uint8_t cancelled_in_drain;
    struct outgoing *next;
} outgoing;

typedef struct closer {
    sigil_task *task;
    sigil_stream *stream;
    struct closer *next;
} closer;

/* What TLS adds to a stream. */
typedef struct {
    tls_session *session; /* or NULL */
    uint8_t greeted;
    uint8_t is_client;
    uint8_t has_read;     /* a reader got data */
    uv_timer_t *farewell; /* the limit of a close that waits for the server, or NULL */
    failure broken; /* sticky; its message does not name the operation */
    void (*on_greeted)(void *owner, const failure *error); /* of a connect that waits, or NULL */
    void *owner;
} security;

struct sigil_stream {
    uint64_t aliases; /* Sigil values and I/O Tasks that name the stream */
    uint8_t has_handle; /* until the close callback */
    uint8_t busy;       /* `sigil_stream_enter` calls that have not left */
    uint8_t dropped;    /* the last alias went meanwhile */
    struct sockaddr_in6 peer; /* or a sockaddr_in, which is smaller; not for a pipe */
    uint8_t pipe;     /* a pipe to a child process, whose errors are a ProcessError */
    uint8_t access;   /* STREAM_READS and STREAM_WRITES */
    uint8_t state;
    uint8_t reading;
    uint8_t at_eof;
    int read_failure; /* sticky: after a reset the socket would report a clean end */
    uint8_t writing;  /* the first write has a chunk in libuv */
    size_t chunk;
    reader *first_reader;
    reader *last_reader;
    outgoing *first_write;
    outgoing *last_write;
    closer *closers;
    failure outcome; /* what every net.close returns */
    security tls;
    union {
        uv_tcp_t tcp;
        uv_pipe_t pipe;
    } handle;
    uv_write_t request;
};

/* errors */

static inline cause status_cause(const sigil_stream *stream, int status) {
    if (!stream->pipe) return sigil_net_cause(status);
    if (status == UV_EPIPE || status == UV_ECONNRESET) return because(PROCESS_CLOSED);
    return because_other(PROCESS_OTHER, system_number(status));
}

static inline failure failed_status(const sigil_stream *stream, const char *operation, int status) {
    return failed(status_cause(stream, status), operation, uv_strerror(status));
}

static inline cause either(const sigil_stream *stream, int32_t net_reason, int32_t process_reason) {
    return because(stream->pipe ? process_reason : net_reason);
}

static inline failure stream_closed(const sigil_stream *stream, const char *operation) {
    return failed(either(stream, NET_CLOSED, PROCESS_CLOSED), operation, "the stream is closed");
}

static inline failure broken_connection(const sigil_stream *stream, const char *operation) {
    return failed(stream->tls.broken.why, operation, stream->tls.broken.message);
}

/* A none_result: Ok(None), or the failure. */
static inline void complete_none(sigil_task *task, const failure *error) {
    none_result *result = allocate(sizeof(*result));
    result->ok = !error->happened;
    if (!result->ok) result->error = failure_error(error);
    sigil_task_complete(task, result);
}

/* streams.c */

/* What goes on after it completes a Task runs between these two. The Task can have the last alias, and the stream then
 * closes when all is done, not in the middle. */
void sigil_stream_enter(sigil_stream *stream);
void sigil_stream_leave(sigil_stream *stream);
/* Release the native handle. Pending Tasks settle in its callback: this runs inside releases and stop
 * callbacks, where another Task must not finish. */
void sigil_stream_close_handle(sigil_stream *stream);

/* reads.c */

/* End every pending read: with the failure, or at EOF with None when there is none. */
void sigil_stream_end_reads(sigil_stream *stream, const failure *error);
/* Read from the socket only while somebody waits for its bytes. */
void sigil_stream_update_reading(sigil_stream *stream);

/* writes.c */

/* Forget the first write. */
void sigil_stream_pop_write(sigil_stream *stream);
/* Send the next chunk, in FIFO order. A drained stream that is closing then releases its handle. */
void sigil_stream_send_next(sigil_stream *stream);
/* The chunk of the first write has left, or failed with the status. */
void sigil_stream_chunk_sent(sigil_stream *stream, int status);

/* secure.c */

typedef enum { WIRE_PROTOCOL, WIRE_DATA, WIRE_GOODBYE } wire_kind;

/* Send what the session has for the peer. Returns 1 when something is on its way, 0 when there is nothing, or the
 * status of the failure. */
int sigil_stream_send_wire(sigil_stream *stream, wire_kind kind);
/* Go on with the greeting, if it is not over. Returns whether data can come and go. */
uint8_t sigil_stream_can_exchange(sigil_stream *stream);
/* Forget the wait for the end of the server. */
void sigil_stream_end_farewell(sigil_stream *stream);
/* Encrypt and send the chunk of the first write. When that fails, no write is left: all have the failure. */
uint8_t sigil_stream_send_secure(sigil_stream *stream, const uint8_t *bytes, size_t size);
/* Nothing more comes or goes. Everybody who waits hears why, and so does everybody who asks later. */
void sigil_stream_break(sigil_stream *stream, cause why, const char *reason);

#endif
