#include "../../../portability.h"
#include "internal.h"

#include <errno.h>
#include <sys/socket.h>

/* Reading the byte streams of std.network.net and std.system.process (SEP-040, SEP-044). */

/* Result[Option[list[byte]], NetError] */
typedef struct {
    uint8_t ok;
    struct {
        uint8_t present;
        sigil_list *bytes;
    } data;
    std_error error;
} bytes_result;

/* Result[list[byte], ProcessError] */
typedef struct {
    uint8_t ok;
    sigil_list *bytes;
    std_error error;
} all_bytes_result;

static void complete_collect(reader *waiting, const failure *error) {
    all_bytes_result *result = allocate(sizeof(*result));
    result->ok = error == NULL;
    if (error != NULL) {
        result->error = failure_error(error);
    } else {
        uint8_t *data = waiting->collected;
        size_t capacity = waiting->capacity, length = waiting->collected_size;
        if (length != 0 && length < capacity) {
            uint8_t *packed = realloc(data, length);
            if (packed != NULL) {
                data = packed;
                capacity = length;
            }
        }
        result->bytes = sigil_list_adopt(waiting->byte_ops, data, length, capacity);
        waiting->collected = NULL;
    }
    sigil_task_complete(waiting->task, result);
}

static void complete_read(reader *waiting, const uint8_t *bytes, size_t count, const failure *error) {
    if (waiting->collect) {
        complete_collect(waiting, error);
        return;
    }
    bytes_result *result = allocate(sizeof(*result));
    result->ok = error == NULL;
    if (error != NULL) {
        result->error = failure_error(error);
    } else if (bytes != NULL) {
        result->data.present = 1;
        result->data.bytes = sigil_list_new(waiting->byte_ops, bytes, count);
        if (result->data.bytes == NULL) sigil_abort_oom();
    }
    sigil_task_complete(waiting->task, result);
}

static void unlink_reader(reader *waiting) {
    sigil_stream *stream = waiting->stream;
    *(waiting->previous != NULL ? &waiting->previous->next : &stream->first_reader) = waiting->next;
    *(waiting->next != NULL ? &waiting->next->previous : &stream->last_reader) = waiting->previous;
}

void sigil_stream_end_reads(sigil_stream *stream, const failure *error) {
    while (stream->first_reader != NULL) {
        reader *waiting = stream->first_reader;
        unlink_reader(waiting);
        complete_read(waiting, NULL, 0, error);
    }
}

/* The buffer of every read, of the socket and of TLS. Its bytes are copied out at once. */
static SIGIL_THREAD_LOCAL char chunk_buffer[CHUNK];

static void offer_buffer(uv_handle_t *handle, size_t suggested, uv_buf_t *buffer) {
    (void)suggested;
    if (((sigil_stream *)handle->data)->tls.session != NULL) {
        *buffer = uv_buf_init(chunk_buffer, CHUNK);
        return;
    }
    /* Ask for no more than the first reader wants, so bytes for the next ones stay in the socket. */
    int32_t count = ((sigil_stream *)handle->data)->first_reader->count;
    *buffer = uv_buf_init(chunk_buffer, count < CHUNK ? (unsigned)count : CHUNK);
}

/* A reader that collects stays first until the end of the stream. */
static void collect(reader *waiting, const uint8_t *bytes, size_t count) {
    if (waiting->collected_size + count > waiting->capacity) {
        waiting->capacity = 2 * (waiting->collected_size + count);
        waiting->collected = realloc(waiting->collected, waiting->capacity);
        if (waiting->collected == NULL) sigil_abort_oom();
    }
    memcpy(waiting->collected + waiting->collected_size, bytes, count);
    waiting->collected_size += count;
}

static void bytes_arrived(uv_stream_t *handle, ssize_t count, const uv_buf_t *buffer) {
    sigil_stream *stream = handle->data;
    if (count == 0) return;
    sigil_stream_enter(stream);
    if (count > 0) {
        reader *first = stream->first_reader;
        if (first->collect) {
            collect(first, (const uint8_t *)buffer->base, (size_t)count);
        } else {
            unlink_reader(first);
            complete_read(first, (const uint8_t *)buffer->base, (size_t)count, NULL);
        }
    } else if (count == UV_EOF) {
        stream->at_eof = 1;
        sigil_stream_end_reads(stream, NULL);
    } else {
        stream->read_failure = (int)count;
        failure error = failed_status(stream, "read", stream->read_failure);
        sigil_stream_end_reads(stream, &error);
    }
    sigil_stream_update_reading(stream);
    sigil_stream_leave(stream);
}

