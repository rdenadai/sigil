#define _DEFAULT_SOURCE
#include "../../portability.h"
#include "../../lists_internal.h"
#include "files.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#ifdef __linux__
#include <stdio_ext.h>
#endif
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* The natives behind File and Buffer of std.files.io. A File is a C stream, so `print`
 * and `input` share the buffers of the standard streams with it. */

/* Errors */

static cause error_cause(int error) {
    switch (error) {
        case EINVAL:
        case ENAMETOOLONG:
            return because(IO_INVALID_ARGUMENT);
        case ENOENT:
            return because(IO_NOT_FOUND);
        case EACCES:
        case EPERM:
        case EROFS:
            return because(IO_PERMISSION_DENIED);
        case EEXIST:
            return because(IO_ALREADY_EXISTS);
        case EISDIR:
            return because(IO_IS_DIRECTORY);
        case ENOTDIR:
            return because(IO_NOT_DIRECTORY);
        case ENOTEMPTY:
            return because(IO_NOT_EMPTY);
        case ENOSPC:
        case EDQUOT:
            return because(IO_NO_SPACE);
        default:
            return because_other(IO_OTHER, error);
    }
}

/* The message is `operation 'path': reason`, or `operation: reason` without a path. */
std_error sigil_file_path_error(cause why, const char *operation, const sigil_string *path, const char *reason) {
    size_t length = path != NULL ? (size_t)sigil_string_byte_length(path) : 0;
    char *message = allocate(strlen(operation) + length + strlen(reason) + sizeof(" '': "));
    char *end = stpcpy(message, operation);
    if (path != NULL) {
        end = stpcpy(end, " '");
        memcpy(end, sigil_string_bytes(path), length);
        end = stpcpy(end + length, "'");
    }
    end = stpcpy(stpcpy(end, ": "), reason);
    std_error error = new_error(why, sigil_string_from_input((const uint8_t *)message, (uint64_t)(end - message)));
    free(message);
    return error;
}

std_error sigil_file_system_error(int error, const char *operation, const sigil_string *path) {
    if (error >= SIGIL_FILE_NOT_GZIP && error <= SIGIL_FILE_CUT) {
        static const char *const reasons[] = {"the data is damaged, or it is not in the gzip format",
                                              "the data is damaged", "the end of the data is missing"};
        return sigil_file_path_error(because(IO_INVALID_DATA), operation, path, reasons[error - SIGIL_FILE_NOT_GZIP]);
    }
    return sigil_file_path_error(error_cause(error), operation, path, strerror(error));
}

std_error sigil_file_text_error(const char *operation, const sigil_string *path, uint64_t offset) {
    char reason[64];
    snprintf(reason, sizeof(reason), "not valid UTF-8 at byte %llu", (unsigned long long)offset);
    return sigil_file_path_error(because(IO_INVALID_DATA), operation, path, reason);
}

/* Whole contents, for std.files.fs and the workers of std.files.io */

/* The most bytes for one call, so that a stop is noticed soon. macOS also refuses more than INT_MAX. */
enum { LARGEST_STEP = 1 << 26 };

static uint8_t is_stopped(const atomic_bool *stop) {
    return stop != NULL && atomic_load_explicit(stop, memory_order_relaxed);
}

