#include "internal.h"

/* Writing the byte streams of std.network.net and std.system.process (SEP-040, SEP-044). */

typedef struct {
    sigil_stream *stream;
    sigil_list *data;
    outgoing *admitted;
} writer;

void sigil_stream_pop_write(sigil_stream *stream) {
    outgoing *write = stream->first_write;
    stream->first_write = write->next;
    if (write->next == NULL) stream->last_write = NULL;
    free(write->bytes);
    free(write);
}

static void chunk_written(uv_write_t *request, int status) {
    sigil_stream *stream = request->handle->data;
    sigil_stream_enter(stream);
    sigil_stream_chunk_sent(stream, status);
    sigil_stream_leave(stream);
}

/* Settle the first write, and keep the first failure for a close that waits for the drain. */
static void finish_write(sigil_stream *stream, const failure *error) {
    sigil_task *task = stream->first_write->task;
    if (stream->state == DRAINING && !stream->outcome.happened) stream->outcome = *error;
    sigil_stream_pop_write(stream);
    complete_none(task, error);
}

/* The accepted writes are out. TLS then says that nothing is missing. */
static void finish_drain(sigil_stream *stream) {
    if (stream->tls.greeted && !stream->tls.broken.happened) {
        stream->tls.session->layer->say_goodbye(stream->tls.session);
        if (sigil_stream_send_wire(stream, WIRE_GOODBYE) == 1) return;
    }
    sigil_stream_close_handle(stream);
}

void sigil_stream_send_next(sigil_stream *stream) {
    static const failure none = {0};
    while (!stream->writing && stream->first_write != NULL) {
        outgoing *write = stream->first_write;
        if (write->task == NULL) {
            if (write->cancelled_in_drain && !stream->outcome.happened) {
                cause why = because_other(stream->pipe ? PROCESS_OTHER : NET_OTHER, 0);
                stream->outcome = failed(why, "close", "a write was cancelled before it drained");
            }
            sigil_stream_pop_write(stream);
            continue;
        }
        if (stream->tls.broken.happened) {
            failure error = broken_connection(stream, "write");
            finish_write(stream, &error);
            continue;
        }
        if (stream->tls.session != NULL && !stream->tls.greeted) return; /* the greeting calls this again */
        if (write->offset == write->size) {
            finish_write(stream, &none);
            continue;
        }
        size_t left = write->size - write->offset;
        stream->chunk = left < CHUNK ? left : CHUNK;
        if (stream->tls.session != NULL) {
            stream->writing = sigil_stream_send_secure(stream, write->bytes + write->offset, stream->chunk);
            continue;
        }
        uv_buf_t buffer = uv_buf_init((char *)write->bytes + write->offset, (unsigned)stream->chunk);
        int status = uv_write(&stream->request, sigil_stream_handle(stream), &buffer, 1, chunk_written);
        if (status == 0) {
            stream->writing = 1;
        } else {
            failure error = failed_status(stream, "write", status);
            finish_write(stream, &error);
        }
    }
    if (!stream->writing && stream->state == DRAINING) finish_drain(stream);
}

void sigil_stream_chunk_sent(sigil_stream *stream, int status) {
    outgoing *write = stream->first_write;
    failure error = {0};
    stream->writing = 0;
    if (status == 0) write->offset += stream->chunk;
    /* handle_closed cancels what an abandoned stream did not finish. */
    if (stream->state == CLOSING && write->offset < write->size) return;
    if (status != 0) error = failed_status(stream, "write", status);
    if (write->task != NULL && (status != 0 || write->offset == write->size)) finish_write(stream, &error);
    if (stream->state != CLOSING) sigil_stream_send_next(stream);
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
    sigil_stream_enter(stream);
    if (stream->tls.session != NULL) sigil_stream_can_exchange(stream);
    sigil_stream_send_next(stream);
    sigil_stream_update_reading(stream);
    sigil_stream_leave(stream);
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
        /* Without a chunk on its way, the close waits for the greeting of TLS. Perhaps no write needs it now. */
        if (!stream->writing && stream->state == DRAINING) sigil_stream_send_next(stream);
        return;
    }
    outgoing *previous = NULL;
    outgoing **link = &stream->first_write;
    while (*link != write) {
        previous = *link;
        link = &previous->next;
    }
    *link = write->next;
    if (write->next == NULL) stream->last_write = previous;
    free(write->bytes);
    free(write);
    sigil_stream_update_reading(stream);
}

static void release_writer(void *env) {
    writer *request = env;
    sigil_list_release(request->data);
    sigil_stream_release(request->stream);
    free(request);
}

sigil_task *sigil_stream_write(sigil_stream *stream, sigil_list *data) {
    writer *request = allocate(sizeof(*request));
    request->stream = stream;
    request->data = data;
    sigil_stream_retain(stream);
    sigil_list_retain(data);
    sigil_task *task = sigil_task_new_native(start_write, stop_write, request, release_writer, release_none_result);
    /* Later changes to `data` must not reach the snapshot. */
    sigil_task_set_eager(task);
    return task;
}
