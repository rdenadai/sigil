#define _DEFAULT_SOURCE
#include "streams.h"

#include "../lists_internal.h"
#include "../tasks/tasks.h"

#include <signal.h>

/* Reading, writing and closing the byte streams of std.net and std.process (SEP-040, SEP-044). */

/* A write goes to libuv one chunk at a time, so a cancelled write stops at the next chunk. */
enum { CHUNK = 64 * 1024, CHUNK_LIMIT = 16 };

/* DRAINING: net.close waits for the accepted writes. CLOSING: uv_close was called. */
enum { OPEN, DRAINING, CLOSING, CLOSED };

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

typedef struct {
    sigil_stream *stream;
    sigil_list *data;
    outgoing *admitted;
} writer;

typedef struct closer {
    sigil_task *task;
    sigil_stream *stream;
    struct closer *next;
} closer;

struct sigil_stream {
    uint64_t aliases; /* Sigil values that name the stream */
    uint64_t holds;   /* I/O Tasks, plus the native handle until its close callback */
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
    union {
        uv_tcp_t tcp;
        uv_pipe_t pipe;
    } handle;
    uv_write_t request;
};

/* errors */

cause sigil_net_cause(int status) {
    switch (status) {
        case UV_ECONNREFUSED: return because(NET_CONNECTION_REFUSED);
        case UV_ECONNRESET:
        case UV_ECONNABORTED:
        case UV_EPIPE: return because(NET_CONNECTION_RESET);
        case UV_ENETUNREACH:
        case UV_EHOSTUNREACH: return because(NET_NETWORK_UNREACHABLE);
        case UV_ETIMEDOUT: return because(NET_TIMED_OUT);
        case UV_EADDRINUSE: return because(NET_ADDRESS_IN_USE);
        case UV_EACCES: return because(NET_PERMISSION_DENIED);
        default: return because_other(NET_OTHER, system_number(status));
    }
}

static cause status_cause(const sigil_stream *stream, int status) {
    if (!stream->pipe) return sigil_net_cause(status);
    if (status == UV_EPIPE || status == UV_ECONNRESET) return because(PROCESS_CLOSED);
    return because_other(PROCESS_OTHER, system_number(status));
}

static failure failed_status(const sigil_stream *stream, const char *operation, int status) {
    return failed(status_cause(stream, status), operation, uv_strerror(status));
}

static cause either(const sigil_stream *stream, int32_t net_reason, int32_t process_reason) {
    return because(stream->pipe ? process_reason : net_reason);
}

static failure stream_closed(const sigil_stream *stream, const char *operation) {
    return failed(either(stream, NET_CLOSED, PROCESS_CLOSED), operation, "the stream is closed");
}

/* A none_result: Ok(None), or the failure. */
static void complete_none(sigil_task *task, const failure *error) {
    none_result *result = allocate(sizeof(*result));
    result->ok = !error->happened;
    if (!result->ok) result->error = failure_error(error);
    sigil_task_complete(task, result);
}

/* streams */

static void drop_hold(sigil_stream *stream) {
    if (--stream->holds == 0 && stream->aliases == 0) free(stream);
}

