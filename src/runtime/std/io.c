#define _DEFAULT_SOURCE
#include "../runtime_internal.h"
#include "../tasks/tasks.h"

#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <uv.h>

/* Natives of std.io that wait on the event loop (SEP-040).
 *
 * A native returns a cold Task whose result is a box the awaiting code copies.
 * The boxes below have the layout the compiler gives to the Sigil types: a
 * Result is {ok, success, error} and a record is its fields in order. */

typedef struct {
    sigil_string *code;
    sigil_string *message;
} io_error;

/* Result[None, IoError] */
typedef struct {
    uint8_t ok;
    uint8_t none;
    io_error error;
} none_result;

/* Result[Option[string], IoError] */
typedef struct {
    uint8_t ok;
    struct {
        uint8_t present;
        sigil_string *text;
    } line;
    io_error error;
} line_result;

static void *allocate(size_t size) {
    void *value = calloc(1, size);
    if (value == NULL) sigil_abort_oom();
    return value;
}

static sigil_string *text(const char *value) {
    return sigil_string_from_input((const uint8_t *)value, strlen(value));
}

static void release_error(io_error *error) {
    sigil_string_release(error->code);
    sigil_string_release(error->message);
}

/* sleep */

static none_result slept = {.ok = 1};

static void release_none_result(void *value) {
    none_result *result = value;
    release_error(&result->error);
    free(result);
}

static void reject_sleep(sigil_task *task, void *env) {
    (void)env;
    none_result *result = allocate(sizeof(*result));
    result->error = (io_error){text("invalid_argument"), text("sleep: milliseconds must not be negative")};
    sigil_task_complete(task, result);
}

static void nothing_to_stop(void *env) {
    (void)env; /* a rejected sleep finishes as soon as it starts */
}

sigil_task *sigil_io_sleep(int64_t milliseconds) {
    if (milliseconds < 0) {
        return sigil_task_new_native(reject_sleep, nothing_to_stop, NULL, NULL, release_none_result);
    }
    return sigil_task_sleep((uint64_t)milliseconds, &slept);
}

/* read_line
 *
 * A dedicated thread runs the blocking reads on fd 0, so the descriptor never
 * becomes nonblocking: another process can share it. The thread lives until the
 * process exits, which does not wait for it, and only touches `input`. It reads
 * one chunk when a reader waits and no complete line is buffered. */

enum { IDLE, REQUESTED, ARRIVED };

static struct {
    uv_mutex_t lock;
    uv_cond_t requested;
    /* Guarded by `lock`. The thread owns the other fields while a read is REQUESTED. */
    int state;
    uv_async_t *wake; /* open only while a reader waits, so an abandoned read never holds the loop */
    ssize_t count;
    int error;
    uint8_t chunk[65536];
} input;

typedef struct line_reader {
    sigil_task *task;
    struct line_reader *previous;
    struct line_reader *next;
} line_reader;

/* Owned by the loop thread. Bytes read for a cancelled reader stay here for the next one. */
static struct {
    uint8_t thread_started;
    uint8_t at_eof;
    uint8_t *bytes;
    size_t capacity;
    size_t start;
    size_t end;
    size_t scanned; /* no line feed before this offset */
    line_reader *first;
    line_reader *last;
} lines;

static void read_input(void *unused) {
    (void)unused;
    for (;;) {
        uv_mutex_lock(&input.lock);
        while (input.state != REQUESTED) uv_cond_wait(&input.requested, &input.lock);
        uv_mutex_unlock(&input.lock);
        ssize_t count;
        while ((count = read(STDIN_FILENO, input.chunk, sizeof(input.chunk))) < 0) {
            if (errno == EAGAIN || errno == EWOULDBLOCK) {
                /* Another process made the shared descriptor nonblocking. */
                struct pollfd ready = {.fd = STDIN_FILENO, .events = POLLIN};
                poll(&ready, 1, -1);
            } else if (errno != EINTR) {
                break;
            }
        }
        int error = errno;
        uv_mutex_lock(&input.lock);
        input.count = count;
        input.error = error;
        input.state = ARRIVED;
        if (input.wake != NULL) uv_async_send(input.wake);
        uv_mutex_unlock(&input.lock);
    }
}

static void append_bytes(const uint8_t *bytes, size_t count) {
    if (lines.start > 0) {
        memmove(lines.bytes, lines.bytes + lines.start, lines.end - lines.start);
        lines.end -= lines.start;
        lines.scanned -= lines.start;
        lines.start = 0;
    }
    if (count > lines.capacity - lines.end) {
        if (lines.capacity > SIZE_MAX / 2 - count) sigil_abort_oom();
        size_t capacity = lines.capacity * 2 + count;
        uint8_t *grown = realloc(lines.bytes, capacity);
        if (grown == NULL) sigil_abort_oom();
        lines.bytes = grown;
        lines.capacity = capacity;
    }
    memcpy(lines.bytes + lines.end, bytes, count);
    lines.end += count;
}

