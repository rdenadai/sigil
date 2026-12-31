/* The objects that a test leaves behind: they refer to each other, and nothing else refers to them.

   Only a build for tests registers its objects. A test that passed asks here before it ends. Which references an
   object holds is what it gives back when its fields are released, so the search releases the fields of every living
   object. It does so in a copy of the process, because it destroys them. An object that gives back less than
   its count has another owner, such as a variable of a module or a waiting Task; this one and all that it leads to
   are in use. The rest is unreachable. Anything the search does not understand counts as an owner. */

#include "../portability.h"
#include "../runtime_internal.h"

typedef struct {
    void *object;
    const char *class_name;
    uint64_t owners; /* the references that the search has not found yet */
    uint8_t in_use;
} living_object;

/* Open addressing; empty where `object` is NULL.

   The leak checker of `sigil test --sanitize` reaches every object from this table. So only the search speaks about
   objects of classes, with their names, and a cycle that a test allows is no leak. */
static SIGIL_THREAD_LOCAL living_object *living;
static SIGIL_THREAD_LOCAL size_t living_capacity;
static SIGIL_THREAD_LOCAL size_t living_count;
static SIGIL_THREAD_LOCAL uint8_t cycles_allowed;

static size_t wanted_slot(const void *object) {
    /* The low bits of an address are always zero. */
    uint64_t mixed = (uint64_t)((uintptr_t)object >> 4) * UINT64_C(0x9E3779B97F4A7C15);
    return (size_t)(mixed >> 32) & (living_capacity - 1);
}

/* The slot of the object, or the empty one where it belongs. */
static size_t slot_of(const void *object) {
    size_t slot = wanted_slot(object);
    while (living[slot].object != NULL && living[slot].object != object) slot = (slot + 1) & (living_capacity - 1);
    return slot;
}

static void grow(void) {
    living_object *old = living;
    size_t old_capacity = living_capacity;
    living_capacity = old_capacity == 0 ? 64 : old_capacity * 2;
    living = calloc(living_capacity, sizeof(*living));
    if (living == NULL) sigil_abort_oom();
    for (size_t index = 0; index < old_capacity; ++index) {
        if (old[index].object != NULL) living[slot_of(old[index].object)] = old[index];
    }
    free(old);
}

void sigil_test_object_begins(void *object, const char *class_name) {
    if (sigil_in_worker()) return;
    if (2 * (living_count + 1) > living_capacity) grow();
    living[slot_of(object)] = (living_object){.object = object, .class_name = class_name};
    ++living_count;
}

void sigil_test_object_ends(void *object) {
    if (sigil_release_tracer != NULL || living_count == 0) return;
    size_t hole = slot_of(object);
    if (living[hole].object == NULL) return;
    --living_count;
    /* Move back what the hole would hide from a search that starts at its wanted slot. */
    size_t mask = living_capacity - 1;
    for (size_t slot = (hole + 1) & mask; living[slot].object != NULL; slot = (slot + 1) & mask) {
        if (((slot - wanted_slot(living[slot].object)) & mask) >= ((slot - hole) & mask)) {
            living[hole] = living[slot];
            hole = slot;
        }
    }
    living[hole].object = NULL;
}

void sigil_test_allow_cycles(void) {
    cycles_allowed = 1;
}

#ifdef _WIN32

void sigil_test_finish(void) {
    sigil_test_scope_finish();
}

#else

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

enum { NONE_FOUND = 0, FAILED = 1, FOUND = 3, MOST_SECONDS = 5 };

typedef struct {
    size_t from;
    size_t to;
} reference;

static struct {
    reference *items;
    size_t count;
    size_t capacity;
} references;

static size_t traced; /* the slot of the object whose fields are released */

/* Called when the count of an object reaches zero while `traced` loses its fields. */
static uint8_t trace_release(void *object) {
    size_t slot = slot_of(object);
    /* A box of a value, which has no identity: it is destroyed, and what it holds belongs to `traced`. */
    if (living[slot].object == NULL) return 0;
    *(uint64_t *)object = 1;
    if (references.count == references.capacity) {
        references.capacity = references.capacity == 0 ? 256 : references.capacity * 2;
        references.items = realloc(references.items, references.capacity * sizeof(*references.items));
        if (references.items == NULL) sigil_abort_oom();
    }
    references.items[references.count++] = (reference){traced, slot};
    --living[slot].owners;
    return 1;
}

static void release_fields(void *ignored) {
    (void)ignored;
    void *object = living[traced].object;
    void *const *vtable = ((void *const **)object)[1];
    ((void (*)(void *))vtable[0])(object);
}

/* Release the fields inside the release of another object, so that the objects they hold reach the tracer. */
static void trace_fields(size_t slot) {
    static void *vtable[] = {(void *)release_fields};
    struct {
        uint64_t count;
        void **vtable;
    } *outer = malloc(sizeof(*outer));
    if (outer == NULL) sigil_abort_oom();
    outer->count = 1;
    outer->vtable = vtable;
    traced = slot;
    sigil_class_release(outer);
}

static int by_source(const void *left, const void *right) {
    size_t a = ((const reference *)left)->from, b = ((const reference *)right)->from;
    return (a > b) - (a < b);
}

static size_t first_reference(size_t from) {
    size_t low = 0, high = references.count;
    while (low < high) {
        size_t middle = low + (high - low) / 2;
        if (references.items[middle].from < from) {
            low = middle + 1;
        } else {
            high = middle;
        }
    }
    return low;
}

