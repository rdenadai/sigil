#define _DEFAULT_SOURCE
#include "../../lists_internal.h"
#include "../files/files.h"

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

/* Natives of std.system.shared (SEP-044): bytes that several processes map at once.
 *
 * Another process can write the bytes at any moment, so every access is an atomic
 * one: relaxed for the plain views, sequentially consistent for the atomics. A race
 * then gives a torn value, never undefined behavior. */

_Static_assert(__atomic_always_lock_free(4, 0) && __atomic_always_lock_free(8, 0),
               "atomics on shared memory must work between processes");
_Static_assert(sizeof(size_t) >= 8 && sizeof(off_t) >= 8, "sizes and offsets are int64");

/* A mapping that another process can shrink. The signal handler reads these while other
 * threads map and unmap, so a node is reused but never freed. Both fields are 0 when free. */
typedef struct region {
    _Atomic uintptr_t start;
    _Atomic uint64_t size;
    struct region *next;
} region;

/* The memory. `handles` counts the handles of all runtimes of the process; the count inside a
 * handle belongs to one runtime and is not atomic. */
typedef struct {
    _Atomic uint64_t handles;
    uint8_t *bytes;
    int64_t size;
    region *named; /* NULL without a name: nobody else can shrink it */
} shared_block;

typedef struct {
    uint64_t refcount;
    shared_block *block;
} sigil_shared_buffer;

/* Result[SharedBuffer, SharedError] */
typedef struct {
    uint8_t ok;
    sigil_shared_buffer *buffer;
    std_error error;
} buffer_result;

/* Errors */

static cause shared_cause(int error) {
    switch (error) {
        case EINVAL: return because(SHARED_INVALID_ARGUMENT);
        case ENOENT: return because(SHARED_NOT_FOUND);
        case EEXIST: return because(SHARED_ALREADY_EXISTS);
        case EACCES:
        case EPERM: return because(SHARED_PERMISSION_DENIED);
        default: return because_other(SHARED_OTHER, error);
    }
}

static std_error shared_error(int error, const char *operation, const sigil_string *name) {
    return sigil_file_path_error(shared_cause(error), operation, name, strerror(error));
}

/* A process can only map an object that is there, so memory that goes away later raises SIGBUS at the
 * access. Every access to a mapping is in this file and holds no lock, so the handler may end the program
 * the way every other trap does. */
static _Atomic(region *) regions;
static struct sigaction previous_action;

static void report_lost_memory(int signal_number, siginfo_t *info, void *context) {
    (void)context;
    uintptr_t address = (uintptr_t)info->si_addr;
    for (region *entry = info->si_code == BUS_ADRERR ? atomic_load(&regions) : NULL; entry != NULL; entry = entry->next) {
        uintptr_t start = atomic_load(&entry->start);
        if (start != 0 && address >= start && address - start < atomic_load(&entry->size)) {
            fputs("Runtime error: shared buffer: its memory is gone: another process made it smaller, or the system "
                  "has no shared memory left\n", stderr);
            if (sigil_workers != NULL) sigil_workers->leave();
            exit(1);
        }
    }
    /* Not ours: the access runs again, or the signal comes again, under the action from before. */
    sigaction(signal_number, &previous_action, NULL);
    if (info->si_code <= 0) raise(signal_number);
}

static void watch_lost_memory(void) {
    static atomic_flag installed = ATOMIC_FLAG_INIT;
    if (atomic_flag_test_and_set(&installed)) return;
    /* An overflow of the stack may arrive as SIGBUS too, and then only the signal stack has room. */
    struct sigaction action = {.sa_sigaction = report_lost_memory, .sa_flags = SA_SIGINFO | SA_ONSTACK};
    sigemptyset(&action.sa_mask);
    sigaction(SIGBUS, NULL, &previous_action);
    sigaction(SIGBUS, &action, NULL);
}

static region *add_region(const void *bytes, int64_t size) {
    watch_lost_memory();
    region *entry = atomic_load(&regions);
    uintptr_t unused = 0;
    while (entry != NULL && !atomic_compare_exchange_strong(&entry->start, &unused, (uintptr_t)bytes)) {
        unused = 0;
        entry = entry->next;
    }
    if (entry == NULL) {
        entry = allocate(sizeof(*entry));
        atomic_store(&entry->start, (uintptr_t)bytes);
        entry->next = atomic_load(&regions);
        while (!atomic_compare_exchange_weak(&regions, &entry->next, entry)) {
        }
    }
    atomic_store(&entry->size, (uint64_t)size);
    return entry;
}

static void remove_region(region *entry) {
    if (entry == NULL) return;
    atomic_store(&entry->size, 0);
    atomic_store(&entry->start, 0);
}

/* Handles */

