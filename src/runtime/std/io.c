#define _DEFAULT_SOURCE
#include "../lists_internal.h"
#include "../tasks/tasks.h"
#include "files.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <uv.h>

/* Natives of std.io that wait on the event loop (SEP-040). */

/* Result[Option[string], IoError] */
typedef struct {
    uint8_t ok;
    struct {
        uint8_t present;
        sigil_string *text;
    } line;
    std_error error;
} line_result;

/* sleep */

/* Every sleep returns this one; nothing writes to it. */
static none_result slept = {.ok = 1};

static void reject_sleep(sigil_task *task, void *env) {
    (void)env;
    none_result *result = allocate(sizeof(*result));
    result->error = new_error(because(IO_INVALID_ARGUMENT), text("sleep: milliseconds must not be negative"));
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

/* std.time.Duration: the header of an object, then its only field. */
typedef struct {
    uint64_t refcount;
    const void *vtable;
    uint64_t reserved;
    int64_t nanoseconds;
} duration;

/* The timer counts milliseconds, so the rest rounds up: a sleep never ends early. */
static uint64_t whole_milliseconds(const duration *length) {
    enum { MILLISECOND = 1000000 };
    int64_t left = length->nanoseconds > 0 ? length->nanoseconds : 0;
    return (uint64_t)(left / MILLISECOND + (left % MILLISECOND != 0));
}

sigil_task *sigil_io_sleep_for(const duration *length) {
    static uint8_t none;
    return sigil_task_sleep(whole_milliseconds(length), &none);
}

/* Wait until the work has ended, and cancel it when it takes longer than the limit. Returns 0 only for work that the
 * limit stopped; an await of the work tells the rest. */
uint8_t sigil_io_ended_within(sigil_task *work, const duration *limit) {
    sigil_task *alarm = NULL;
    if (limit->nanoseconds > 0) {
        alarm = sigil_task_alarm(whole_milliseconds(limit), work);
        sigil_task_spawn(alarm);
    } else {
        sigil_task_cancel(work);
    }
    uint8_t stopped = sigil_task_settle(work);
    if (stopped) sigil_task_cancel(work);
    uint8_t late = alarm == NULL || sigil_task_status(alarm) == SIGIL_TASK_DONE;
    if (alarm != NULL) {
        sigil_task_cancel(alarm);
        sigil_task_release(alarm);
    }
    return stopped || !late || sigil_task_status(work) == SIGIL_TASK_DONE;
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

static void require_input(int error) {
    if (error == 0) return;
    sigil_report("cannot start reading the standard input: %s", uv_strerror(error));
    sigil_stop(SIGIL_ABORT);
}

/* Ask the thread for a chunk while a reader waits; otherwise let the loop go. */
static void update_request(void) {
    uv_async_t *closing = NULL;
    if (lines.first != NULL && !lines.thread_started) {
        uv_thread_t thread;
        require_input(uv_mutex_init(&input.lock));
        require_input(uv_cond_init(&input.requested));
        require_input(uv_thread_create(&thread, read_input, NULL));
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
            require_input(uv_async_init(sigil_uv_loop(), input.wake, input_arrived));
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
            found.error = new_error(because_other(IO_OTHER, error), text(message));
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
    if (sigil_in_worker()) {
        line_result *result = allocate(sizeof(*result));
        result->error = new_error(because(IO_INVALID_ARGUMENT), text("read_line: only the main thread can read stdin"));
        sigil_task_complete(task, result);
        return;
    }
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

/* read_bytes, read_text, write_bytes and write_text
 *
 * A libuv worker opens the file and moves the bytes. It sees only copies, never a
 * Sigil value. Opening must not wait, since a worker that waits for the other end
 * of a pipe would hold the program forever, so it opens without blocking and then
 * accepts nothing but a regular file. */

/* Result[list[byte], IoError] and Result[string, IoError] */
typedef struct {
    uint8_t ok;
    void *content;
    std_error error;
} content_result;

typedef enum { READ_BYTES, READ_TEXT, WRITE_BYTES, WRITE_TEXT } transfer_kind;

static const char *const transfer_names[] = {"read_bytes", "read_text", "write_bytes", "write_text"};

typedef struct {
    sigil_task *task; /* NULL once cancelled */
    transfer_kind kind;
    uint8_t atomic; /* a write goes to a new file that then takes the name */
    sigil_string *path;
    sigil_list *data;               /* what write_bytes writes */
    sigil_string *text;             /* what write_text writes */
    const sigil_type_ops *byte_ops; /* of the list that read_bytes makes */
    uint8_t busy;                   /* the worker or its callback will still use the fields below */
    uv_work_t work;
    char *name;
    sigil_file_contents contents;
    int error;
    atomic_bool stop;
} transfer;

static void free_transfer(transfer *file) {
    free(file->name);
    free(file->contents.bytes);
    free(file);
}

static void release_transfer(void *env) {
    transfer *file = env;
    sigil_string_release(file->path);
    sigil_list_release(file->data);
    sigil_string_release(file->text);
    if (!file->busy) free_transfer(file);
}

static int open_regular(const char *name, int flags, const atomic_bool *stop, int *descriptor) {
    for (;;) {
        *descriptor = open(name, flags | O_NONBLOCK | O_NOCTTY | O_CLOEXEC, 0666);
        if (*descriptor >= 0 || (errno != EINTR && errno != EWOULDBLOCK)) break;
        if (errno == EINTR) continue;
        /* Another process holds a lease, which this open asked it to give up. A plain open would wait
         * for that; waiting here in steps keeps the transfer cancellable. */
        if (atomic_load(stop)) return ECANCELED;
        nanosleep(&(struct timespec){.tv_nsec = 10000000}, NULL);
    }
    /* The answers for a pipe that nobody reads, and for a socket. */
    if (*descriptor < 0) return errno == ENXIO || errno == EOPNOTSUPP ? EINVAL : errno;
    struct stat details;
    if (fstat(*descriptor, &details) != 0) return errno;
    if (!S_ISREG(details.st_mode)) return S_ISDIR(details.st_mode) ? EISDIR : EINVAL;
    int status = fcntl(*descriptor, F_GETFL);
    return status < 0 || fcntl(*descriptor, F_SETFL, status & ~O_NONBLOCK) != 0 ? errno : 0;
}

static uint8_t reads_file(const transfer *file) {
    return file->kind == READ_BYTES || file->kind == READ_TEXT;
}

static void run_transfer(uv_work_t *work) {
    transfer *file = work->data;
    if (file->atomic) {
        file->error = sigil_file_replace(file->name, &file->stop, file->contents.bytes, file->contents.length);
        return;
    }
    uint8_t reads = reads_file(file);
    int descriptor;
    /* Empty the file only once it is known to be one. */
    int error = open_regular(file->name, reads ? O_RDONLY : O_WRONLY | O_CREAT, &file->stop, &descriptor);
    if (error == 0 && reads) error = sigil_file_read_rest(descriptor, &file->stop, &file->contents);
    if (error == 0 && !reads) {
        error = ftruncate(descriptor, 0) != 0
            ? errno
            : sigil_file_write_all(descriptor, &file->stop, file->contents.bytes, file->contents.length);
    }
    /* Some file systems report a full disk only here. After EINTR the descriptor is closed too. */
    if (descriptor >= 0 && close(descriptor) != 0 && error == 0 && errno != EINTR) error = errno;
    file->error = error;
}

static void complete_transfer(transfer *file) {
    const char *operation = transfer_names[file->kind];
    if (!reads_file(file)) {
        none_result *result = allocate(sizeof(*result));
        result->ok = file->error == 0;
        if (!result->ok) result->error = sigil_file_system_error(file->error, operation, file->path);
        sigil_task_complete(file->task, result);
        return;
    }
    content_result *result = allocate(sizeof(*result));
    result->ok = file->error == 0;
    if (!result->ok) {
        result->error = sigil_file_system_error(file->error, operation, file->path);
    } else if (file->kind == READ_BYTES) {
        result->content = sigil_file_bytes_list(file->byte_ops, &file->contents);
    } else {
        uint64_t bad_offset;
        result->content = sigil_string_from_utf8(file->contents.bytes, file->contents.length, &bad_offset);
        result->ok = result->content != NULL;
        if (!result->ok) result->error = sigil_file_text_error(operation, file->path, bad_offset);
    }
    sigil_task_complete(file->task, result);
}

static void transferred(uv_work_t *work, int status) {
    (void)status; /* only a cancelled transfer has one */
    transfer *file = work->data;
    file->busy = 0;
    if (file->task == NULL) {
        free_transfer(file);
    } else {
        complete_transfer(file);
    }
}

static void copy_contents(transfer *file, const uint8_t *bytes, uint64_t length) {
    if (length == 0) return;
    file->contents.length = (size_t)length;
    file->contents.bytes = malloc(file->contents.length);
    if (file->contents.bytes == NULL) sigil_abort_oom();
    memcpy(file->contents.bytes, bytes, file->contents.length);
}

static void start_transfer(sigil_task *task, void *env) {
    transfer *file = env;
    file->task = task;
    size_t length = (size_t)sigil_string_byte_length(file->path);
    const uint8_t *path = sigil_string_bytes(file->path);
    if (length == 0 || memchr(path, '\0', length) != NULL) {
        file->error = EINVAL;
        complete_transfer(file);
        return;
    }
    file->name = allocate(length + 1);
    memcpy(file->name, path, length);
    if (file->data != NULL) {
        copy_contents(file, file->data->data, file->data->length);
    } else if (file->text != NULL) {
        copy_contents(file, sigil_string_bytes(file->text), sigil_string_byte_length(file->text));
    }
    file->work.data = file;
    file->busy = 1;
    if (uv_queue_work(sigil_uv_loop(), &file->work, run_transfer, transferred) != 0) abort();
}

static void stop_transfer(void *env) {
    transfer *file = env;
    file->task = NULL;
    /* A worker that has begun stops at its next step. Its callback runs in either case. */
    atomic_store_explicit(&file->stop, 1, memory_order_relaxed);
    uv_cancel((uv_req_t *)&file->work);
}

static void release_bytes_result(void *value) {
    content_result *result = value;
    sigil_list_release(result->content);
    release_error(&result->error);
    free(result);
}

static void release_text_result(void *value) {
    content_result *result = value;
    sigil_string_release(result->content);
    release_error(&result->error);
    free(result);
}

static transfer *new_transfer(transfer_kind kind, const sigil_string *path) {
    transfer *file = allocate(sizeof(*file));
    file->kind = kind;
    file->path = (sigil_string *)path;
    sigil_string_retain(file->path);
    return file;
}

static sigil_task *new_write(transfer *file, uint8_t atomic) {
    file->atomic = atomic & 1; /* a bool of Sigil has one bit */
    sigil_task *task =
        sigil_task_new_native(start_transfer, stop_transfer, file, release_transfer, release_none_result);
    /* Later changes to the list must not reach the copy. */
    sigil_task_set_eager(task);
    return task;
}

sigil_task *sigil_io_read_bytes(const sigil_string *path, const sigil_type_ops *byte_ops) {
    transfer *file = new_transfer(READ_BYTES, path);
    file->byte_ops = byte_ops;
    return sigil_task_new_native(start_transfer, stop_transfer, file, release_transfer, release_bytes_result);
}

sigil_task *sigil_io_read_text(const sigil_string *path) {
    return sigil_task_new_native(start_transfer, stop_transfer, new_transfer(READ_TEXT, path), release_transfer,
                                 release_text_result);
}

sigil_task *sigil_io_write_bytes(const sigil_string *path, sigil_list *data, uint8_t atomic) {
    transfer *file = new_transfer(WRITE_BYTES, path);
    file->data = data;
    sigil_list_retain(data);
    return new_write(file, atomic);
}

sigil_task *sigil_io_write_text(const sigil_string *path, sigil_string *value, uint8_t atomic) {
    transfer *file = new_transfer(WRITE_TEXT, path);
    file->text = value;
    sigil_string_retain(value);
    return new_write(file, atomic);
}
