#include "../../containers_internal.h"

#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* The clocks of std.chrono.time, in nanoseconds. An int64 holds them until the year 2262. */

static int64_t read_clock(clockid_t clock) {
    struct timespec now;
    if (clock_gettime(clock, &now) != 0) abort();
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

int64_t sigil_clock_monotonic(void) {
    return read_clock(CLOCK_MONOTONIC);
}

int64_t sigil_clock_system(void) {
    return read_clock(CLOCK_REALTIME);
}

/* The content of a file with the rules of a time zone, or an empty list. Files of zones have some kilobytes, so this
 * waits no longer than the C library does for its own zone. */
sigil_list *sigil_clock_zone_file(const sigil_string *path, const sigil_type_ops *byte_ops) {
    enum { LARGEST = 1 << 20 };
    uint8_t *bytes = NULL;
    size_t length = 0;
    char *name = malloc((size_t)path->byte_length + 1);
    if (name == NULL) sigil_abort_oom();
    if (path->byte_length > 0) memcpy(name, path->bytes, (size_t)path->byte_length);
    name[path->byte_length] = '\0';
    int file = open(name, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    free(name);
    struct stat facts;
    if (file >= 0 && fstat(file, &facts) == 0 && S_ISREG(facts.st_mode) && facts.st_size > 0 &&
        facts.st_size <= LARGEST) {
        bytes = malloc((size_t)facts.st_size);
        if (bytes == NULL) sigil_abort_oom();
        ssize_t count = 1;
        while (count > 0 && length < (size_t)facts.st_size) {
            count = read(file, bytes + length, (size_t)facts.st_size - length);
            if (count > 0) length += (size_t)count;
            if (count < 0 && errno == EINTR) count = 1;
        }
    }
    if (file >= 0) close(file);
    sigil_list *content = sigil_list_new(byte_ops, bytes, length);
    if (content == NULL) sigil_abort_oom();
    free(bytes);
    return content;
}
