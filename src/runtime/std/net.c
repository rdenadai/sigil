#define _DEFAULT_SOURCE
#include "../lists_internal.h"
#include "../tasks/tasks.h"
#include "results.h"

#include <signal.h>
#include <stdio.h>
#include <uv.h>

/* Natives of std.net: DNS lookups and the TCP client (SEP-040).
 *
 * Everything here runs on the loop thread. libuv resolves names on its workers, which only see the
 * C buffers of a `lookup`, never a Sigil value. */

/* A write goes to libuv one chunk at a time, so a cancelled write stops at the next chunk. */
enum { CHUNK = 64 * 1024, CHUNK_LIMIT = 16 };

/* DRAINING: net.close waits for the accepted writes. CLOSING: uv_close was called. */
enum { OPEN, DRAINING, CLOSING, CLOSED };

/* Result[list[string], NetError] */
typedef struct {
    uint8_t ok;
    sigil_list *addresses;
    std_error error;
} addresses_result;

typedef struct sigil_net_stream sigil_net_stream;

/* Result[TcpStream, NetError] */
typedef struct {
    uint8_t ok;
    sigil_net_stream *stream;
    std_error error;
} stream_result;

/* Result[Option[list[byte]], NetError] */
typedef struct {
    uint8_t ok;
    struct {
        uint8_t present;
        sigil_list *bytes;
    } data;
    std_error error;
} bytes_result;

/* A NetError that is not a Sigil value yet. `code` is NULL when nothing failed. */
typedef struct {
    const char *code;
    char message[320];
} failure;

typedef struct reader {
    sigil_task *task;
    sigil_net_stream *stream;
    int32_t count;
    const sigil_type_ops *byte_ops;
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
    sigil_net_stream *stream;
    sigil_list *data;
    outgoing *admitted;
} writer;

typedef struct closer {
    sigil_task *task;
    sigil_net_stream *stream;
    struct closer *next;
} closer;

struct sigil_net_stream {
    uint64_t aliases; /* Sigil values that name the stream */
    uint64_t holds;   /* I/O Tasks, plus the native handle until its close callback */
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
    uv_tcp_t handle;
    uv_write_t request;
};

/* errors */

static const char *error_code(int status) {
    switch (status) {
        case UV_ECONNREFUSED: return "connection_refused";
        case UV_ECONNRESET:
        case UV_ECONNABORTED:
        case UV_EPIPE: return "connection_reset";
        case UV_ENETUNREACH:
        case UV_EHOSTUNREACH: return "network_unreachable";
        case UV_ETIMEDOUT: return "timed_out";
        default: return "net_failure";
    }
}

static failure failed(const char *code, const char *operation, const char *reason) {
    failure result = {.code = code};
    snprintf(result.message, sizeof(result.message), "%s: %s", operation, reason);
    return result;
}

static failure failed_status(const char *operation, int status) {
    return failed(error_code(status), operation, uv_strerror(status));
}

static failure stream_closed(const char *operation) {
    return failed("closed", operation, "the stream is closed");
}

static std_error net_error(const failure *error) {
    return (std_error){text(error->code), text(error->message)};
}

/* A none_result: Ok(None), or the failure. */
static void complete_none(sigil_task *task, const failure *error) {
    none_result *result = allocate(sizeof(*result));
    result->ok = error->code == NULL;
    if (!result->ok) result->error = net_error(error);
    sigil_task_complete(task, result);
}

/* streams */

static void drop_hold(sigil_net_stream *stream) {
    if (--stream->holds == 0 && stream->aliases == 0) free(stream);
}

static void complete_read(reader *waiting, const uint8_t *bytes, size_t count, const failure *error) {
    bytes_result *result = allocate(sizeof(*result));
    result->ok = error == NULL;
    if (error != NULL) {
        result->error = net_error(error);
    } else if (bytes != NULL) {
        result->data.present = 1;
        result->data.bytes = sigil_list_new(waiting->byte_ops, bytes, count);
        if (result->data.bytes == NULL) sigil_abort_oom();
    }
    sigil_task_complete(waiting->task, result);
}

