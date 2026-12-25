#define _GNU_SOURCE
#include "../results.h"

#include <errno.h>
#include <sys/random.h>

/* The natives of std.numbers.random and std.formats.uuid that ask the system. getrandom answers from memory, once the
   system has started. */

/* Result[list[byte], RandomError] */
typedef struct {
    uint8_t ok;
    sigil_list *bytes;
    std_error error;
} bytes_result;

/* 0, or the errno of the call. A signal can end a request of more than 256 bytes early. */
static int fill(uint8_t *bytes, size_t size) {
    while (size > 0) {
        ssize_t written = getrandom(bytes, size, 0);
        if (written >= 0) {
            bytes += written;
            size -= (size_t)written;
        } else if (errno != EINTR) {
            return errno;
        }
    }
    return 0;
}

/* 64 random bits. The program ends without them, as `user` has no answer then. */
static int64_t bits_for(const char *user) {
    int64_t bits;
    int failure = fill((uint8_t *)&bits, sizeof(bits));
    if (failure != 0) {
        fprintf(stderr, "Runtime error: %s: %s\n", user, strerror(failure));
        exit(1);
    }
    return bits;
}

int64_t sigil_entropy_seed(void) {
    return bits_for("random.from_system");
}

int64_t sigil_entropy_uuid(void) {
    return bits_for("uuid");
}

void sigil_entropy_bytes(int64_t count, const sigil_type_ops *byte_ops, bytes_result *result) {
    *result = (bytes_result){0};
    if (count < 0) {
        result->error = new_error(because(RANDOM_INVALID_ARGUMENT), text("secure_bytes: count must not be negative"));
        return;
    }
    uint8_t *bytes = malloc(count == 0 ? 1 : (size_t)count);
    if (bytes == NULL) sigil_abort_oom();
    int failure = fill(bytes, (size_t)count);
    if (failure == 0) {
        result->bytes = sigil_list_new(byte_ops, bytes, (uint64_t)count);
        if (result->bytes == NULL) sigil_abort_oom();
        result->ok = 1;
    } else {
        result->error = new_error(because(RANDOM_UNAVAILABLE), text(strerror(failure)));
    }
    free(bytes);
}