/* Take the read that arrived, if any. Returns its errno value, or 0. */
static int take_chunk(void) {
    uv_mutex_lock(&input.lock);
    uint8_t arrived = input.state == ARRIVED;
    if (arrived) input.state = IDLE;
    uv_mutex_unlock(&input.lock);
    if (!arrived) return 0;
    if (input.count < 0) return input.error;
    if (input.count == 0) lines.at_eof = 1;
    if (input.count > 0) append_bytes(input.chunk, (size_t)input.count);
    return 0;
}

/* Store the next line, as input() splits and decodes it. Returns 0 when more bytes are needed. */
static uint8_t next_line(line_result *result) {
    size_t length;
    size_t consumed;
    uint8_t *feed = lines.scanned < lines.end
        ? memchr(lines.bytes + lines.scanned, '\n', lines.end - lines.scanned)
        : NULL;
    if (feed != NULL) {
        length = (size_t)(feed - lines.bytes) - lines.start;
        consumed = length + 1;
    } else {
        lines.scanned = lines.end;
        if (!lines.at_eof) return 0;
        length = consumed = lines.end - lines.start;
    }
    result->ok = 1;
    if (consumed == 0) return 1; /* None: the input ended */
    const uint8_t *bytes = lines.bytes + lines.start;
    if (length > 0 && bytes[length - 1] == '\r') --length;
    result->line.present = 1;
    result->line.text = sigil_string_from_input(bytes, length);
    lines.start += consumed;
    lines.scanned = lines.start;
    return 1;
}

static void unlink_reader(line_reader *reader) {
    *(reader->previous != NULL ? &reader->previous->next : &lines.first) = reader->next;
    *(reader->next != NULL ? &reader->next->previous : &lines.last) = reader->previous;
}

static void wake_closed(uv_handle_t *handle) {
    free(handle);
}

static void serve_readers(void);

static void input_arrived(uv_async_t *handle) {
    (void)handle;
    serve_readers();
}

/* Ask the thread for a chunk while a reader waits; otherwise let the loop go. */
static void update_request(void) {
    uv_async_t *closing = NULL;
    if (lines.first != NULL && !lines.thread_started) {
        uv_thread_t thread;
        if (uv_mutex_init(&input.lock) != 0 || uv_cond_init(&input.requested) != 0) abort();
        if (uv_thread_create(&thread, read_input, NULL) != 0) abort();
        lines.thread_started = 1;
    }
    if (!lines.thread_started) return;
    uv_mutex_lock(&input.lock);
    if (lines.first == NULL) {
        closing = input.wake;
        input.wake = NULL;
    } else {
        if (input.wake == NULL) {
            input.wake = allocate(sizeof(*input.wake));
            if (uv_async_init(sigil_uv_loop(), input.wake, input_arrived) != 0) abort();
            /* A read that a cancelled reader left behind may have returned with nobody to wake. */
            if (input.state == ARRIVED) uv_async_send(input.wake);
        }
        if (input.state == IDLE) {
            input.state = REQUESTED;
            uv_cond_signal(&input.requested);
        }
    }
    uv_mutex_unlock(&input.lock);
    if (closing != NULL) uv_close((uv_handle_t *)closing, wake_closed);
}

/* Hand the buffered lines to the waiting readers in FIFO order. */
static void serve_readers(void) {
    int error = lines.thread_started ? take_chunk() : 0;
    while (lines.first != NULL) {
        line_result found = {0};
        if (error != 0) {
            /* One reader observes the failure; the next one reads again. */
            char message[256];
            snprintf(message, sizeof(message), "read_line: %s", strerror(error));
            found.error = (io_error){text("io_failure"), text(message)};
            error = 0;
        } else if (!next_line(&found)) {
            break;
        }
        line_result *result = allocate(sizeof(*result));
        *result = found;
        line_reader *reader = lines.first;
        unlink_reader(reader);
        /* Completing only queues the awaiters, and frees `reader`. */
        sigil_task_complete(reader->task, result);
    }
    update_request();
}

static void start_read_line(sigil_task *task, void *env) {
    line_reader *reader = env;
    reader->task = task;
    reader->previous = lines.last;
    *(lines.last != NULL ? &lines.last->next : &lines.first) = reader;
    lines.last = reader;
    serve_readers();
}

static void cancel_read_line(void *env) {
    unlink_reader(env);
    update_request();
}

static void release_line_result(void *value) {
    line_result *result = value;
    sigil_string_release(result->line.text);
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_io_read_line(void) {
    return sigil_task_new_native(start_read_line, cancel_read_line, allocate(sizeof(line_reader)), free,
                                 release_line_result);
}
