/* The resource scopes of a test binary (SEP-123, SEP-122). A failed assertion does not unwind: the releases of the
 * live scopes run from the failing call, in reverse order, while every frame below it is still alive. Then the
 * process stops as it does without them. What happened goes to the file that the runner names, not to stderr. */
#include "../fiber/fiber.h"
#include "../runtime_internal.h"

#include <inttypes.h>
#include <setjmp.h>
#include <stdarg.h>

typedef void (*sigil_test_runner)(void *target, void *environment);

/* The providers that a failed assertion can be inside, innermost last. Deeper ones keep the last name. */
enum { NAMES = 32, NAME_SIZE = 96 };

typedef struct {
    char items[NAMES][NAME_SIZE];
    int count;
} provider_names;

static void push_name(provider_names *names, const char *name) {
    if (names->count < NAMES) snprintf(names->items[names->count], NAME_SIZE, "%s", name);
    ++names->count;
}

static const char *top_name(const provider_names *names) {
    if (names->count == 0) return "";
    return names->items[(names->count < NAMES ? names->count : NAMES) - 1];
}

static void pop_name(provider_names *names) {
    if (names->count > 0) --names->count;
}

typedef struct {
    int64_t id;
    sigil_test_runner run;
    void *target;
    void *environment;
    sigil_fiber *fiber;
    char provider[NAME_SIZE];
} held_scope;

/* A `try` with a `finally` that a test is inside. A failed assertion does not unwind, so it jumps here to run the
 * block, and the block comes back to go on. */
typedef struct {
    jmp_buf frame; /* first: the compiled code gets its address */
    sigil_fiber *fiber;
    int64_t order; /* counted with the scopes */
} held_finally;

/* What one Task is inside. A Task starts with what its parent is inside. */
typedef struct {
    provider_names setting;  /* in their setup */
    provider_names released; /* in their release */
} task_context;

static _Thread_local struct {
    held_scope *items;
    size_t count;
    size_t capacity;
    int64_t next;
    held_finally **finals;
    size_t final_count;
    size_t final_capacity;
    int releasing; /* the releases that run, of all Tasks */
    int body;
    int injected; /* a case of a test with injected parameters runs */
    int failed;
    int draining; /* the Tasks of a failed test end */
} scopes;

/* Set by a test binary that has async tests. With `ending`, the failed Task ends for those that wait for it. */
static void (*drain_tasks)(void (*report)(void), uint8_t ending);

static task_context *context(void) {
    void **slot = sigil_test_slot != NULL ? sigil_test_slot : &sigil_test_root;
    if (*slot == NULL) {
        *slot = calloc(1, sizeof(task_context));
        if (*slot == NULL) sigil_abort_oom();
    }
    return *slot;
}

static void *clone_context(const void *parent) {
    if (parent == NULL) return NULL;
    task_context *copy = malloc(sizeof(*copy));
    if (copy == NULL) sigil_abort_oom();
    *copy = *(const task_context *)parent;
    return copy;
}

static void record(const char *format, ...) {
    const char *path = getenv("SIGIL_TEST_RECORD");
    if (path == NULL || !scopes.injected) return;
    FILE *file = fopen(path, "a");
    if (file == NULL) return;
    va_list arguments;
    va_start(arguments, format);
    vfprintf(file, format, arguments);
    va_end(arguments);
    fclose(file);
}

/* One field of a record: bounded, and without the separators. */
static const char *field(char *buffer, size_t size, const char *text, size_t length) {
    size_t used = length < size - 1 ? length : size - 1;
    for (size_t index = 0; index < used; ++index) {
        char byte = text[index];
        buffer[index] = byte == '\t' || byte == '\n' || byte == '\r' ? ' ' : byte;
    }
    buffer[used] = '\0';
    return buffer;
}

static const char *phase(void) {
    if (context()->released.count > 0) return "release";
    return scopes.draining ? "cleanup" : scopes.body ? "body" : "setup";
}

static void failure(const char *kind, const char *at, const char *provider, const char *type, const char *message) {
    record("failure\t%s\t%s\t%s\t%s\t%s\t%s\n", scopes.failed ? "secondary" : "primary", kind, at, provider, type,
           message);
    scopes.failed = 1;
}

static void on_stuck_tasks(void) {
    const char *message = "cleanup did not complete: a Task of the test cannot end";
    sigil_report("secondary error: %s", message);
    failure("cleanup", "cleanup", "", "", message);
}

