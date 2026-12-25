#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#else
#define _GNU_SOURCE
#endif
#include "../lists_internal.h"
#include "files.h"

#include <errno.h>
#include <limits.h>
#include <string.h>
#include <unistd.h>

#ifdef __has_include
#if !__has_include(<zlib.h>)
#error "std.gzip needs the zlib library: install zlib1g-dev (Debian, Ubuntu), zlib-devel (Fedora) or zlib (Homebrew, Arch)"
#endif
#endif
#include <zlib.h>

/* std.gzip: a stream of zlib for data in memory, and the same between a File and the system. */

/* In the order of the variants of GzipReason. */
enum { GZIP_DAMAGED, GZIP_INCOMPLETE, GZIP_TOO_LARGE, NO_PROBLEM = -1 };
/* zlib: 15 is the largest window, and 16 more asks for the header and the checksum of gzip. */
enum { GZIP_FORMAT = 15 + 16, MEMORY = 8, STEP = 65536 };

typedef struct sigil_gzip_stream {
    uint64_t refcount;
    z_stream zlib;
    int level; /* 0 to read, and -1 before the first data */
    uint8_t inside; /* a part has begun and has not ended; several of them are one text */
    uint8_t began;  /* there was a part */
    int problem;    /* it stays: nothing after damaged data makes sense */
    uint64_t left;  /* how many bytes may still come out */
} stream;

static void open_zlib(stream *made, int level) {
    made->level = level;
    int status = level > 0 ? deflateInit2(&made->zlib, level, Z_DEFLATED, GZIP_FORMAT, MEMORY, Z_DEFAULT_STRATEGY)
                                  : inflateInit2(&made->zlib, GZIP_FORMAT);
    if (status == Z_MEM_ERROR) sigil_abort_oom();
    if (status != Z_OK) abort();
}

static void close_zlib(stream *closed) {
    if (closed->level > 0) {
        deflateEnd(&closed->zlib);
    } else if (closed->level == 0) {
        inflateEnd(&closed->zlib);
    }
}

/* Unpack until the input is used up, the output is full, or the data is wrong. */
static void unpack(stream *used) {
    z_stream *zlib = &used->zlib;
    while (used->problem == NO_PROBLEM) {
        if (!used->inside) {
            /* Zeros can fill a file up, for example on a tape. */
            while (used->began && zlib->avail_in > 0 && *zlib->next_in == 0) ++zlib->next_in, --zlib->avail_in;
            if (zlib->avail_in == 0) return;
            used->inside = used->began = 1;
        }
        int status = inflate(zlib, Z_NO_FLUSH);
        if (status == Z_STREAM_END) {
            used->inside = 0;
            inflateReset(zlib);
        } else if (status == Z_BUF_ERROR || (status == Z_OK && (zlib->avail_out == 0 || zlib->avail_in == 0))) {
            return;
        } else if (status == Z_MEM_ERROR) {
            sigil_abort_oom();
        } else if (status != Z_OK) {
            used->problem = GZIP_DAMAGED;
        }
    }
}

/* Data in memory */

/* The state of zlib is large, so it waits for the first data. */
stream *sigil_gzip_stream_new(void) {
    stream *made = allocate(sizeof(*made));
    made->refcount = 1;
    made->level = -1;
    made->problem = NO_PROBLEM;
    return made;
}

void sigil_gzip_stream_retain(stream *kept) {
    if (kept != NULL) kept->refcount++;
}

void sigil_gzip_stream_release(stream *dropped) {
    if (dropped == NULL || --dropped->refcount != 0) return;
    close_zlib(dropped);
    free(dropped);
}

/* Run the stream over all the bytes, and return what comes out. */
static sigil_list *run(stream *used, const sigil_list *data, int flush, const sigil_type_ops *byte_ops) {
    z_stream *zlib = &used->zlib;
    sigil_file_contents found = {0};
    size_t capacity = 0;
    uint64_t waiting = data->length;
    zlib->next_in = data->data;
    zlib->avail_in = 0;
    do {
        if (zlib->avail_in == 0) {
            zlib->avail_in = waiting < UINT_MAX ? (uInt)waiting : UINT_MAX;
            waiting -= zlib->avail_in;
        }
        if (capacity - found.length < STEP) {
            if (capacity > SIZE_MAX / 2 - STEP) sigil_abort_oom();
            capacity = capacity * 2 + STEP;
            uint8_t *grown = realloc(found.bytes, capacity);
            if (grown == NULL) sigil_abort_oom();
            found.bytes = grown;
        }
        size_t room = capacity - found.length;
        zlib->avail_out = room < UINT_MAX ? (uInt)room : UINT_MAX;
        zlib->next_out = found.bytes + found.length;
        uInt before = zlib->avail_out;
        if (used->level > 0) {
            deflate(zlib, waiting == 0 ? flush : Z_NO_FLUSH);
        } else {
            unpack(used);
            if (used->problem == NO_PROBLEM && before - zlib->avail_out > used->left) used->problem = GZIP_TOO_LARGE;
            used->left -= used->problem == NO_PROBLEM ? before - zlib->avail_out : 0;
        }
        found.length += before - zlib->avail_out;
    } while (used->problem == NO_PROBLEM && (zlib->avail_out == 0 || zlib->avail_in > 0 || waiting > 0));
    zlib->next_in = NULL; /* the list can go away */
    if (used->problem != NO_PROBLEM) found.length = 0;
    return sigil_file_bytes_list(byte_ops, &found);
}