static void mark_used(void) {
    if (references.count != 0) qsort(references.items, references.count, sizeof(*references.items), by_source);
    size_t *pending = malloc(living_count * sizeof(*pending));
    if (pending == NULL) sigil_abort_oom();
    size_t count = 0;
    for (size_t slot = 0; slot < living_capacity; ++slot) {
        if (living[slot].object == NULL || living[slot].owners == 0) continue;
        living[slot].in_use = 1;
        pending[count++] = slot;
    }
    while (count != 0) {
        size_t from = pending[--count];
        for (size_t index = first_reference(from); index < references.count; ++index) {
            if (references.items[index].from != from) break;
            size_t to = references.items[index].to;
            if (living[to].in_use) continue;
            living[to].in_use = 1;
            pending[count++] = to;
        }
    }
    free(pending);
}

static int by_class(const void *left, const void *right) {
    return strcmp(*(const char *const *)left, *(const char *const *)right);
}

/* Name the classes of the unreachable objects, or return 0 when there are none. */
static int report_unreachable(int output) {
    const char **names = malloc(living_count * sizeof(*names));
    if (names == NULL) sigil_abort_oom();
    size_t count = 0;
    for (size_t slot = 0; slot < living_capacity; ++slot) {
        if (living[slot].object != NULL && !living[slot].in_use) names[count++] = living[slot].class_name;
    }
    if (count == 0) return 0;
    qsort(names, count, sizeof(*names), by_class);
    dprintf(output, "%zu %s left that nothing can reach:", count, count == 1 ? "object is" : "objects are");
    for (size_t index = 0, end; index < count; index = end) {
        for (end = index + 1; end < count && strcmp(names[end], names[index]) == 0;) ++end;
        dprintf(output, "%s %zu %s", index == 0 ? "" : ",", end - index, names[index]);
    }
    dprintf(output, "\nhelp: objects that refer to each other are never freed; "
                    "use `Weak` of std.language.weak for one direction, or call `allow_cycles()` of std.language.testing\n");
    return 1;
}

/* Put /dev/null in the place of every open file, and return the only way out: a new number for stderr. */
static int close_files(void) {
    int output = dup(STDERR_FILENO), nothing = open("/dev/null", O_RDWR | O_CLOEXEC);
    DIR *open_files = opendir("/dev/fd");
    if (output < 0 || nothing < 0 || open_files == NULL) _exit(FAILED);
    for (struct dirent *entry; (entry = readdir(open_files)) != NULL;) {
        int file = atoi(entry->d_name);
        if (entry->d_name[0] == '.' || file == output || file == nothing || file == dirfd(open_files)) continue;
        if (dup2(nothing, file) < 0) _exit(FAILED);
    }
    return output;
}

static SIGIL_NORETURN void search(void) {
    signal(SIGALRM, SIG_DFL);
    sigset_t alarms;
    sigemptyset(&alarms);
    sigaddset(&alarms, SIGALRM);
    sigprocmask(SIG_UNBLOCK, &alarms, NULL);
    alarm(MOST_SECONDS);
    int output = close_files();
    sigil_release_tracer = trace_release;
    for (size_t slot = 0; slot < living_capacity; ++slot) {
        if (living[slot].object == NULL) continue;
        uint64_t *header = living[slot].object;
        living[slot].owners = *header & (SIGIL_CLASS_WATCHED - 1);
        *header = 1;
    }
    for (size_t slot = 0; slot < living_capacity; ++slot) {
        if (living[slot].object != NULL) trace_fields(slot);
    }
    mark_used();
    _exit(report_unreachable(output) ? FOUND : NONE_FOUND);
}

/* Silence would look like a test without cycles. The runner shows this line also for a test that passes. */
static void give_up(int status) {
    char reason[64] = "it failed";
    if (WIFSIGNALED(status) && WTERMSIG(status) == SIGALRM) {
        snprintf(reason, sizeof(reason), "it took more than %d seconds", MOST_SECONDS);
    } else if (WIFSIGNALED(status)) {
        snprintf(reason, sizeof(reason), "signal %d ended it", WTERMSIG(status));
    }
    fprintf(stderr, "note: the search for objects that nothing can reach gave up: %s\n", reason);
}

/* In scopes.c. */
void sigil_test_scope_finish(void);

/* The test, or a case of it, passed. End the program with a report when it left unreachable objects behind. */
void sigil_test_finish(void) {
    sigil_test_scope_finish();
    static uint8_t gave_up;
    uint8_t allowed = cycles_allowed;
    cycles_allowed = 0;
    if (allowed && living_count == 0) {
        free(living);
        living = NULL;
        living_capacity = 0;
        return;
    }
    if (allowed) {
        /* What this case left stays, and a search after a later case would find it. An object that is not registered
           counts as an owner. The old table stays too, so the leak checker still reaches these objects. */
        static struct allowed_objects {
            living_object *objects;
            struct allowed_objects *before;
        } *volatile kept; /* nothing else reads it, so the compiler would leave it out */
        struct allowed_objects *newest = malloc(sizeof(*newest));
        if (newest == NULL) sigil_abort_oom();
        *newest = (struct allowed_objects){living, kept};
        kept = newest;
        living = NULL;
        living_capacity = living_count = 0;
        return;
    }
    /* What stopped the search in one case would do so in the next, and take the time of the test. */
    if (gave_up || living_count == 0) return;
    pid_t child = fork();
    if (child == 0) search();
    int status = FAILED << 8;
    while (child > 0 && waitpid(child, &status, 0) < 0 && errno == EINTR) continue;
    if (WIFEXITED(status) && WEXITSTATUS(status) == FOUND) exit(1);
    if (WIFEXITED(status) && WEXITSTATUS(status) == NONE_FOUND) return;
    gave_up = 1;
    give_up(status);
}

#endif