static void release_at(size_t index) {
    held_scope scope = scopes.items[index];
    memmove(&scopes.items[index], &scopes.items[index + 1], (scopes.count - index - 1) * sizeof(*scopes.items));
    --scopes.count;
    ++scopes.releasing;
    push_name(&context()->released, scope.provider);
    scope.run(scope.target, scope.environment);
    pop_name(&context()->released);
    --scopes.releasing;
}

static void forget_finally(size_t index) {
    memmove(&scopes.finals[index], &scopes.finals[index + 1],
            (scopes.final_count - index - 1) * sizeof(*scopes.finals));
    --scopes.final_count;
}

/* A Task that unwinds releases its own scopes. A release that it could not finish stops the case, as one that
 * `sigil_test_scope_release_task` runs does. The scope may have called itself closed, so the file opens again. */
static void on_cut_release(void) {
    record("open\n");
    sigil_report("cleanup did not complete: the release waits for a Task of the test");
    fflush(NULL);
    sigil_stop(SIGIL_ABORT);
}

/* What is left after a failed assertion: the `finally` blocks of the failing call with the releases of what it
 * entered inside them and its other releases, then the Tasks that wait for it, then the releases that are left. A jump cannot leave a fiber, so
 * the blocks around a generator that fails do not run. */
static SIGIL_NORETURN void unwind(void) {
    sigil_fiber *fiber = sigil_fiber_current();
    for (size_t index = scopes.final_count; index > 0; --index) {
        held_finally *entry = scopes.finals[index - 1];
        if (entry->fiber != fiber) continue;
        while (scopes.count > 0 && scopes.items[scopes.count - 1].id > entry->order &&
               scopes.items[scopes.count - 1].fiber == fiber) {
            release_at(scopes.count - 1);
        }
        forget_finally(index - 1);
        _longjmp(entry->frame, 1); /* the entry is not freed: the process stops */
    }
    for (size_t index = scopes.count; index > 0; --index) {
        if (index <= scopes.count && scopes.items[index - 1].fiber == fiber) release_at(index - 1);
    }
    if (drain_tasks != NULL && !sigil_in_worker()) {
        scopes.draining = 1;
        drain_tasks(on_cut_release, 1);
        scopes.draining = 0;
    }
    /* A release that fails an assertion comes back here, which releases the rest. */
    while (scopes.count > 0) release_at(scopes.count - 1);
    record("closed\n");
    fflush(NULL);
    sigil_stop(SIGIL_ABORT);
}

static void on_assertion(const char *message) {
    char text[400];
    const char *shown = message == NULL ? "condition is false" : message;
    task_context *inside = context();
    const char *provider = inside->released.count > 0 ? top_name(&inside->released)
                           : scopes.body              ? ""
                                                      : top_name(&inside->setting);
    failure("assertion", phase(), provider, "", field(text, sizeof(text), shown, strlen(shown)));
    /* The Tasks end before the releases of what they use. A worker is no test of its own. */
    if (drain_tasks != NULL && !sigil_in_worker()) {
        scopes.draining = 1;
        drain_tasks(on_stuck_tasks, 0);
        scopes.draining = 0;
    }
    unwind();
}

static void on_secondary(const char *message, int length) {
    char text[400];
    record("failure\tsecondary\tcleanup\t%s\t%s\t\t%s\n", phase(),
           top_name(&context()->released),
           field(text, sizeof(text), message, (size_t)length));
}

static void watch(void) {
    sigil_test_context_clone = clone_context;
    sigil_test_context_free = free;
    sigil_assert_hook = on_assertion;
    sigil_secondary_hook = on_secondary;
}

void sigil_test_scope_watch_tasks(void (*drain)(void (*report)(void), uint8_t ending)) {
    watch();
    drain_tasks = drain;
}

int64_t sigil_test_scope_hold_with(sigil_test_runner run, void *target, void *environment) {
    watch();
    if (scopes.count == scopes.capacity) {
        size_t capacity = scopes.capacity == 0 ? 8 : scopes.capacity * 2;
        held_scope *grown = realloc(scopes.items, capacity * sizeof(*grown));
        if (grown == NULL) sigil_abort_oom();
        scopes.items = grown;
        scopes.capacity = capacity;
    }
    if (scopes.count == 0) record("open\n");
    held_scope *held = &scopes.items[scopes.count++];
    *held = (held_scope){.id = ++scopes.next, .run = run, .target = target, .environment = environment,
                         .fiber = sigil_fiber_current()};
    snprintf(held->provider, NAME_SIZE, "%s", top_name(&context()->setting));
    pop_name(&context()->setting);
    return scopes.next;
}