int sigil_file_read_rest(int descriptor, const atomic_bool *stop, sigil_file_contents *read_bytes) {
    int error = 0;
    struct stat details;
    size_t capacity = 65536;
    /* One byte more than the size, so that the read that finds the end needs no growth. */
    if (fstat(descriptor, &details) == 0 && details.st_size > 0 && (uintmax_t)details.st_size < SIZE_MAX) {
        capacity = (size_t)details.st_size + 1;
    }
    /* A file larger than memory is an error of the call, not the end of the program. */
    uint8_t *bytes = malloc(capacity);
    if (bytes == NULL) return ENOMEM;
    size_t length = 0;
    for (;;) {
        if (length == capacity) {
            uint8_t *grown = capacity <= SIZE_MAX / 2 ? realloc(bytes, capacity * 2) : NULL;
            if (grown == NULL) {
                error = ENOMEM;
                break;
            }
            capacity *= 2;
            bytes = grown;
        }
        if (is_stopped(stop)) {
            error = ECANCELED;
            break;
        }
        size_t room = capacity - length;
        ssize_t count = read(descriptor, bytes + length, room < LARGEST_STEP ? room : LARGEST_STEP);
        if (count == 0) break;
        if (count > 0) {
            length += (size_t)count;
        } else if (errno != EINTR) {
            error = errno;
            break;
        }
    }
    if (error != 0) {
        free(bytes);
        return error;
    }
    *read_bytes = (sigil_file_contents){bytes, length};
    return 0;
}

int sigil_file_write_all(int descriptor, const atomic_bool *stop, const uint8_t *bytes, size_t length) {
    while (length > 0) {
        if (is_stopped(stop)) return ECANCELED;
        ssize_t count = write(descriptor, bytes, length < LARGEST_STEP ? length : LARGEST_STEP);
        if (count >= 0) {
            bytes += count;
            length -= (size_t)count;
        } else if (errno != EINTR) {
            return errno;
        }
    }
    return 0;
}

sigil_list *sigil_file_bytes_list(const sigil_type_ops *byte_ops, sigil_file_contents *contents) {
    uint8_t *data = contents->bytes;
    if (contents->length == 0) {
        free(data);
        data = NULL;
    }
    sigil_list *list = sigil_list_adopt(byte_ops, data, contents->length, contents->length);
    contents->bytes = NULL;
    return list;
}

void sigil_file_expect_broken_pipe(int descriptor) {
    struct stat details;
    struct sigaction action;
    if (fstat(descriptor, &details) != 0 || !S_ISFIFO(details.st_mode)) return;
    if (sigaction(SIGPIPE, NULL, &action) == 0 && action.sa_handler == SIG_DFL) signal(SIGPIPE, SIG_IGN);
}


struct sigil_file {
    uint64_t refcount;
    sigil_string *name; /* NULL for bytes in memory */
    FILE *stream;       /* NULL for bytes in memory and once closed */
    FILE *output;       /* where writes go: `stream`, or a second one on the same pipe or terminal */
    uint8_t access;
    uint8_t standard; /* closing it leaves the stream open for the rest of the program */
    uint8_t closed;
    uint8_t listed; /* in own_files */
    int *layer_failure; /* of the stream of sigil_file_put_layer, or NULL without one */
    uint8_t last; /* FILE_READS or FILE_WRITES: C streams need a call between the two */
    int failure;  /* errno value of the first failed write, which close reports */
    uint8_t *bytes;
    size_t length;
    size_t capacity;
    size_t position;
    sigil_file *previous;
    sigil_file *next;
};

/* The files of a worker, which closes them when it traps. */
static SIGIL_THREAD_LOCAL sigil_file *own_files;

/* Result[Option[string], IoError], Result[Option[list[byte]], IoError] */
typedef struct {
    uint8_t ok;
    struct {
        uint8_t present;
        void *value;
    } found;
    std_error error;
} option_result;

/* Result[string, IoError] and Result[list[byte], IoError] */
typedef struct {
    uint8_t ok;
    void *value;
    std_error error;
} value_result;

/* Result[int64, IoError] */
typedef struct {
    uint8_t ok;
    int64_t value;
    std_error error;
} number_result;

/* Lifetime */

static void close_own_files(void);