static void unlink_reader(reader *waiting) {
    sigil_net_stream *stream = waiting->stream;
    *(waiting->previous != NULL ? &waiting->previous->next : &stream->first_reader) = waiting->next;
    *(waiting->next != NULL ? &waiting->next->previous : &stream->last_reader) = waiting->previous;
}

/* End every pending read: with the failure, or at EOF with None when there is none. */
static void end_reads(sigil_net_stream *stream, const failure *error) {
    while (stream->first_reader != NULL) {
        reader *waiting = stream->first_reader;
        unlink_reader(waiting);
        complete_read(waiting, NULL, 0, error);
    }
}

static void pop_write(sigil_net_stream *stream) {
    outgoing *write = stream->first_write;
    stream->first_write = write->next;
    if (write->next == NULL) stream->last_write = NULL;
    free(write->bytes);
    free(write);
}

static void handle_closed(uv_handle_t *handle) {
    sigil_net_stream *stream = handle->data;
    failure closed = stream_closed("read");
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
static void close_handle(sigil_net_stream *stream) {
    stream->state = CLOSING;
    uv_close((uv_handle_t *)&stream->handle, handle_closed);
}

/* Close without draining: unfinished writes are cancelled, and no close reports a drain. */
static void abandon(sigil_net_stream *stream) {
    stream->outcome = stream_closed("close");
    if (stream->state != CLOSING) close_handle(stream);
}

static void abandon_open_stream(uv_handle_t *handle, void *unused) {
    (void)unused;
    if (uv_handle_get_type(handle) == UV_TCP && !uv_is_closing(handle)) abandon(handle->data);
}

/* The program ends with streams in globals or in reference cycles. */
static void abandon_open_streams(void) {
    uv_walk(sigil_uv_loop(), abandon_open_stream, NULL);
}

static sigil_net_stream *new_stream(void) {
    sigil_net_stream *stream = allocate(sizeof(*stream));
    sigil_uv_before_close(abandon_open_streams);
    if (uv_tcp_init(sigil_uv_loop(), &stream->handle) != 0) abort();
    stream->handle.data = stream;
    stream->holds = 1;
    /* Without this, writing to a connection that the peer closed kills the program. */
    struct sigaction action;
    if (sigaction(SIGPIPE, NULL, &action) == 0 && action.sa_handler == SIG_DFL) {
        action.sa_handler = SIG_IGN;
        sigaction(SIGPIPE, &action, NULL);
    }
    return stream;
}

void sigil_net_stream_retain(sigil_net_stream *stream) {
    if (stream != NULL) ++stream->aliases;
}

void sigil_net_stream_release(sigil_net_stream *stream) {
    if (stream == NULL || --stream->aliases != 0) return;
    if (stream->state == OPEN) abandon(stream);
    if (stream->holds == 0) free(stream);
}

/* resolve and connect */

typedef struct {
    sigil_task *task;  /* NULL once cancelled */
    char *host;        /* NULL when it is not a usable name */
    int32_t port;
    const sigil_type_ops *string_ops; /* NULL for connect */
    uint8_t busy;                     /* a native callback will still use this */
    struct addrinfo *addresses;
    struct addrinfo *next;
    sigil_net_stream *stream; /* the connection in progress */
    int refusal; /* why the last addresses did not accept, or 0 */
    uv_getaddrinfo_t request;
    uv_connect_t connection;
} lookup;

static void free_lookup(lookup *search) {
    uv_freeaddrinfo(search->addresses);
    free(search->host);
    free(search);
}

static void release_lookup(void *env) {
    lookup *search = env;
    if (!search->busy) free_lookup(search);
}

static void fail_lookup(lookup *search, const char *code, const char *reason) {
    char operation[280];
    const char *host = search->host != NULL ? search->host : "";
    if (search->string_ops != NULL) {
        snprintf(operation, sizeof(operation), "resolve '%s'", host);
    } else {
        snprintf(operation, sizeof(operation), "connect '%s' port %d", host, (int)search->port);
    }
    failure error = failed(code, operation, reason);
    if (search->string_ops != NULL) {
        addresses_result *result = allocate(sizeof(*result));
        result->error = net_error(&error);
        sigil_task_complete(search->task, result);
    } else {
        stream_result *result = allocate(sizeof(*result));
        result->error = net_error(&error);
        sigil_task_complete(search->task, result);
    }
}

static uint8_t usable(const struct addrinfo *address) {
    return address->ai_family == AF_INET || address->ai_family == AF_INET6;
}

static void finish_resolve(lookup *search) {
    size_t count = 0;
    for (struct addrinfo *item = search->addresses; item != NULL; item = item->ai_next) count += usable(item);
    if (count == 0) {
        fail_lookup(search, "dns_failed", "no usable address");
        return;
    }
    sigil_string **names = allocate(count * sizeof(*names));
    size_t index = 0;
    for (struct addrinfo *item = search->addresses; item != NULL; item = item->ai_next) {
        if (!usable(item)) continue;
        char name[INET6_ADDRSTRLEN] = "";
        if (item->ai_family == AF_INET) {
            uv_ip4_name((struct sockaddr_in *)item->ai_addr, name, sizeof(name));
        } else {
            uv_ip6_name((struct sockaddr_in6 *)item->ai_addr, name, sizeof(name));
        }
        names[index++] = text(name);
    }
    addresses_result *result = allocate(sizeof(*result));
    result->ok = 1;
    result->addresses = sigil_list_new(search->string_ops, names, count);
    if (result->addresses == NULL) sigil_abort_oom();
    for (index = 0; index < count; ++index) sigil_string_release(names[index]);
    free(names);
    sigil_task_complete(search->task, result);
}

/* An address that this machine cannot reach says less than one that answered. */
static uint8_t is_unreachable(int status) {
    return status == UV_ENETUNREACH || status == UV_EHOSTUNREACH || status == UV_EADDRNOTAVAIL ||
           status == UV_EAFNOSUPPORT;
}

static void connect_next(lookup *search);

static void connection_failed(lookup *search, int status) {
    abandon(search->stream);
    search->stream = NULL;
    if (search->refusal == 0 || is_unreachable(search->refusal)) search->refusal = status;
}

static void connected(uv_connect_t *connection, int status) {
    lookup *search = connection->data;
    search->busy = 0;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (status != 0) {
        connection_failed(search, status);
        connect_next(search);
    } else {
        stream_result *result = allocate(sizeof(*result));
        result->ok = 1;
        result->stream = search->stream;
        sigil_net_stream_retain(result->stream);
        sigil_task_complete(search->task, result);
    }
}

/* Try the addresses in the order of the resolver until one accepts the connection. */
static void connect_next(lookup *search) {
    while (search->next != NULL) {
        struct addrinfo *item = search->next;
        search->next = item->ai_next;
        if (!usable(item)) continue;
        if (item->ai_family == AF_INET) {
            ((struct sockaddr_in *)item->ai_addr)->sin_port = htons((uint16_t)search->port);
        } else {
            ((struct sockaddr_in6 *)item->ai_addr)->sin6_port = htons((uint16_t)search->port);
        }
        search->stream = new_stream();
        search->connection.data = search;
        int status = uv_tcp_connect(&search->connection, &search->stream->handle, item->ai_addr, connected);
        if (status == 0) {
            search->busy = 1;
            return;
        }
        connection_failed(search, status);
    }
    if (search->refusal == 0) {
        fail_lookup(search, "dns_failed", "no usable address");
    } else {
        fail_lookup(search, error_code(search->refusal), uv_strerror(search->refusal));
    }
}

static void looked_up(uv_getaddrinfo_t *request, int status, struct addrinfo *addresses) {
    lookup *search = request->data;
    search->busy = 0;
    search->addresses = search->next = addresses;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (status != 0) {
        fail_lookup(search, "dns_failed", uv_strerror(status));
    } else if (search->string_ops != NULL) {
        finish_resolve(search);
    } else {
        connect_next(search);
    }
}

static void start_lookup(sigil_task *task, void *env) {
    lookup *search = env;
    search->task = task;
    if (search->host == NULL) {
        fail_lookup(search, "invalid_argument", "the host must be a name without NUL characters");
        return;
    }
    if (search->string_ops == NULL && (search->port < 1 || search->port > 65535)) {
        fail_lookup(search, "invalid_argument", "the port must be between 1 and 65535");
        return;
    }
    search->request.data = search;
    struct addrinfo hints = {.ai_family = AF_UNSPEC, .ai_socktype = SOCK_STREAM};
    int status = uv_getaddrinfo(sigil_uv_loop(), &search->request, looked_up, search->host, NULL, &hints);
    if (status == 0) {
        search->busy = 1;
    } else {
        /* libuv rejects a name that is too long or cannot be encoded before any lookup. */
        fail_lookup(search, "invalid_argument", uv_strerror(status));
    }
}

static void stop_lookup(void *env) {
    lookup *search = env;
    search->task = NULL;
    if (search->stream != NULL) {
        abandon(search->stream);
    } else {
        /* A worker that already runs cannot stop; its result is discarded. */
        uv_cancel((uv_req_t *)&search->request);
    }
}

static lookup *new_lookup(const sigil_string *host) {
    lookup *search = allocate(sizeof(*search));
    size_t length = (size_t)sigil_string_byte_length(host);
    const uint8_t *bytes = sigil_string_bytes(host);
    if (length == 0 || memchr(bytes, 0, length) != NULL) return search;
    search->host = allocate(length + 1);
    memcpy(search->host, bytes, length);
    return search;
}

static void release_addresses(void *value) {
    addresses_result *result = value;
    sigil_list_release(result->addresses);
    release_error(&result->error);
    free(result);
}

static void release_stream(void *value) {
    stream_result *result = value;
    sigil_net_stream_release(result->stream);
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_net_resolve(const sigil_string *host, const sigil_type_ops *string_ops) {
    lookup *search = new_lookup(host);
    search->string_ops = string_ops;
    return sigil_task_new_native(start_lookup, stop_lookup, search, release_lookup, release_addresses);
}

sigil_task *sigil_net_connect(const sigil_string *host, int32_t port) {
    lookup *search = new_lookup(host);
    search->port = port;
    return sigil_task_new_native(start_lookup, stop_lookup, search, release_lookup, release_stream);
}

/* read */

/* The buffer of every read: libuv fills it right before `bytes_arrived`, which copies it out. */
static char chunk_buffer[CHUNK];

static void offer_buffer(uv_handle_t *handle, size_t suggested, uv_buf_t *buffer) {
    (void)suggested;
    /* Ask for no more than the first reader wants, so bytes for the next ones stay in the socket. */
    int32_t count = ((sigil_net_stream *)handle->data)->first_reader->count;
    *buffer = uv_buf_init(chunk_buffer, count < CHUNK ? (unsigned)count : CHUNK);
}

static void update_reading(sigil_net_stream *stream);

static void bytes_arrived(uv_stream_t *handle, ssize_t count, const uv_buf_t *buffer) {
    sigil_net_stream *stream = handle->data;
    if (count == 0) return;
    if (count > 0) {
        reader *first = stream->first_reader;
        unlink_reader(first);
        complete_read(first, (const uint8_t *)buffer->base, (size_t)count, NULL);
    } else if (count == UV_EOF) {
        stream->at_eof = 1;
        end_reads(stream, NULL);
    } else {
        stream->read_failure = (int)count;
        failure error = failed_status("read", stream->read_failure);
        end_reads(stream, &error);
    }
    update_reading(stream);
}

/* Read from the socket only while a reader waits. */
static void update_reading(sigil_net_stream *stream) {
    if (stream->reading == (stream->first_reader != NULL) || stream->state != OPEN) return;
    stream->reading = !stream->reading;
    if (!stream->reading) {
        uv_read_stop((uv_stream_t *)&stream->handle);
        return;
    }
    int status = uv_read_start((uv_stream_t *)&stream->handle, offer_buffer, bytes_arrived);
    if (status != 0) {
        stream->reading = 0;
        failure error = failed_status("read", status);
        end_reads(stream, &error);
    }
}

static void start_read(sigil_task *task, void *env) {
    reader *waiting = env;
    sigil_net_stream *stream = waiting->stream;
    waiting->task = task;
    if (waiting->count < 0) {
        failure error = failed("invalid_argument", "read", "the count must not be negative");
        complete_read(waiting, NULL, 0, &error);
    } else if (stream->state != OPEN) {
        failure error = stream_closed("read");
        complete_read(waiting, NULL, 0, &error);
    } else if (stream->read_failure != 0) {
        failure error = failed_status("read", stream->read_failure);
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
    free(waiting);
}

static void release_bytes(void *value) {
    bytes_result *result = value;
    sigil_list_release(result->data.bytes);
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_net_read(sigil_net_stream *stream, int32_t count, const sigil_type_ops *byte_ops) {
    reader *waiting = allocate(sizeof(*waiting));
    waiting->stream = stream;
    waiting->count = count;
    waiting->byte_ops = byte_ops;
    ++stream->holds;
    return sigil_task_new_native(start_read, stop_read, waiting, release_reader, release_bytes);
}

/* write */

static void chunk_written(uv_write_t *request, int status);

/* Settle the first write, and keep the first failure for a close that waits for the drain. */
static void finish_write(sigil_net_stream *stream, const failure *error) {
    sigil_task *task = stream->first_write->task;
    if (stream->state == DRAINING && stream->outcome.code == NULL) stream->outcome = *error;
    pop_write(stream);
    complete_none(task, error);
}

/* Send the next chunk, in FIFO order. A drained stream that is closing then releases its handle. */
static void send_next(sigil_net_stream *stream) {
    static const failure none = {0};
    while (!stream->writing && stream->first_write != NULL) {
        outgoing *write = stream->first_write;
        if (write->task == NULL) {
            if (write->cancelled_in_drain && stream->outcome.code == NULL) {
                stream->outcome = failed("net_failure", "close", "a write was cancelled before it drained");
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
        int status = uv_write(&stream->request, (uv_stream_t *)&stream->handle, &buffer, 1, chunk_written);
        if (status == 0) {
            stream->writing = 1;
        } else {
            failure error = failed_status("write", status);
            finish_write(stream, &error);
        }
    }
    if (!stream->writing && stream->state == DRAINING) close_handle(stream);
}

static void chunk_written(uv_write_t *request, int status) {
    sigil_net_stream *stream = request->handle->data;
    outgoing *write = stream->first_write;
    failure error = {0};
    stream->writing = 0;
    if (status == 0) write->offset += stream->chunk;
    /* handle_closed cancels what an abandoned stream did not finish. */
    if (stream->state == CLOSING && write->offset < write->size) return;
    if (status != 0) error = failed_status("write", status);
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
    sigil_net_stream *stream = request->stream;
    if (stream->state != OPEN) {
        failure error = stream_closed("write");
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
        failure error = failed("backpressure", "write", "earlier writes are still waiting");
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
    sigil_net_stream *stream = request->stream;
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

sigil_task *sigil_net_write(sigil_net_stream *stream, sigil_list *data) {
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
    sigil_net_stream *stream = waiting->stream;
    waiting->task = task;
    if (stream->state == CLOSED) {
        complete_none(task, &stream->outcome);
        return;
    }
    closer **end = &stream->closers;
    while (*end != NULL) end = &(*end)->next;
    *end = waiting;
    if (stream->state != OPEN) return;
    failure closed = stream_closed("read");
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
    abandon(waiting->stream);
}

static void release_closer(void *env) {
    closer *waiting = env;
    drop_hold(waiting->stream);
    free(waiting);
}

sigil_task *sigil_net_close(sigil_net_stream *stream) {
    closer *waiting = allocate(sizeof(*waiting));
    waiting->stream = stream;
    ++stream->holds;
    sigil_task *task = sigil_task_new_native(start_close, stop_close, waiting, release_closer, release_none_result);
    /* The caller may drop its last alias next, which abandons a stream that no close has claimed. */
    sigil_task_set_eager(task);
    return task;
}