/* The scope releases now. Scopes of different Tasks do not end in the order in which they began. */
void sigil_test_scope_drop(int64_t id) {
    for (size_t index = scopes.count; index > 0; --index) {
        if (scopes.items[index - 1].id != id) continue;
        push_name(&context()->released, scopes.items[index - 1].provider);
        memmove(&scopes.items[index - 1], &scopes.items[index], (scopes.count - index) * sizeof(*scopes.items));
        --scopes.count;
        break;
    }
    if (scopes.count == 0) {
        free(scopes.items);
        scopes.items = NULL;
        scopes.capacity = 0;
    }
    ++scopes.releasing;
}

void sigil_test_scope_released(void) {
    if (scopes.releasing > 0) --scopes.releasing;
    pop_name(&context()->released);
    if (scopes.count == 0 && scopes.releasing == 0) record("closed\n");
}

void sigil_test_scope_enter(const sigil_string *name) {
    char provider[NAME_SIZE];
    field(provider, sizeof(provider), (const char *)sigil_string_bytes(name), (size_t)sigil_string_byte_length(name));
    push_name(&context()->setting, provider);
}

/* A setup that returned an error left its name behind: its caller removes it. */
int64_t sigil_test_scope_mark(void) {
    return context()->setting.count;
}

void sigil_test_scope_reset(int64_t mark) {
    context()->setting.count = (int)mark;
}

/* The setup of a provider that holds nothing has ended. */
void sigil_test_scope_leave(void) {
    pop_name(&context()->setting);
}

void *sigil_test_finally_enter(void) {
    watch();
    if (scopes.final_count == scopes.final_capacity) {
        size_t capacity = scopes.final_capacity == 0 ? 8 : scopes.final_capacity * 2;
        held_finally **grown = realloc(scopes.finals, capacity * sizeof(*grown));
        if (grown == NULL) sigil_abort_oom();
        scopes.finals = grown;
        scopes.final_capacity = capacity;
    }
    held_finally *entry = malloc(sizeof(*entry));
    if (entry == NULL) sigil_abort_oom();
    entry->fiber = sigil_fiber_current();
    entry->order = ++scopes.next;
    scopes.finals[scopes.final_count++] = entry;
    return entry->frame;
}

/* The `try` is left the usual way. */
void sigil_test_finally_leave(void *frame) {
    for (size_t index = scopes.final_count; index > 0; --index) {
        if ((void *)scopes.finals[index - 1] != frame) continue;
        free(scopes.finals[index - 1]);
        forget_finally(index - 1);
        break;
    }
    if (scopes.final_count == 0) {
        free(scopes.finals);
        scopes.finals = NULL;
        scopes.final_capacity = 0;
    }
}

/* The end of a `finally` block that a failed assertion jumped to. */
void sigil_test_finally_resume(void) {
    unwind();
}

void sigil_test_scope_release(void *target, void *environment) {
    ((void (*)(void *, void *, void *))target)(environment, NULL, NULL);
}

void sigil_test_scope_begin(void) {
    watch();
    scopes.releasing = 0;
    context()->setting.count = 0;
    context()->released.count = 0;
    scopes.body = 0;
    scopes.failed = 0;
    scopes.injected = 1;
    const char *path = getenv("SIGIL_TEST_RECORD");
    FILE *file = path == NULL ? NULL : fopen(path, "w");
    if (file != NULL) fclose(file);
}

void sigil_test_scope_body(void) {
    scopes.body = 1;
}

/* A provider of the test failed: skip what depends on it, release the rest, and fail the test at its end. */
void sigil_test_scope_fixture(const sigil_string *name, const sigil_string *type, int64_t entered, int64_t line) {
    char provider[160];
    char error[160];
    const char *at = entered != 0 ? "release" : "setup";
    field(provider, sizeof(provider), (const char *)sigil_string_bytes(name), (size_t)sigil_string_byte_length(name));
    field(error, sizeof(error), (const char *)sigil_string_bytes(type), (size_t)sigil_string_byte_length(type));
    char where[32];
    snprintf(where, sizeof(where), "line %" PRId64, line);
    sigil_report("%s: %s of '%s' at %s failed with %s", scopes.failed ? "secondary error" : "fixture failure", at,
                 provider, where, error);
    failure("fixture", at, provider, error, where);
}

/* The end of a case that did not stop: its scopes are released. */
void sigil_test_scope_finish(void) {
    if (!scopes.injected) return;
    record("closed\n");
    scopes.injected = 0;
    if (!scopes.failed) return;
    fflush(NULL);
    exit(1);
}