sigil_file *sigil_file_new(FILE *stream, const sigil_string *name, uint8_t access) {
    sigil_file *file = allocate(sizeof(*file));
    file->refcount = 1;
    file->name = (sigil_string *)name;
    sigil_string_retain(file->name);
    file->stream = file->output = stream;
    file->access = access;
    /* A C stream that reads and writes needs a position, so without one each way gets its own. */
    if (stream != NULL && access == (FILE_READS | FILE_WRITES) && fseeko(stream, 0, SEEK_CUR) != 0) {
        int descriptor = fcntl(fileno(stream), F_DUPFD_CLOEXEC, 0);
        FILE *output = descriptor >= 0 ? fdopen(descriptor, "w") : NULL;
        if (output != NULL) {
            file->output = output;
        } else if (descriptor >= 0) {
            close(descriptor);
        }
    }
    if (stream != NULL && sigil_in_worker()) {
        sigil_workers->when_trapped(close_own_files);
        file->listed = 1;
        file->next = own_files;
        if (own_files != NULL) own_files->previous = file;
        own_files = file;
    }
    return file;
}

FILE *sigil_file_put_layer(sigil_file *file, FILE *layer, int *failure) {
    FILE *system = file->stream;
    file->stream = file->output = layer;
    file->layer_failure = failure;
    return system;
}

int sigil_file_share(const sigil_file *file) {
    if (!file->closed) return fcntl(fileno(file->stream), F_DUPFD_CLOEXEC, 0);
    errno = EBADF;
    return -1;
}

sigil_file *sigil_file_standard(int32_t descriptor) {
    static const char *const names[] = {"<stdin>", "<stdout>", "<stderr>"};
    FILE *stream = descriptor == 0 ? stdin : descriptor == 1 ? stdout : stderr;
    sigil_string *name = text(names[descriptor]);
    sigil_file *file = sigil_file_new(stream, name, descriptor == 0 ? FILE_READS : FILE_WRITES);
    sigil_string_release(name);
    file->standard = 1;
    return file;
}

bool sigil_file_is_terminal(const sigil_file *file) {
    return file->stream != NULL && !file->closed && isatty(fileno(file->stream));
}

/* Close the stream once. Returns an errno value or 0. */
static int close_stream(sigil_file *file) {
    if (file->closed) return file->failure;
    file->closed = 1;
    if (file->stream == NULL) return 0;
    errno = 0;
    int status = !file->standard ? fclose(file->output) : file->access & FILE_WRITES ? fflush(file->output) : 0;
    if (status != 0 && file->failure == 0) file->failure = errno != 0 ? errno : EIO;
    if (file->output != file->stream) fclose(file->stream);
    file->stream = file->output = NULL;
    return file->failure;
}

static void drop_buffer(FILE *stream) {
#ifdef __linux__
    __fpurge(stream);
#else
    fpurge(stream);
#endif
}

/* The text that waits in a buffer is dropped, as when a contract ends the program: the worker did not finish it. */
static void close_own_files(void) {
    for (sigil_file *file = own_files; file != NULL; file = file->next) {
        if (file->standard || file->closed) continue;
        /* A layer that failed writes nothing more, also not the end of its data. */
        if (file->layer_failure != NULL) *file->layer_failure = ECANCELED;
        drop_buffer(file->output);
        close_stream(file);
    }
}

void sigil_file_retain(sigil_file *file) {
    if (file != NULL) ++file->refcount;
}

void sigil_file_release(sigil_file *file) {
    if (sigil_release_tracer != NULL) return;
    if (file == NULL || --file->refcount != 0) return;
    /* A standard stream keeps its buffer, which other handles and `print` use, until the program ends. */
    if (!file->standard) close_stream(file);
    if (file->listed) {
        *(file->previous != NULL ? &file->previous->next : &own_files) = file->next;
        if (file->next != NULL) file->next->previous = file->previous;
    }
    sigil_string_release(file->name);
    free(file->bytes);
    free(file);
}

/* Errors of an open file */

enum { WRONG_WAY = -1, CLOSED = -2, NO_POSITION = -4 };

/* Whether a file has no place in the system that a program can ask about. Returns one of the numbers above or 0. */
static int without_position(const sigil_file *file) {
    return file->closed ? CLOSED : file->layer_failure != NULL ? NO_POSITION : 0;
}

/* Remember the first failed write for close. Returns its errno value. */
static int write_failed(sigil_file *file) {
    int error = errno != 0 ? errno : EIO;
    clearerr(file->output);
    if (file->failure == 0 && error != EINTR) file->failure = error;
    return error;
}