static sigil_shared_buffer *new_buffer(void *bytes, int64_t size, uint8_t is_named) {
    shared_block *block = allocate(sizeof(*block));
    atomic_init(&block->handles, 1);
    block->bytes = bytes;
    block->size = size;
    block->named = is_named ? add_region(bytes, size) : NULL;
    sigil_shared_buffer *buffer = allocate(sizeof(*buffer));
    buffer->refcount = 1;
    buffer->block = block;
    return buffer;
}

void sigil_shared_buffer_retain(sigil_shared_buffer *buffer) {
    if (buffer != NULL) ++buffer->refcount;
}

void sigil_shared_buffer_release(sigil_shared_buffer *buffer) {
    if (sigil_release_tracer != NULL) return;
    if (buffer == NULL || --buffer->refcount > 0) return;
    shared_block *block = buffer->block;
    free(buffer);
    if (atomic_fetch_sub(&block->handles, 1) > 1) return;
    remove_region(block->named);
    munmap(block->bytes, (size_t)block->size);
    free(block);
}

/* A handle to the same memory for another worker. The count of handles is atomic, and the one of aliases is not. */
sigil_shared_buffer *sigil_shared_buffer_share(sigil_shared_buffer *buffer) {
    sigil_shared_buffer *shared = allocate(sizeof(*shared));
    *shared = (sigil_shared_buffer){1, buffer->block};
    atomic_fetch_add(&buffer->block->handles, 1);
    return shared;
}

/* Creating, opening and unlinking */

enum { LONGEST_NAME = 30 }; /* macOS allows 31 bytes with the slash */

/* Write "/name" and return whether the name is valid. */
static uint8_t object_name(const sigil_string *name, char object[LONGEST_NAME + 2], const char *operation,
                           std_error *error) {
    static const char allowed[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-";
    uint64_t length = sigil_string_byte_length(name);
    uint8_t valid = length >= 1 && length <= LONGEST_NAME;
    if (valid) {
        object[0] = '/';
        memcpy(object + 1, sigil_string_bytes(name), (size_t)length);
        object[length + 1] = '\0';
        /* A NUL inside the name ends the span early. "." and ".." are folders where names are files. */
        valid = strspn(object + 1, allowed) == length && strcmp(object, "/.") != 0 && strcmp(object, "/..") != 0;
    }
    if (!valid) {
        *error = sigil_file_path_error(because(SHARED_INVALID_ARGUMENT), operation, name,
                                       "a name has 1 to 30 characters from A-Z, a-z, 0-9, '_', '.' and '-'");
    }
    return valid;
}

/* Give the new object its size and its memory. Without the memory, a full system would raise SIGBUS at some
 * later write instead of an error here. */
static int reserve(int descriptor, int64_t size) {
#ifdef __linux__
    int error;
    do {
        error = posix_fallocate(descriptor, 0, (off_t)size);
    } while (error == EINTR);
    return error;
#else
    return ftruncate(descriptor, (off_t)size) == 0 ? 0 : errno;
#endif
}

static void *map(int descriptor, int64_t size, int flags) {
    return mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_SHARED | flags, descriptor, 0);
}

static uint8_t size_is_valid(int64_t size, const char *operation, const sigil_string *name, std_error *error) {
    if (size >= 1) return 1;
    *error = sigil_file_path_error(because(SHARED_INVALID_ARGUMENT), operation, name, "the size must be at least 1");
    return 0;
}

void sigil_shared_create(const sigil_string *name, int64_t size, buffer_result *result) {
    *result = (buffer_result){0};
    char object[LONGEST_NAME + 2];
    if (!object_name(name, object, "create", &result->error)) return;
    if (!size_is_valid(size, "create", name, &result->error)) return;
    /* shm_open makes the descriptor close-on-exec itself. */
    int descriptor = shm_open(object, O_CREAT | O_EXCL | O_RDWR, 0600);
    if (descriptor < 0) {
        result->error = shared_error(errno, "create", name);
        return;
    }
    int error = reserve(descriptor, size);
    void *bytes = MAP_FAILED;
    if (error == 0) {
        bytes = map(descriptor, size, 0);
        if (bytes == MAP_FAILED) error = errno;
    }
    close(descriptor);
    if (bytes == MAP_FAILED) {
        shm_unlink(object);
        /* The size is valid, so an EINVAL here is a failure of the system. */
        result->error = shared_error(error == EINVAL ? ENOMEM : error, "create", name);
        return;
    }
    result->ok = 1;
    result->buffer = new_buffer(bytes, size, 1);
}

