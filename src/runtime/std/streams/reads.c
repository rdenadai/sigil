#include "internal.h"

/* Reading the byte streams of std.net and std.process (SEP-040, SEP-044). */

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

void sigil_stream_end_reads(sigil_stream *stream, const failure *error) {
    while (stream->first_reader != NULL) {
        reader *waiting = stream->first_reader;
        unlink_reader(waiting);
        complete_read(waiting, NULL, 0, error);
    }
}

/* The buffer of every read: libuv fills it right before `bytes_arrived`, which copies it out. */
static _Thread_local char chunk_buffer[CHUNK];

static void offer_buffer(uv_handle_t *handle, size_t suggested, uv_buf_t *buffer) {
    (void)suggested;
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
        sigil_stream_end_reads(stream, NULL);
    } else {
        stream->read_failure = (int)count;
        failure error = failed_status(stream, "read", stream->read_failure);
        sigil_stream_end_reads(stream, &error);
    }
    sigil_stream_update_reading(stream);
}

void sigil_stream_update_reading(sigil_stream *stream) {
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
    } else if (stream->at_eof) {
        complete_read(waiting, NULL, 0, NULL);
    } else if (waiting->count == 0) {
        complete_read(waiting, (const uint8_t *)"", 0, NULL);
    } else {
        waiting->previous = stream->last_reader;
        *(stream->last_reader != NULL ? &stream->last_reader->next : &stream->first_reader) = waiting;
        stream->last_reader = waiting;
        sigil_stream_update_reading(stream);
    }
}

static void stop_read(void *env) {
    reader *waiting = env;
    unlink_reader(waiting);
    sigil_stream_update_reading(waiting->stream);
}

static void release_reader(void *env) {
    reader *waiting = env;
    sigil_stream_drop_hold(waiting->stream);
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