/* Hand the buffered writes to the system. Returns an errno value, CLOSED, or 0. */
static int flush_writes(sigil_file *file) {
    if (file->closed) return CLOSED;
    if (file->stream == NULL || !(file->access & FILE_WRITES) || file->last == FILE_READS) return 0;
    errno = 0;
    if (fflush(file->output) == 0) return 0;
    return write_failed(file);
}

/* Make the file ready to read or to write. Returns an errno value, WRONG_WAY, CLOSED, or 0. */
static int prepare(sigil_file *file, uint8_t use) {
    if (file->closed) return CLOSED;
    if (!(file->access & use)) return WRONG_WAY;
    if (file->stream == NULL) return 0;
    if (file->last != 0 && file->last != use) {
        int error = flush_writes(file);
        if (error != 0) return error;
        if (file->output == file->stream && fseeko(file->stream, 0, SEEK_CUR) != 0) return errno;
    }
    file->last = use;
    return 0;
}

static std_error file_error(const sigil_file *file, int error, const char *operation) {
    if (error == CLOSED) return sigil_file_path_error(because(IO_CLOSED), operation, file->name, "the file is closed");
    if (error == WRONG_WAY) {
        const char *reason = file->access & FILE_READS ? "not open for writing" : "not open for reading";
        return sigil_file_path_error(because(IO_INVALID_ARGUMENT), operation, file->name, reason);
    }
    if (error == NO_POSITION) {
        return sigil_file_path_error(because(IO_INVALID_ARGUMENT), operation, file->name, "not for a compressed file");
    }
    /* A pipe or a terminal has no position. */
    if (error == ESPIPE) {
        return sigil_file_path_error(because(IO_INVALID_ARGUMENT), operation, file->name, strerror(error));
    }
    return sigil_file_system_error(error, operation, file->name);
}

static std_error not_utf8(const sigil_file *file, const char *operation, uint64_t offset) {
    return sigil_file_text_error(operation, file->name, offset);
}

static void finish(none_result *result, const sigil_file *file, int error, const char *operation) {
    *result = (none_result){.ok = error == 0};
    if (error != 0) result->error = file_error(file, error, operation);
}

/* Reading */

typedef struct {
    uint8_t *bytes;
    size_t length;
    size_t capacity;
} block;

static void reserve(block *found, size_t more) {
    if (more <= found->capacity - found->length) return;
    if (found->capacity > SIZE_MAX / 2 - more) sigil_abort_oom();
    found->capacity = found->capacity * 2 + more;
    uint8_t *grown = realloc(found->bytes, found->capacity);
    if (grown == NULL) sigil_abort_oom();
    found->bytes = grown;
}

/* Read up to `limit` bytes, fewer only at the end. Returns an errno value or 0. */
static int read_block(sigil_file *file, size_t limit, block *found) {
    if (file->stream == NULL) {
        size_t left = file->length - file->position;
        size_t count = left < limit ? left : limit;
        reserve(found, count + 1);
        if (count > 0) memcpy(found->bytes, file->bytes + file->position, count);
        found->length = count;
        file->position += count;
        return 0;
    }
    /* Forget an earlier end of file: the file may have grown. A terminal would ask again. */
    if (feof(file->stream) && ftello(file->stream) >= 0) clearerr(file->stream);
    while (found->length < limit) {
        size_t step = limit - found->length < 65536 ? limit - found->length : 65536;
        reserve(found, step);
        errno = 0;
        size_t count = fread(found->bytes + found->length, 1, step, file->stream);
        found->length += count;
        if (count == step) continue;
        if (ferror(file->stream)) {
            int error = errno != 0 ? errno : EIO;
            clearerr(file->stream);
            if (error == EINTR) continue;
            return error;
        }
        break;
    }
    return 0;
}