void sigil_shared_open(const sigil_string *name, buffer_result *result) {
    *result = (buffer_result){0};
    char object[LONGEST_NAME + 2];
    if (!object_name(name, object, "open", &result->error)) return;
    int descriptor = shm_open(object, O_RDWR, 0);
    struct stat details;
    if (descriptor < 0 || fstat(descriptor, &details) != 0) {
        result->error = shared_error(errno, "open", name);
        if (descriptor >= 0) close(descriptor);
        return;
    }
    /* Names are common to all users, so another one may have taken this name to feed us its own bytes. */
    if (details.st_uid != geteuid()) {
        result->error = sigil_file_path_error(because(SHARED_PERMISSION_DENIED), "open", name,
                                              "it belongs to another user");
    } else if (details.st_size < 1) {
        /* The creator has made the name but not yet the memory. */
        result->error = sigil_file_path_error(because(SHARED_NOT_FOUND), "open", name, "the buffer has no memory yet");
    } else {
        void *bytes = map(descriptor, (int64_t)details.st_size, 0);
        if (bytes == MAP_FAILED) {
            result->error = shared_error(errno == EINVAL ? ENOMEM : errno, "open", name);
        } else {
            result->ok = 1;
            result->buffer = new_buffer(bytes, (int64_t)details.st_size, 1);
        }
    }
    close(descriptor);
}

void sigil_shared_unlink(const sigil_string *name, none_result *result) {
    *result = (none_result){0};
    char object[LONGEST_NAME + 2];
    if (!object_name(name, object, "unlink", &result->error)) return;
    if (shm_unlink(object) != 0) {
        result->error = shared_error(errno, "unlink", name);
        return;
    }
    result->ok = 1;
}

void sigil_shared_allocate(int64_t size, buffer_result *result) {
    *result = (buffer_result){0};
    if (!size_is_valid(size, "allocate", NULL, &result->error)) return;
    void *bytes = map(-1, size, MAP_ANONYMOUS);
    if (bytes == MAP_FAILED) {
        result->error = shared_error(errno == EINVAL ? ENOMEM : errno, "allocate", NULL);
        return;
    }
    result->ok = 1;
    result->buffer = new_buffer(bytes, size, 0);
}

int64_t sigil_shared_size(const sigil_shared_buffer *buffer) {
    return buffer->block->size;
}

/* Views */

static uint8_t *at(const sigil_shared_buffer *buffer, int64_t offset, int64_t count) {
    const shared_block *block = buffer->block;
    /* `size - count` cannot overflow, where `offset + count` could. */
    if (offset < 0 || offset > block->size - count) {
        sigil_report("Runtime error: shared buffer: offset %" PRId64 " out of range for a %" PRId64
                "-byte access in a %" PRId64 "-byte buffer",
                offset, count, block->size);
        sigil_stop(1);
    }
    return block->bytes + offset;
}

static uint8_t *aligned_at(const sigil_shared_buffer *buffer, int64_t offset, int64_t count) {
    uint8_t *address = at(buffer, offset, count);
    /* A mapping starts at a page, so the offset has the alignment of the address. */
    if (offset % count != 0) {
        sigil_report("Runtime error: shared buffer: offset %" PRId64 " is not aligned for a %" PRId64 "-byte atomic",
                offset, count);
        sigil_stop(1);
    }
    return address;
}

/* Copy between shared and private memory: whole words where the shared side is aligned. */
static void copy_out(uint8_t *target, const uint8_t *source, size_t count) {
    while (count > 0) {
        if ((uintptr_t)source % 8 == 0 && count >= 8) {
            uint64_t word = __atomic_load_n((const uint64_t *)source, __ATOMIC_RELAXED);
            memcpy(target, &word, 8);
            source += 8, target += 8, count -= 8;
        } else {
            *target++ = __atomic_load_n(source++, __ATOMIC_RELAXED);
            --count;
        }
    }
}

static void copy_in(uint8_t *target, const uint8_t *source, size_t count) {
    while (count > 0) {
        if ((uintptr_t)target % 8 == 0 && count >= 8) {
            uint64_t word;
            memcpy(&word, source, 8);
            __atomic_store_n((uint64_t *)target, word, __ATOMIC_RELAXED);
            source += 8, target += 8, count -= 8;
        } else {
            __atomic_store_n(target++, *source++, __ATOMIC_RELAXED);
            --count;
        }
    }
}

/* A plain view of 4 or 8 bytes: one atomic access when aligned, else byte by byte. The aligned path avoids the
 * copy loop, because programs call these in their inner loops. */