/* Give the readers what TLS already has, in the order in which they asked. */
static void serve_secure_readers(sigil_stream *stream) {
    tls_session *session = stream->tls.session;
    tls_step step = TLS_DONE;
    tls_problem problem;
    while (stream->first_reader != NULL && step == TLS_DONE) {
        reader *first = stream->first_reader;
        size_t room = first->count < CHUNK ? (size_t)first->count : CHUNK;
        size_t count;
        step = session->layer->read(session, chunk_buffer, room, &count, &problem);
        if (count == 0) break;
        stream->tls.has_read = 1;
        unlink_reader(first);
        complete_read(first, (const uint8_t *)chunk_buffer, count, NULL);
    }
    sigil_stream_send_wire(stream, WIRE_PROTOCOL);
    if (step == TLS_FAILED) {
        sigil_stream_break(stream, because(NET_TLS_FAILED), problem.text);
    } else if (step == TLS_ENDED) {
        stream->at_eof = 1;
        sigil_stream_end_reads(stream, NULL);
    }
}

static void wire_arrived(uv_stream_t *handle, ssize_t count, const uv_buf_t *buffer) {
    sigil_stream *stream = handle->data;
    if (count == 0) return;
    sigil_stream_enter(stream);
    if (count == UV_EOF) {
        /* Somebody between the two sides can cut the connection, but cannot say goodbye. */
        const char *reason = stream->tls.greeted ? "the connection was cut: it ended without the goodbye of TLS"
                                                 : "TLS failed: the other side ended the greeting";
        sigil_stream_break(stream, because(NET_TLS_FAILED), reason);
    } else if (count < 0) {
        sigil_stream_break(stream, sigil_net_cause((int)count), uv_strerror((int)count));
    } else {
        stream->tls.session->layer->receive(stream->tls.session, buffer->base, (size_t)count);
        if (sigil_stream_can_exchange(stream)) {
            serve_secure_readers(stream);
            sigil_stream_send_next(stream);
        }
    }
    sigil_stream_update_reading(stream);
    sigil_stream_leave(stream);
}

/* A reader waits for bytes of the socket, and so does whoever needs the greeting of TLS. */
static uint8_t needs_bytes(const sigil_stream *stream) {
    const security *tls = &stream->tls;
    if (stream->first_reader != NULL) return 1;
    return tls->session != NULL && !tls->greeted && !tls->broken.happened &&
           (stream->first_write != NULL || tls->on_greeted != NULL);
}

void sigil_stream_update_reading(sigil_stream *stream) {
    if (stream->reading == needs_bytes(stream) || stream->state == CLOSING || stream->state == CLOSED) return;
    stream->reading = !stream->reading;
    if (!stream->reading) {
        uv_read_stop(sigil_stream_handle(stream));
        return;
    }
    int status = uv_read_start(sigil_stream_handle(stream), offer_buffer,
                               stream->tls.session != NULL ? wire_arrived : bytes_arrived);
    if (status == 0) return;
    stream->reading = 0;
    if (stream->tls.session != NULL) {
        sigil_stream_break(stream, sigil_net_cause(status), uv_strerror(status));
    } else {
        failure error = failed_status(stream, "read", status);
        sigil_stream_end_reads(stream, &error);
    }
}