static sigil_list *block_list(const sigil_type_ops *ops, block *found) {
    uint8_t *data = found->bytes;
    if (found->length == 0) {
        free(data);
        data = NULL;
        found->capacity = 0;
    } else if (found->length <= found->capacity / 2) {
        uint8_t *packed = realloc(data, found->length);
        if (packed != NULL) {
            data = packed;
            found->capacity = found->length;
        }
    }
    found->bytes = NULL;
    return sigil_list_adopt(ops, data, found->length, found->capacity);
}

void sigil_file_read(sigil_file *file, int32_t count, const sigil_type_ops *byte_ops, option_result *result) {
    *result = (option_result){0};
    if (count < 0) {
        result->error =
            sigil_file_path_error(because(IO_INVALID_ARGUMENT), "read", file->name, "the count must not be negative");
        return;
    }
    block found = {0};
    int error = prepare(file, FILE_READS);
    if (error == 0) error = read_block(file, (size_t)count, &found);
    result->ok = error == 0;
    if (error != 0) {
        result->error = file_error(file, error, "read");
    } else if (found.length > 0 || count == 0) {
        result->found.present = 1;
        result->found.value = block_list(byte_ops, &found);
    }
    free(found.bytes);
}

void sigil_file_read_bytes(sigil_file *file, const sigil_type_ops *byte_ops, value_result *result) {
    *result = (value_result){0};
    block found = {0};
    int error = prepare(file, FILE_READS);
    if (error == 0) error = read_block(file, SIZE_MAX, &found);
    result->ok = error == 0;
    if (error != 0) {
        result->error = file_error(file, error, "read_bytes");
    } else {
        result->value = block_list(byte_ops, &found);
    }
    free(found.bytes);
}

/* `count` can come from the data, so read_block takes memory only for what is there. */
void sigil_file_read_exact(sigil_file *file, int64_t count, const sigil_type_ops *byte_ops, value_result *result) {
    *result = (value_result){0};
    if (count < 0) {
        result->error = sigil_file_path_error(because(IO_INVALID_ARGUMENT), "read_exact", file->name,
                                              "the count must not be negative");
        return;
    }
    block found = {0};
    int error = prepare(file, FILE_READS);
    if (error == 0) error = read_block(file, (size_t)count, &found);
    if (error != 0) {
        result->error = file_error(file, error, "read_exact");
    } else if (found.length < (size_t)count) {
        char reason[96];
        snprintf(reason, sizeof(reason), "expected %lld byte%s but the data ends after %zu", (long long)count,
                 count == 1 ? "" : "s", found.length);
        result->error = sigil_file_path_error(because(IO_INVALID_DATA), "read_exact", file->name, reason);
    } else {
        result->ok = 1;
        result->value = block_list(byte_ops, &found);
    }
    free(found.bytes);
}

void sigil_file_read_text(sigil_file *file, value_result *result) {
    *result = (value_result){0};
    block found = {0};
    uint64_t bad_offset;
    int error = prepare(file, FILE_READS);
    if (error == 0) error = read_block(file, SIZE_MAX, &found);
    if (error != 0) {
        result->error = file_error(file, error, "read_text");
    } else {
        result->value = sigil_string_from_utf8(found.bytes, found.length, &bad_offset);
        result->ok = result->value != NULL;
        if (!result->ok) result->error = not_utf8(file, "read_text", bad_offset);
    }
    free(found.bytes);
}

enum { LINE_BAD_TEXT = -3 };