#define SHARED_VIEW(size, bits)                                                                                      \
    static inline bits load_##size(const sigil_shared_buffer *buffer, int64_t offset) {                              \
        const uint8_t *source = at(buffer, offset, size);                                                            \
        if (offset % size == 0) return __atomic_load_n((const bits *)source, __ATOMIC_RELAXED);                      \
        bits value;                                                                                                  \
        copy_out((uint8_t *)&value, source, size);                                                                   \
        return value;                                                                                                \
    }                                                                                                                \
    static inline void store_##size(const sigil_shared_buffer *buffer, int64_t offset, bits value) {                 \
        uint8_t *target = at(buffer, offset, size);                                                                  \
        if (offset % size == 0) {                                                                                    \
            __atomic_store_n((bits *)target, value, __ATOMIC_RELAXED);                                               \
        } else {                                                                                                     \
            copy_in(target, (const uint8_t *)&value, size);                                                          \
        }                                                                                                            \
    }

SHARED_VIEW(4, uint32_t)
SHARED_VIEW(8, uint64_t)

uint8_t sigil_shared_get_u8(const sigil_shared_buffer *buffer, int64_t offset) {
    return __atomic_load_n(at(buffer, offset, 1), __ATOMIC_RELAXED);
}

void sigil_shared_set_u8(const sigil_shared_buffer *buffer, int64_t offset, uint8_t value) {
    __atomic_store_n(at(buffer, offset, 1), value, __ATOMIC_RELAXED);
}

int32_t sigil_shared_get_i32(const sigil_shared_buffer *buffer, int64_t offset) {
    return (int32_t)load_4(buffer, offset);
}

void sigil_shared_set_i32(const sigil_shared_buffer *buffer, int64_t offset, int32_t value) {
    store_4(buffer, offset, (uint32_t)value);
}

int64_t sigil_shared_get_i64(const sigil_shared_buffer *buffer, int64_t offset) {
    return (int64_t)load_8(buffer, offset);
}

void sigil_shared_set_i64(const sigil_shared_buffer *buffer, int64_t offset, int64_t value) {
    store_8(buffer, offset, (uint64_t)value);
}

double sigil_shared_get_f64(const sigil_shared_buffer *buffer, int64_t offset) {
    uint64_t bits = load_8(buffer, offset);
    double value;
    memcpy(&value, &bits, sizeof(value));
    return value;
}

void sigil_shared_set_f64(const sigil_shared_buffer *buffer, int64_t offset, double value) {
    uint64_t bits;
    memcpy(&bits, &value, sizeof(bits));
    store_8(buffer, offset, bits);
}

sigil_list *sigil_shared_read_bytes(const sigil_shared_buffer *buffer, int64_t offset, int64_t count,
                                    const sigil_type_ops *byte_ops) {
    if (count < 0) {
        sigil_report("Runtime error: shared buffer: count %" PRId64 " is negative", count);
        sigil_stop(1);
    }
    const uint8_t *source = at(buffer, offset, count);
    sigil_file_contents contents = {allocate(count > 0 ? (size_t)count : 1), (size_t)count};
    copy_out(contents.bytes, source, contents.length);
    return sigil_file_bytes_list(byte_ops, &contents);
}

void sigil_shared_write_bytes(const sigil_shared_buffer *buffer, int64_t offset, const sigil_list *data) {
    copy_in(at(buffer, offset, (int64_t)data->length), data->data, (size_t)data->length);
}

/* Atomics. Unsigned arithmetic wraps, and the bits are those of the signed values. */

#define SHARED_ATOMICS(suffix, type, bits)                                                                          \
    type sigil_shared_atomic_load_##suffix(const sigil_shared_buffer *buffer, int64_t offset) {                      \
        return (type)__atomic_load_n((bits *)aligned_at(buffer, offset, sizeof(bits)), __ATOMIC_SEQ_CST);            \
    }                                                                                                                \
    void sigil_shared_atomic_store_##suffix(const sigil_shared_buffer *buffer, int64_t offset, type value) {         \
        __atomic_store_n((bits *)aligned_at(buffer, offset, sizeof(bits)), (bits)value, __ATOMIC_SEQ_CST);           \
    }                                                                                                                \
    type sigil_shared_atomic_add_##suffix(const sigil_shared_buffer *buffer, int64_t offset, type delta) {           \
        return (type)__atomic_fetch_add((bits *)aligned_at(buffer, offset, sizeof(bits)), (bits)delta,               \
                                        __ATOMIC_SEQ_CST);                                                           \
    }                                                                                                                \
    type sigil_shared_compare_exchange_##suffix(const sigil_shared_buffer *buffer, int64_t offset, type expected,    \
                                                type desired) {                                                      \
        bits found = (bits)expected;                                                                                 \
        __atomic_compare_exchange_n((bits *)aligned_at(buffer, offset, sizeof(bits)), &found, (bits)desired, 0,      \
                                    __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);                                             \
        return (type)found;                                                                                          \
    }

SHARED_ATOMICS(i32, int32_t, uint32_t)
SHARED_ATOMICS(i64, int64_t, uint64_t)
