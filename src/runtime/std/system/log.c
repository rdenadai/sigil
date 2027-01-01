#include "../results.h"

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <strings.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* The settings and the lines of std.system.log. They are here and not in the module, because each worker has modules of
 * its own, and all of them write to one log. */

/* In the order of the enums of src/std/system/log.sl */
static const char *const LEVELS[] = {"debug", "info", "warn", "error"};
static const char *const FORMATS[] = {"text", "json"};
enum { INFO = 1, TEXT = 0, UNKNOWN = -1 };

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static atomic_int lowest = UNKNOWN; /* until the first use, which reads the environment */
static atomic_int form = UNKNOWN;
/* `lock` guards the rest. */
static char *path; /* NULL for the standard error output */
static int file = -1;
static uint8_t is_cut;  /* the last line has no end, as the disk was full */
static uint8_t is_told; /* the program knows that the file cannot be opened */

/* The place of the value of a variable among the names, or `other` */
static int chosen(const char *variable, const char *const *names, int count, int other) {
    const char *value = getenv(variable);
    for (int at = 0; value != NULL && at < count; ++at) {
        if (strcasecmp(value, names[at]) == 0) return at;
    }
    return other;
}

static void choose(int level, int format) {
    atomic_store(&form, chosen("LOG_FORMAT", FORMATS, 2, format));
    atomic_store(&lowest, chosen("LOG_LEVEL", LEVELS, 4, level));
}

static void begin(void) {
    if (atomic_load(&lowest) != UNKNOWN) return;
    pthread_mutex_lock(&lock);
    if (atomic_load(&lowest) == UNKNOWN) choose(INFO, TEXT);
    pthread_mutex_unlock(&lock);
}

void sigil_log_setup(int32_t level, int32_t format, const sigil_string *name) {
    size_t length = (size_t)sigil_string_byte_length(name);
    char *copy = length > 0 ? allocate(length + 1) : NULL;
    if (copy != NULL) memcpy(copy, sigil_string_bytes(name), length);
    pthread_mutex_lock(&lock);
    if (file >= 0) close(file);
    free(path);
    path = copy;
    file = -1;
    is_cut = 0;
    is_told = 0;
    choose(level, format);
    pthread_mutex_unlock(&lock);
}

int32_t sigil_log_lowest(void) {
    begin();
    return atomic_load(&lowest);
}

int32_t sigil_log_form(void) {
    begin();
    return atomic_load(&form);
}

/* 2026-12-25T10:00:00.123Z */
sigil_string *sigil_log_now(void) {
    struct timespec now;
    struct tm parts;
    char written[64];
    if (clock_gettime(CLOCK_REALTIME, &now) != 0 || gmtime_r(&now.tv_sec, &parts) == NULL) abort();
    size_t length = strftime(written, sizeof(written), "%Y-%m-%dT%H:%M:%S", &parts);
    snprintf(written + length, sizeof(written) - length, ".%03dZ", (int)(now.tv_nsec / 1000000));
    return text(written);
}

/* The descriptor for the next line. Another program can have moved the file away, and then a new one begins. */
static int target(void) {
    struct stat open_one, named;
    if (path == NULL || strcmp(path, "/dev/stderr") == 0) return STDERR_FILENO;
    /* The standard output is open already. A second opening of a redirected file writes at a place of its own, over
     * the text of print, and a socket cannot be opened by its name. */
    if (strcmp(path, "/dev/stdout") == 0) {
        fflush(stdout); /* the text of print from before this line comes first */
        return STDOUT_FILENO;
    }
    if (file >= 0 && fstat(file, &open_one) == 0 && stat(path, &named) == 0 && open_one.st_dev == named.st_dev &&
        open_one.st_ino == named.st_ino) {
        return file;
    }
    /* A pipe that nobody reads must not stop the program. */
    int found = open(path, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC | O_NOCTTY | O_NONBLOCK, 0666);
    if (found < 0) {
        if (file >= 0) return file;
        /* A wrong path must not lose every line without a word. */
        if (!is_told) dprintf(STDERR_FILENO, "cannot open the log file '%s': %s\n", path, strerror(errno));
        is_told = 1;
        return STDERR_FILENO;
    }
    if (file >= 0) close(file);
    is_cut = 0;
    return file = found;
}

/* Whether everything is written */
static int put(int descriptor, const uint8_t *bytes, size_t size) {
    while (size > 0) {
        ssize_t written = write(descriptor, bytes, size);
        if (written < 0 && errno == EINTR) continue;
        if (written <= 0) return 0;
        bytes += written;
        size -= (size_t)written;
        is_cut = 1;
    }
    is_cut = 0;
    return 1;
}

/* Write a line with its end, or drop it. */
void sigil_log_write(const sigil_string *line) {
    sigset_t broken, before, waiting;
    sigemptyset(&broken);
    sigaddset(&broken, SIGPIPE);
    pthread_mutex_lock(&lock);
    /* A pipe that nobody reads any more would end the program with a signal. */
    pthread_sigmask(SIG_BLOCK, &broken, &before);
    sigpending(&waiting);
    int had_one = sigismember(&waiting, SIGPIPE);
    int descriptor = target();
    /* The rest of a line that did not fit is no part of this one. */
    int written = !is_cut || put(descriptor, (const uint8_t *)"\n", 1);
    if (written) written = put(descriptor, sigil_string_bytes(line), (size_t)sigil_string_byte_length(line));
    if (!written && errno == EPIPE && !had_one) {
        int taken;
        sigpending(&waiting);
        if (sigismember(&waiting, SIGPIPE)) sigwait(&broken, &taken);
    }
    pthread_sigmask(SIG_SETMASK, &before, NULL);
    pthread_mutex_unlock(&lock);
}