/* Store the next line, or NULL at the end. Returns an errno value, WRONG_WAY, CLOSED, LINE_BAD_TEXT, or 0. */
static int next_line(sigil_file *file, sigil_string **line, uint64_t *bad_offset) {
    *line = NULL;
    int error = prepare(file, FILE_READS);
    if (error != 0) return error;
    char *owned = NULL;
    const uint8_t *bytes;
    size_t length;
    if (file->stream == NULL) {
        bytes = file->bytes + file->position;
        size_t left = file->length - file->position;
        if (left == 0) return 0;
        const uint8_t *feed = memchr(bytes, '\n', left);
        length = feed != NULL ? (size_t)(feed - bytes) + 1 : left;
        file->position += length;
    } else {
        size_t capacity = 0;
        if (feof(file->stream) && ftello(file->stream) >= 0) clearerr(file->stream);
        ssize_t count;
        do {
            errno = 0;
            count = getdelim(&owned, &capacity, '\n', file->stream);
            /* A failure can come after a part of the line. */
            error = ferror(file->stream) ? (errno != 0 ? errno : EIO) : 0;
            if (error != 0) clearerr(file->stream);
        } while (count < 0 && error == EINTR);
        if (count < 0 || error != 0) {
            free(owned);
            return error;
        }
        bytes = (const uint8_t *)owned;
        length = (size_t)count;
    }
    if (bytes[length - 1] == '\n') {
        --length;
        if (length > 0 && bytes[length - 1] == '\r') --length;
    }
    *line = sigil_string_from_utf8(bytes, length, bad_offset);
    free(owned);
    return *line == NULL ? LINE_BAD_TEXT : 0;
}

void sigil_file_read_line(sigil_file *file, option_result *result) {
    *result = (option_result){0};
    sigil_string *line;
    uint64_t bad_offset;
    int error = next_line(file, &line, &bad_offset);
    result->ok = error == 0;
    result->found.present = line != NULL;
    result->found.value = line;
    if (error == LINE_BAD_TEXT) {
        result->error = not_utf8(file, "read_line", bad_offset);
    } else if (error != 0) {
        result->error = file_error(file, error, "read_line");
    }
}

static uint8_t pull_line(void *source, void *output, sigil_pipeline_error_value *failure) {
    sigil_string *line;
    uint64_t bad_offset;
    int error = next_line(source, &line, &bad_offset);
    if (error != 0) {
        *failure = error == CLOSED   ? sigil_pipeline_error_new("closed", "the file is closed")
            : error == LINE_BAD_TEXT ? sigil_pipeline_error_new("invalid_data", "a line is not valid UTF-8")
                                     : sigil_pipeline_error_new("io_failure", "the file could not be read");
        return SIGIL_PULL_ERROR;
    }
    if (line == NULL) return SIGIL_PULL_DONE;
    *(sigil_string **)output = line;
    return SIGIL_PULL_VALUE;
}

static void release_source(void *source) {
    sigil_file_release(source);
}

void *sigil_file_lines(sigil_file *file, const sigil_type_ops *string_ops) {
    sigil_file_retain(file);
    return sigil_pull_iterator_new(file, string_ops, pull_line, release_source);
}

/* Writing */

/* Returns an errno value, WRONG_WAY, CLOSED, or 0. */
static int write_all(sigil_file *file, const uint8_t *bytes, size_t length) {
    int error = prepare(file, FILE_WRITES);
    if (error != 0 || length == 0) return error;
    if (file->stream == NULL) {
        block contents = {file->bytes, file->length, file->capacity};
        reserve(&contents, length);
        memcpy(contents.bytes + contents.length, bytes, length);
        file->bytes = contents.bytes;
        file->length = contents.length + length;
        file->capacity = contents.capacity;
        return 0;
    }
    while (length > 0) {
        errno = 0;
        size_t count = fwrite(bytes, 1, length, file->output);
        bytes += count;
        length -= count;
        if (length == 0) break;
        error = write_failed(file);
        if (error != EINTR) return error;
    }
    return 0;
}