static void start_read(sigil_task *task, void *env) {
    reader *waiting = env;
    sigil_stream *stream = waiting->stream;
    waiting->task = task;
    if (waiting->count < 0) {
        failure error = failed(either(stream, NET_INVALID_ARGUMENT, PROCESS_INVALID_ARGUMENT), "read",
                               "the count must not be negative");
        complete_read(waiting, NULL, 0, &error);
    } else if (!(stream->access & STREAM_READS)) {
        failure error = failed(because(PROCESS_INVALID_ARGUMENT), "read", "the pipe only takes writes");
        complete_read(waiting, NULL, 0, &error);
    } else if (stream->state != OPEN) {
        failure error = stream_closed(stream, "read");
        complete_read(waiting, NULL, 0, &error);
    } else if (stream->read_failure != 0) {
        failure error = failed_status(stream, "read", stream->read_failure);
        complete_read(waiting, NULL, 0, &error);
    } else if (stream->tls.broken.happened) {
        failure error = broken_connection(stream, "read");
        complete_read(waiting, NULL, 0, &error);
    } else if (stream->at_eof) {
        complete_read(waiting, NULL, 0, NULL);
    } else if (waiting->count == 0) {
        complete_read(waiting, (const uint8_t *)"", 0, NULL);
    } else {
        waiting->previous = stream->last_reader;
        *(stream->last_reader != NULL ? &stream->last_reader->next : &stream->first_reader) = waiting;
        stream->last_reader = waiting;
        sigil_stream_enter(stream);
        if (stream->tls.session != NULL && sigil_stream_can_exchange(stream)) serve_secure_readers(stream);
        sigil_stream_update_reading(stream);
        sigil_stream_leave(stream);
    }
}

static void stop_read(void *env) {
    reader *waiting = env;
    unlink_reader(waiting);
    sigil_stream_update_reading(waiting->stream);
}

static void release_reader(void *env) {
    reader *waiting = env;
    sigil_stream_release(waiting->stream);
    free(waiting->collected);
    free(waiting);
}

static void release_bytes(void *value) {
    bytes_result *result = value;
    sigil_list_release(result->data.bytes);
    release_error(&result->error);
    free(result);
}

static reader *new_reader(sigil_stream *stream, int32_t count, const sigil_type_ops *byte_ops) {
    reader *waiting = allocate(sizeof(*waiting));
    waiting->stream = stream;
    waiting->count = count;
    waiting->byte_ops = byte_ops;
    sigil_stream_retain(stream);
    return waiting;
}

sigil_task *sigil_stream_read(sigil_stream *stream, int32_t count, const sigil_type_ops *byte_ops) {
    reader *waiting = new_reader(stream, count, byte_ops);
    return sigil_task_new_native(start_read, stop_read, waiting, release_reader, release_bytes);
}

static void release_all_bytes(void *value) {
    all_bytes_result *result = value;
    sigil_list_release(result->bytes);
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_stream_read_all(sigil_stream *stream, const sigil_type_ops *byte_ops) {
    reader *waiting = new_reader(stream, CHUNK, byte_ops);
    waiting->collect = 1;
    return sigil_task_new_native(start_read, stop_read, waiting, release_reader, release_all_bytes);
}

/* TLS has bytes of its own, such as the tickets that a server sends after the greeting. They are taken here, and are no
 * data. */
static uint8_t is_secure_and_silent(sigil_stream *stream, int descriptor) {
    tls_session *session = stream->tls.session;
    tls_problem problem;
    uint8_t byte;
    size_t count;
    if (!stream->tls.greeted || stream->tls.broken.happened || stream->first_reader != NULL) return 0;
    for (;;) {
        ssize_t arrived = recv(descriptor, chunk_buffer, CHUNK, MSG_DONTWAIT);
        uint8_t is_empty = arrived < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
        if (arrived > 0) session->layer->receive(session, chunk_buffer, (size_t)arrived);
        if (session->layer->read(session, &byte, 1, &count, &problem) != TLS_WAITS || count != 0) return 0;
        if (arrived <= 0) return is_empty;
    }
}

/* Whether the connection is open and no data waits to be read. After a no, the stream is only good for a close. */
uint8_t sigil_stream_is_silent(sigil_stream *stream) {
    int descriptor;
    uint8_t byte;
    if (stream->state != OPEN || stream->at_eof || stream->read_failure != 0) return 0;
    if (uv_fileno((const uv_handle_t *)&stream->handle, &descriptor) != 0) return 0;
    if (stream->tls.session != NULL) return is_secure_and_silent(stream, descriptor);
    return recv(descriptor, &byte, 1, MSG_PEEK | MSG_DONTWAIT) < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
}