static void complete_collect(reader *waiting, const failure *error) {
    all_bytes_result *result = allocate(sizeof(*result));
    result->ok = error == NULL;
    if (error != NULL) {
        result->error = failure_error(error);
    } else {
        result->bytes = sigil_list_new(waiting->byte_ops, waiting->collected, waiting->collected_size);
        if (result->bytes == NULL) sigil_abort_oom();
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

/* End every pending read: with the failure, or at EOF with None when there is none. */
static void end_reads(sigil_stream *stream, const failure *error) {
    while (stream->first_reader != NULL) {
        reader *waiting = stream->first_reader;
        unlink_reader(waiting);
        complete_read(waiting, NULL, 0, error);
    }
}

static void pop_write(sigil_stream *stream) {
    outgoing *write = stream->first_write;
    stream->first_write = write->next;
    if (write->next == NULL) stream->last_write = NULL;
    free(write->bytes);
    free(write);
}

static void handle_closed(uv_handle_t *handle) {
    sigil_stream *stream = handle->data;
    failure closed = stream_closed(stream, "read");
    stream->state = CLOSED;
    end_reads(stream, &closed);
    while (stream->first_write != NULL) {
        if (stream->first_write->task != NULL) sigil_task_cancel(stream->first_write->task);
        pop_write(stream);
    }
    while (stream->closers != NULL) {
        closer *waiting = stream->closers;
        stream->closers = waiting->next;
        complete_none(waiting->task, &stream->outcome);
    }
    drop_hold(stream);
}

/* Release the native handle. Pending Tasks settle in its callback: this runs inside releases and stop
 * callbacks, where another Task must not finish. */
static void close_handle(sigil_stream *stream) {
    stream->state = CLOSING;
    uv_close((uv_handle_t *)sigil_stream_handle(stream), handle_closed);
}

/* Close without draining: unfinished writes are cancelled, and no close reports a drain. */
void sigil_stream_abandon(sigil_stream *stream) {
    stream->outcome = stream_closed(stream, "close");
    if (stream->state != CLOSING) close_handle(stream);
}

static void abandon_open_stream(uv_handle_t *handle, void *unused) {
    (void)unused;
    uv_handle_type type = uv_handle_get_type(handle);
    if ((type == UV_TCP || type == UV_NAMED_PIPE) && !uv_is_closing(handle)) sigil_stream_abandon(handle->data);
}

/* The program ends with streams in globals or in reference cycles. */
static void abandon_open_streams(void) {
    uv_walk(sigil_uv_loop(), abandon_open_stream, NULL);
}

static sigil_stream *new_stream(uint8_t pipe, uint8_t access) {
    sigil_stream *stream = allocate(sizeof(*stream));
    sigil_uv_before_close(abandon_open_streams);
    int status = pipe ? uv_pipe_init(sigil_uv_loop(), &stream->handle.pipe, 0)
                      : uv_tcp_init(sigil_uv_loop(), &stream->handle.tcp);
    if (status != 0) abort();
    stream->handle.tcp.data = stream;
    stream->pipe = pipe;
    stream->access = access;
    stream->holds = 1;
    /* Without this, writing to a connection that the peer closed kills the program. */
    struct sigaction action;
    if (sigaction(SIGPIPE, NULL, &action) == 0 && action.sa_handler == SIG_DFL) {
        action.sa_handler = SIG_IGN;
        sigaction(SIGPIPE, &action, NULL);
    }
    return stream;
}

sigil_stream *sigil_stream_new_tcp(void) {
    return new_stream(0, STREAM_READS | STREAM_WRITES);
}

sigil_stream *sigil_stream_new_pipe(uint8_t access) {
    return new_stream(1, access);
}

void sigil_stream_set_peer(sigil_stream *stream, const struct sockaddr *address) {
    memcpy(&stream->peer, address, address->sa_family == AF_INET ? sizeof(struct sockaddr_in) : sizeof(stream->peer));
}

/* An IPv4 client of a listener at '::' has its IPv4 address as the end of an IPv6 one; give the usual form. */
sigil_string *sigil_stream_peer_host(const sigil_stream *stream) {
    char name[INET6_ADDRSTRLEN];
    const struct sockaddr_in6 *peer = &stream->peer;
    int status;
    if (peer->sin6_family == AF_INET) {
        status = uv_ip4_name((const struct sockaddr_in *)peer, name, sizeof(name));
    } else if (IN6_IS_ADDR_V4MAPPED(&peer->sin6_addr)) {
        status = uv_inet_ntop(AF_INET, &peer->sin6_addr.s6_addr[12], name, sizeof(name));
    } else {
        status = uv_ip6_name(peer, name, sizeof(name));
    }
    if (status != 0) abort();
    return text(name);
}

/* The port has the same place in both kinds of address. */
int32_t sigil_stream_peer_port(const sigil_stream *stream) {
    return ntohs(stream->peer.sin6_port);
}

uv_stream_t *sigil_stream_handle(sigil_stream *stream) {
    return (uv_stream_t *)&stream->handle;
}

void sigil_stream_retain(sigil_stream *stream) {
    if (stream != NULL) ++stream->aliases;
}

void sigil_stream_release(sigil_stream *stream) {
    if (stream == NULL || --stream->aliases != 0) return;
    if (stream->state == OPEN) sigil_stream_abandon(stream);
    if (stream->holds == 0) free(stream);
}

void sigil_stream_release_result(void *value) {
    stream_result *result = value;
    sigil_stream_release(result->stream);
    release_error(&result->error);
    free(result);
}

/* read */

/* The buffer of every read: libuv fills it right before `bytes_arrived`, which copies it out. */
static _Thread_local char chunk_buffer[CHUNK];

static void offer_buffer(uv_handle_t *handle, size_t suggested, uv_buf_t *buffer) {
    (void)suggested;
    /* Ask for no more than the first reader wants, so bytes for the next ones stay in the socket. */
    int32_t count = ((sigil_stream *)handle->data)->first_reader->count;
    *buffer = uv_buf_init(chunk_buffer, count < CHUNK ? (unsigned)count : CHUNK);
}

static void update_reading(sigil_stream *stream);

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
    if (count > 0) {
        reader *first = stream->first_reader;
        if (first->collect) {
            collect(first, (const uint8_t *)buffer->base, (size_t)count);
            return;
        }
        unlink_reader(first);
        complete_read(first, (const uint8_t *)buffer->base, (size_t)count, NULL);
    } else if (count == UV_EOF) {
        stream->at_eof = 1;
        end_reads(stream, NULL);
    } else {
        stream->read_failure = (int)count;
        failure error = failed_status(stream, "read", stream->read_failure);
        end_reads(stream, &error);
    }
    update_reading(stream);
}

/* Read from the socket only while a reader waits. */
static void update_reading(sigil_stream *stream) {
    if (stream->reading == (stream->first_reader != NULL) || stream->state != OPEN) return;
    stream->reading = !stream->reading;
    if (!stream->reading) {
        uv_read_stop(sigil_stream_handle(stream));
        return;
    }
    int status = uv_read_start(sigil_stream_handle(stream), offer_buffer, bytes_arrived);
    if (status != 0) {
        stream->reading = 0;
        failure error = failed_status(stream, "read", status);
        end_reads(stream, &error);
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
    } else if (stream->at_eof) {
        complete_read(waiting, NULL, 0, NULL);
    } else if (waiting->count == 0) {
        complete_read(waiting, (const uint8_t *)"", 0, NULL);
    } else {
        waiting->previous = stream->last_reader;
        *(stream->last_reader != NULL ? &stream->last_reader->next : &stream->first_reader) = waiting;
        stream->last_reader = waiting;
        update_reading(stream);
    }
}

static void stop_read(void *env) {
    reader *waiting = env;
    unlink_reader(waiting);
    update_reading(waiting->stream);
}

static void release_reader(void *env) {
    reader *waiting = env;
    drop_hold(waiting->stream);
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
    ++stream->holds;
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

/* write */

static void chunk_written(uv_write_t *request, int status);

/* Settle the first write, and keep the first failure for a close that waits for the drain. */
static void finish_write(sigil_stream *stream, const failure *error) {
    sigil_task *task = stream->first_write->task;
    if (stream->state == DRAINING && !stream->outcome.happened) stream->outcome = *error;
    pop_write(stream);
    complete_none(task, error);
}

/* Send the next chunk, in FIFO order. A drained stream that is closing then releases its handle. */
static void send_next(sigil_stream *stream) {
    static const failure none = {0};
    while (!stream->writing && stream->first_write != NULL) {
        outgoing *write = stream->first_write;
        if (write->task == NULL) {
            if (write->cancelled_in_drain && !stream->outcome.happened) {
                cause why = because_other(stream->pipe ? PROCESS_OTHER : NET_OTHER, 0);
                stream->outcome = failed(why, "close", "a write was cancelled before it drained");
            }
            pop_write(stream);
            continue;
        }
        if (write->offset == write->size) {
            finish_write(stream, &none);
            continue;
        }
        size_t left = write->size - write->offset;
        stream->chunk = left < CHUNK ? left : CHUNK;
        uv_buf_t buffer = uv_buf_init((char *)write->bytes + write->offset, (unsigned)stream->chunk);
        int status = uv_write(&stream->request, sigil_stream_handle(stream), &buffer, 1, chunk_written);
        if (status == 0) {
            stream->writing = 1;
        } else {
            failure error = failed_status(stream, "write", status);
            finish_write(stream, &error);
        }
    }
    if (!stream->writing && stream->state == DRAINING) close_handle(stream);
}

static void chunk_written(uv_write_t *request, int status) {
    sigil_stream *stream = request->handle->data;
    outgoing *write = stream->first_write;
    failure error = {0};
    stream->writing = 0;
    if (status == 0) write->offset += stream->chunk;
    /* handle_closed cancels what an abandoned stream did not finish. */
    if (stream->state == CLOSING && write->offset < write->size) return;
    if (status != 0) error = failed_status(stream, "write", status);
    if (write->task != NULL && (status != 0 || write->offset == write->size)) finish_write(stream, &error);
    if (stream->state != CLOSING) send_next(stream);
}

/* Chunks of a write that wait or are in flight. An oversized one streams through a single place, and a
 * cancelled one only has the chunk in flight left. */
static size_t occupied_chunks(const outgoing *write) {
    if (write->task == NULL || write->oversized || write->offset == write->size) return 1;
    return (write->size - write->offset + CHUNK - 1) / CHUNK;
}

static void start_write(sigil_task *task, void *env) {
    writer *request = env;
    sigil_stream *stream = request->stream;
    if (!(stream->access & STREAM_WRITES)) {
        failure error = failed(because(PROCESS_INVALID_ARGUMENT), "write", "the pipe only gives reads");
        complete_none(task, &error);
        return;
    }
    if (stream->state != OPEN) {
        failure error = stream_closed(stream, "write");
        complete_none(task, &error);
        return;
    }
    size_t size = (size_t)request->data->length;
    uint8_t oversized = size > (size_t)CHUNK * CHUNK_LIMIT;
    uint8_t blocked = 0;
    size_t occupied = 0;
    for (outgoing *write = stream->first_write; write != NULL; write = write->next) {
        occupied += occupied_chunks(write);
        blocked |= oversized && write->oversized;
    }
    if (blocked || occupied >= CHUNK_LIMIT) {
        failure error = failed(either(stream, NET_BACKPRESSURE, PROCESS_BACKPRESSURE), "write",
                               "earlier writes are still waiting");
        complete_none(task, &error);
        return;
    }
    outgoing *write = allocate(sizeof(*write));
    write->task = task;
    write->size = size;
    write->oversized = oversized;
    write->bytes = allocate(size + 1);
    if (size > 0) memcpy(write->bytes, request->data->data, size);
    *(stream->last_write != NULL ? &stream->last_write->next : &stream->first_write) = write;
    stream->last_write = write;
    request->admitted = write;
    send_next(stream);
}

static void stop_write(void *env) {
    writer *request = env;
    sigil_stream *stream = request->stream;
    outgoing *write = request->admitted;
    write->task = NULL;
    if (stream->writing && stream->first_write == write) {
        /* libuv still reads the chunk. Its callback drops the rest. */
        write->cancelled_in_drain = stream->state == DRAINING;
        return;
    }
    if (stream->state != OPEN) {
        /* A close reports the cancellation at this place in the queue. */
        write->cancelled_in_drain = 1;
        free(write->bytes);
        write->bytes = NULL;
        return;
    }
    outgoing *previous = stream->first_write;
    while (previous->next != write) previous = previous->next;
    previous->next = write->next;
    if (write->next == NULL) stream->last_write = previous;
    free(write->bytes);
    free(write);
}

static void release_writer(void *env) {
    writer *request = env;
    sigil_list_release(request->data);
    drop_hold(request->stream);
    free(request);
}

sigil_task *sigil_stream_write(sigil_stream *stream, sigil_list *data) {
    writer *request = allocate(sizeof(*request));
    request->stream = stream;
    request->data = data;
    ++stream->holds;
    sigil_list_retain(data);
    sigil_task *task = sigil_task_new_native(start_write, stop_write, request, release_writer, release_none_result);
    /* Later changes to `data` must not reach the snapshot. */
    sigil_task_set_eager(task);
    return task;
}

/* close */

static void start_close(sigil_task *task, void *env) {
    closer *waiting = env;
    sigil_stream *stream = waiting->stream;
    waiting->task = task;
    if (stream->state == CLOSED) {
        complete_none(task, &stream->outcome);
        return;
    }
    closer **end = &stream->closers;
    while (*end != NULL) end = &(*end)->next;
    *end = waiting;
    if (stream->state != OPEN) return;
    failure closed = stream_closed(stream, "read");
    end_reads(stream, &closed);
    update_reading(stream);
    stream->state = DRAINING;
    send_next(stream);
}

static void stop_close(void *env) {
    closer *waiting = env;
    closer **link = &waiting->stream->closers;
    while (*link != waiting) link = &(*link)->next;
    *link = waiting->next;
    sigil_stream_abandon(waiting->stream);
}

static void release_closer(void *env) {
    closer *waiting = env;
    drop_hold(waiting->stream);
    free(waiting);
}

sigil_task *sigil_stream_close(sigil_stream *stream) {
    closer *waiting = allocate(sizeof(*waiting));
    waiting->stream = stream;
    ++stream->holds;
    sigil_task *task = sigil_task_new_native(start_close, stop_close, waiting, release_closer, release_none_result);
    /* The caller may drop its last alias next, which abandons a stream that no close has claimed. */
    sigil_task_set_eager(task);
    return task;
}