/* The compressed text ends when `last` is true, and more data begins another one. */
sigil_list *sigil_gzip_pack(stream *used, const sigil_list *data, uint8_t last, int32_t level,
                            const sigil_type_ops *byte_ops) {
    if (used->level < 0) open_zlib(used, level);
    sigil_list *found = run(used, data, last & 1 ? Z_FINISH : Z_NO_FLUSH, byte_ops);
    if (last & 1) deflateReset(&used->zlib);
    return found;
}

/* `limit` is for all the data of the stream. After a problem there is nothing more. */
sigil_list *sigil_gzip_unpack(stream *used, const sigil_list *data, int64_t limit, const sigil_type_ops *byte_ops) {
    if (used->level < 0) {
        used->left = (uint64_t)limit;
        open_zlib(used, 0);
    }
    return run(used, data, Z_NO_FLUSH, byte_ops);
}

/* Why the data so far is no complete text, or NO_PROBLEM. */
int32_t sigil_gzip_problem(const stream *used, uint8_t ended) {
    if (used->problem != NO_PROBLEM || !(ended & 1)) return used->problem;
    return used->inside || !used->began ? GZIP_INCOMPLETE : NO_PROBLEM;
}

/* Files */

typedef struct {
    stream stream;
    FILE *system;
    int failure; /* errno value of what ended the layer */
    uint8_t bytes[STEP];
} layer;

static int stop_layer(layer *used, int error) {
    used->failure = errno = error;
    return -1;
}

static ssize_t read_layer(void *cookie, char *bytes, size_t count) {
    layer *used = cookie;
    z_stream *zlib = &used->stream.zlib;
    if (used->failure != 0) return stop_layer(used, used->failure);
    zlib->next_out = (uint8_t *)bytes;
    zlib->avail_out = count < INT_MAX ? (uInt)count : INT_MAX;
    uInt room = zlib->avail_out;
    for (;;) {
        unpack(&used->stream);
        /* What comes before the damage is still good. */
        if (zlib->avail_out < room) return (ssize_t)(room - zlib->avail_out);
        if (used->stream.problem != NO_PROBLEM) return stop_layer(used, SIGIL_FILE_DAMAGED);
        ssize_t found;
        do {
            found = read(fileno(used->system), used->bytes, STEP);
        } while (found < 0 && errno == EINTR);
        if (found < 0) return -1;
        if (found == 0 && sigil_gzip_problem(&used->stream, 1) != NO_PROBLEM) return stop_layer(used, SIGIL_FILE_CUT);
        if (found == 0) return 0;
        zlib->next_in = used->bytes;
        zlib->avail_in = (uInt)found;
    }
}

/* Compress what the stream has as its input, and hand it to the system. Returns an errno value or 0. */
static int pack(layer *used, int flush) {
    z_stream *zlib = &used->stream.zlib;
    do {
        zlib->next_out = used->bytes;
        zlib->avail_out = STEP;
        deflate(zlib, flush);
        used->failure = sigil_file_write_all(fileno(used->system), NULL, used->bytes, STEP - zlib->avail_out);
        if (used->failure != 0) return used->failure;
    } while (zlib->avail_out == 0);
    return 0;
}

/* The C library takes 0 for a failure here. */
static ssize_t write_layer(void *cookie, const char *bytes, size_t count) {
    layer *used = cookie;
    if (count > INT_MAX) count = INT_MAX;
    used->stream.zlib.next_in = (uint8_t *)bytes; /* zlib only reads it */
    used->stream.zlib.avail_in = (uInt)count;
    /* A part of the output can be missing after a failure, so nothing more goes there. */
    int error = used->failure != 0 ? used->failure : pack(used, Z_NO_FLUSH);
    if (error == 0) return (ssize_t)count;
    stop_layer(used, error);
    return 0;
}

static int close_layer(void *cookie) {
    layer *used = cookie;
    int error = 0;
    if (used->stream.level > 0) {
        used->stream.zlib.avail_in = 0;
        error = used->failure != 0 ? used->failure : pack(used, Z_FINISH);
    }
    if (fclose(used->system) != 0 && error == 0) error = errno;
    close_zlib(&used->stream);
    free(used);
    errno = error;
    return error == 0 ? 0 : -1;
}

#ifdef __APPLE__
static int read_cookie(void *cookie, char *bytes, int count) {
    return (int)read_layer(cookie, bytes, (size_t)count);
}

static int write_cookie(void *cookie, const char *bytes, int count) {
    ssize_t written = write_layer(cookie, bytes, (size_t)count);
    return written == 0 && count > 0 ? -1 : (int)written;
}

static FILE *open_layer(layer *used) {
    return funopen(used, used->stream.level > 0 ? NULL : read_cookie, used->stream.level > 0 ? write_cookie : NULL,
                   NULL, close_layer);
}
#else
static FILE *open_layer(layer *used) {
    cookie_io_functions_t functions = {.read = read_layer, .write = write_layer, .close = close_layer};
    return fopencookie(used, used->stream.level > 0 ? "w" : "r", functions);
}
#endif

/* Put gzip between an open file and the system. Level 0 reads, and the others write. */
void sigil_gzip_layer(sigil_file *file, int32_t level) {
    layer *used = allocate(sizeof(*used));
    used->stream.problem = NO_PROBLEM;
    open_zlib(&used->stream, level);
    FILE *stream = open_layer(used);
    if (stream == NULL) sigil_abort_oom();
    setvbuf(stream, NULL, _IOFBF, STEP);
    used->system = sigil_file_put_layer(file, stream);
}