void sigil_file_write(sigil_file *file, const sigil_string *value, none_result *result) {
    int error = write_all(file, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    finish(result, file, error, "write");
}

void sigil_file_write_line(sigil_file *file, const sigil_string *value, none_result *result) {
    int error = write_all(file, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    if (error == 0) error = write_all(file, (const uint8_t *)"\n", 1);
    finish(result, file, error, "write_line");
}

void sigil_file_write_bytes(sigil_file *file, const sigil_list *data, none_result *result) {
    finish(result, file, write_all(file, data->data, (size_t)data->length), "write_bytes");
}

void sigil_file_flush(sigil_file *file, none_result *result) {
    finish(result, file, flush_writes(file), "flush");
}

void sigil_file_sync(sigil_file *file, none_result *result) {
    int error = without_position(file);
    if (error == 0) error = flush_writes(file);
    if (error == 0 && fsync(fileno(file->stream)) != 0) {
        error = errno;
        /* EINVAL says that a pipe or a terminal has nothing to sync. */
        if (error != EINVAL && file->failure == 0) file->failure = error;
    }
    finish(result, file, error, "sync");
}

/* Position and size */

static void finish_number(number_result *result, const sigil_file *file, int error, int64_t value,
                          const char *operation) {
    *result = (number_result){.ok = error == 0, .value = error == 0 ? value : 0};
    if (error != 0) result->error = file_error(file, error, operation);
}

void sigil_file_position(sigil_file *file, number_result *result) {
    int error = without_position(file);
    off_t position = error == 0 ? ftello(file->stream) : 0;
    finish_number(result, file, position < 0 ? errno : error, (int64_t)position, "position");
}

void sigil_file_seek(sigil_file *file, int64_t position, none_result *result) {
    int error = without_position(file);
    if (error == 0) error = flush_writes(file);
    if (error == 0 && position < 0) error = EINVAL;
    if (error == 0 && fseeko(file->stream, (off_t)position, SEEK_SET) != 0) error = errno;
    if (error == 0) file->last = 0;
    finish(result, file, error, "seek");
}

/* Only a regular file has a size to ask for or to change. */
static int examine(sigil_file *file, struct stat *details) {
    int error = without_position(file);
    if (error == 0) error = flush_writes(file);
    if (error != 0) return error;
    if (fstat(fileno(file->stream), details) != 0) return errno;
    return S_ISREG(details->st_mode) ? 0 : ESPIPE;
}

void sigil_file_size(sigil_file *file, number_result *result) {
    struct stat details;
    int error = examine(file, &details);
    finish_number(result, file, error, error == 0 ? (int64_t)details.st_size : 0, "size");
}

void sigil_file_truncate(sigil_file *file, int64_t size, none_result *result) {
    struct stat details;
    int error = examine(file, &details);
    if (error == 0 && !(file->access & FILE_WRITES)) error = WRONG_WAY;
    if (error == 0 && size < 0) error = EINVAL;
    if (error == 0) {
        /* Drop what was read ahead, which the new size can make stale. */
        off_t position = ftello(file->stream);
        if (position < 0 || fflush(file->stream) != 0 || ftruncate(fileno(file->stream), (off_t)size) != 0 ||
            fseeko(file->stream, position, SEEK_SET) != 0) {
            error = errno;
        }
        file->last = 0;
    }
    finish(result, file, error, "truncate");
}

void sigil_file_close(sigil_file *file, none_result *result) {
    finish(result, file, close_stream(file), "close");
}

/* Bytes in memory */

sigil_file *sigil_file_memory(const sigil_string *value) {
    sigil_file *file = sigil_file_new(NULL, NULL, FILE_READS | FILE_WRITES);
    write_all(file, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    return file;
}

void sigil_file_memory_text(const sigil_file *file, value_result *result) {
    *result = (value_result){0};
    uint64_t bad_offset;
    result->value = sigil_string_from_utf8(file->bytes, file->length, &bad_offset);
    result->ok = result->value != NULL;
    if (!result->ok) result->error = not_utf8(file, "text", bad_offset);
}

sigil_list *sigil_file_memory_bytes(const sigil_file *file, const sigil_type_ops *byte_ops) {
    sigil_list *bytes = sigil_list_new(byte_ops, file->bytes, file->length);
    if (bytes == NULL) sigil_abort_oom();
    return bytes;
}

int64_t sigil_file_memory_size(const sigil_file *file) {
    return (int64_t)file->length;
}

void sigil_file_memory_clear(sigil_file *file) {
    file->length = file->position = 0;
}
