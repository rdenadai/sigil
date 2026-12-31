#if defined(__GNUC__) && !defined(__clang__)
/* A program without --optimize has a runtime without optimizations, and these paths are short and called often. */
#pragma GCC optimize("O2", "no-strict-aliasing", "wrapv")
#endif
#include "containers_internal.h"
#include "runtime_internal.h"

#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>

#define SIGIL_CLASS_FROZEN (UINT64_C(1) << 63)
#define SIGIL_CLASS_FLAGS (SIGIL_CLASS_FROZEN | SIGIL_CLASS_WATCHED)

/* A thread takes this many ids at once: an atomic addition for each object costs more than the rest of its header. */
#define CLASS_ID_BLOCK 1024
static _Atomic uint64_t next_class_id = 1;
const uint8_t sigil_vtable_marker = 0;
const sigil_worker_hooks *sigil_workers;

SIGIL_THREAD_LOCAL uint8_t sigil_change_refused;
uint8_t (*sigil_release_tracer)(void *object);

static void print_place(const char *file, sigil_place place) {
    if (place != 0) fprintf(stderr, "  --> %s:%u:%u\n", file, (unsigned)(place >> 32), (unsigned)place);
}

static void report(const char *file, sigil_place place, const char *format, va_list arguments) {
    if (sigil_in_worker()) {
        char message[512];
        vsnprintf(message, sizeof(message), format, arguments);
        sigil_workers->report(message);
        return;
    }
    /* Keep the output printed before the failure: abort does not flush stdio. */
    fflush(stdout);
    vfprintf(stderr, format, arguments);
    fputc('\n', stderr);
    print_place(file, place);
    fflush(stderr);
}

void sigil_report(const char *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    report(NULL, 0, format, arguments);
    va_end(arguments);
}

void sigil_report_at(const char *file, sigil_place place, const char *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    report(file, place, format, arguments);
    va_end(arguments);
}

SIGIL_THREAD_LOCAL void *sigil_test_root;
SIGIL_THREAD_LOCAL void **sigil_test_slot;
void *(*sigil_test_context_clone)(const void *parent);
void (*sigil_test_context_free)(void *context);

void (*sigil_secondary_hook)(const char *message, int length);

/* A failure that lost to another one in a resource scope (SEP-123). Bounded, and runs no code of the program. */
void sigil_report_secondary(const sigil_string *message) {
    enum { LARGEST = 480 };
    int length = message->byte_length > LARGEST ? LARGEST : (int)message->byte_length;
    sigil_report("%.*s", length, (const char *)message->bytes);
    if (sigil_secondary_hook != NULL) sigil_secondary_hook((const char *)message->bytes, length);
}

/* Explain the trap that generated code runs next. The trap of a worker is an `invalid operation` for `join`. */
void sigil_trap_report(const char *reason, const char *file, sigil_place place) {
    if (sigil_in_worker()) return;
    if (sigil_change_refused) {
        print_place(file, place);
        fflush(stderr);
    } else {
        sigil_report_at(file, place, "Runtime error: %s", reason);
    }
}

/* An allocation of generated code failed. */
SIGIL_NORETURN void sigil_out_of_memory(void) {
    sigil_abort_oom();
}

void sigil_stop(int status) {
    if (sigil_workers != NULL) {
        if (sigil_workers->in_worker()) sigil_workers->trap();
        sigil_workers->leave();
    }
    if (status == SIGIL_ABORT) abort();
    if (status == SIGIL_TRAP) __builtin_trap();
    exit(status);
}

void *sigil_vtable_lookup(void *const *vtable, const char *name, uint64_t legacy_index) {
    if (vtable[1] != &sigil_vtable_marker) return vtable[legacy_index];
    for (size_t index = 3; vtable[index] != NULL; index += 2) {
        const char *candidate = (const char *)vtable[index];
        /* The caller and the table often share the same constant, which needs no comparison. */
        if (candidate == name || strcmp(candidate, name) == 0) return vtable[index + 1];
    }
    abort();
}

uint64_t sigil_class_field_offset(const void *object, uint64_t entry, uint64_t base_offset) {
    void *const *vtable = ((void *const *const *)object)[1];
    if (vtable[1] != &sigil_vtable_marker || vtable[2] == NULL) return base_offset;
    return ((const uint64_t *)vtable[2])[entry];
}

typedef struct sigil_snapshot_frame {
    const void *source;
    struct sigil_snapshot_frame *previous;
} sigil_snapshot_frame;

static SIGIL_THREAD_LOCAL sigil_snapshot_frame *active_snapshots;

void *sigil_snapshot_enter(const void *source) {
    for (sigil_snapshot_frame *frame = active_snapshots; frame != NULL; frame = frame->previous) {
        if (frame->source == source) {
            sigil_report("Cyclic class snapshot");
            sigil_stop(SIGIL_ABORT);
        }
    }
    sigil_snapshot_frame *frame = malloc(sizeof(*frame));
    if (frame == NULL) sigil_abort_oom();
    *frame = (sigil_snapshot_frame){source, active_snapshots};
    active_snapshots = frame;
    return frame;
}

void sigil_snapshot_leave(void *token) {
    if (token != active_snapshots) abort();
    sigil_snapshot_frame *frame = token;
    active_snapshots = frame->previous;
    free(frame);
}

uint64_t sigil_class_new_id(void) {
    static SIGIL_THREAD_LOCAL uint64_t next, end;
    if (next == end) {
        next = atomic_fetch_add_explicit(&next_class_id, CLASS_ID_BLOCK, memory_order_relaxed);
        end = next + CLASS_ID_BLOCK;
    }
    return next++;
}

uint64_t sigil_hash_string(const char *value) {
    uint64_t hash = 1469598103934665603ULL;
    if (value == NULL) return hash;
    while (*value != '\0') {
        hash ^= (uint8_t)*value++;
        hash *= 1099511628211ULL;
    }
    return hash;
}

/* Generated code has the same retain and release (src/codegen/class_counts.py). */
void sigil_class_retain(void *object) {
    if (object != NULL) {
        uint64_t header = ((uint64_t *)object)[0];
        uint64_t flags = header & SIGIL_CLASS_FLAGS;
        uint64_t count = header & ~SIGIL_CLASS_FLAGS;
        ((uint64_t *)object)[0] = flags | (count + 1);
    }
}

/* A flag in the count of a frozen object, or of one that a Weak refers to, so neither is ever held once. */
uint8_t sigil_object_held_once(const void *object) {
    return *(const uint64_t *)object == 1;
}

/* Objects that lost their last owner while another one was being destroyed. Each
 * waits here, linked through its count, so that a long chain does not recurse. */
static SIGIL_THREAD_LOCAL void *pending_objects;
static SIGIL_THREAD_LOCAL uint8_t destroying_object;

static void sigil_class_destroy(void *object) {
    void **vtable = ((void **)object)[1];
    if (vtable != NULL && vtable[0] != NULL) {
        ((void (*)(void *))vtable[0])(object);
    }
    free(object);
}

/* Release an object that has one owner. */
void sigil_class_release_last(void *object) {
    uint64_t header = ((uint64_t *)object)[0];
    ((uint64_t *)object)[0] = header & SIGIL_CLASS_FLAGS;
    /* Before the object waits or loses its fields: code that runs until then must not get it back. */
    if (header & SIGIL_CLASS_WATCHED) sigil_weak_clear(object);
    if (destroying_object) {
        if (sigil_release_tracer != NULL && sigil_release_tracer(object)) return;
        *(void **)object = pending_objects;
        pending_objects = object;
        return;
    }
    destroying_object = 1;
    sigil_class_destroy(object);
    while (pending_objects != NULL) {
        void *next = pending_objects;
        pending_objects = *(void **)next;
        sigil_class_destroy(next);
    }
    destroying_object = 0;
}

void sigil_class_release(void *object) {
    if (object == NULL) return;
    uint64_t *header = object;
    if ((*header & ~SIGIL_CLASS_FLAGS) == 1) sigil_class_release_last(object);
    else --*header;
}

sigil_release_state sigil_class_release_suspend(void) {
    sigil_release_state state = {pending_objects, destroying_object};
    pending_objects = NULL;
    destroying_object = 0;
    return state;
}

void sigil_class_release_restore(sigil_release_state state) {
    pending_objects = state.pending;
    destroying_object = state.destroying;
}

void sigil_class_refuse_frozen(const char *file, sigil_place place) {
    sigil_report_at(file, place, "cannot change a frozen object");
    sigil_stop(1);
}

void sigil_protocol_retain(void *object, void *witness) {
    (void)witness;
    sigil_class_retain(object);
}

void sigil_protocol_release(void *object, void *witness) {
    (void)witness;
    sigil_class_release(object);
}

typedef void (*sigil_closure_destructor)(void *environment);

/* An environment of a closure is small and often of the same few sizes: one per captured variable or so. The free
 * lists keep the blocks of the sizes that closures use, so that a closure that is dropped and made again does not go
 * to malloc and back. A sanitized build keeps malloc, whose rules the sanitizer has to see. */
#if defined(__SANITIZE_ADDRESS__) || defined(__SANITIZE_THREAD__) || defined(__SANITIZE_LEAK__)
#define SIGIL_CLOSURE_POOL_OFF 1
#elif defined(__has_feature)
#if __has_feature(address_sanitizer) || __has_feature(thread_sanitizer) || __has_feature(memory_sanitizer)
#define SIGIL_CLOSURE_POOL_OFF 1
#endif
#endif

#define SIGIL_CLOSURE_POOL_CLASSES 31
#define SIGIL_CLOSURE_POOL_KEEP 64
#define SIGIL_CLOSURE_UNIT 8
/* The top bits of the reference word keep the size class, so the header stays at two words. */
#define SIGIL_CLOSURE_CLASS_SHIFT 59
#define SIGIL_CLOSURE_REFERENCE_MASK ((UINT64_C(1) << SIGIL_CLOSURE_CLASS_SHIFT) - 1)

typedef struct {
    uint64_t references; /* the count in the low bits, the size class above it */
    sigil_closure_destructor destructor;
} sigil_closure_header;

#ifndef SIGIL_CLOSURE_POOL_OFF
static SIGIL_THREAD_LOCAL void *closure_pool[SIGIL_CLOSURE_POOL_CLASSES + 1];
static SIGIL_THREAD_LOCAL uint32_t closure_pool_count[SIGIL_CLOSURE_POOL_CLASSES + 1];
#endif

void *sigil_closure_alloc(uint64_t payload_size, sigil_closure_destructor destructor) {
    if (payload_size > SIZE_MAX - sizeof(sigil_closure_header)) {
        sigil_abort_oom();
    }
    uint64_t total = sizeof(sigil_closure_header) + payload_size;
    if (total > SIZE_MAX - (SIGIL_CLOSURE_UNIT - 1)) {
        sigil_abort_oom();
    }
    uint64_t rounded = (total + (SIGIL_CLOSURE_UNIT - 1)) & ~(uint64_t)(SIGIL_CLOSURE_UNIT - 1);
#ifndef SIGIL_CLOSURE_POOL_OFF
    uint64_t pool_class = rounded / SIGIL_CLOSURE_UNIT;
#endif
    sigil_closure_header *header = NULL;
#ifndef SIGIL_CLOSURE_POOL_OFF
    if (pool_class <= SIGIL_CLOSURE_POOL_CLASSES && closure_pool[pool_class] != NULL) {
        header = closure_pool[pool_class];
        closure_pool[pool_class] = *(void **)header;
        --closure_pool_count[pool_class];
    }
#endif
    if (header == NULL) {
        header = malloc((size_t)rounded);
        if (header == NULL) {
            sigil_abort_oom();
        }
    }
#ifndef SIGIL_CLOSURE_POOL_OFF
    header->references = (pool_class <= SIGIL_CLOSURE_POOL_CLASSES ? pool_class << SIGIL_CLOSURE_CLASS_SHIFT : 0) | 1;
#else
    header->references = 1;
#endif
    header->destructor = destructor;
    return (char *)header + sizeof(sigil_closure_header);
}

static sigil_closure_header *sigil_closure_header_for(void *environment) {
    return (sigil_closure_header *)((char *)environment - sizeof(sigil_closure_header));
}

void sigil_closure_retain(void *environment) {
    if (environment != NULL) {
        ++sigil_closure_header_for(environment)->references;
    }
}

void sigil_closure_release(void *environment) {
    if (environment != NULL) {
        sigil_closure_header *header = sigil_closure_header_for(environment);
        uint64_t word = header->references;
        uint64_t count = word & SIGIL_CLOSURE_REFERENCE_MASK;
        if (count == 1) {
            uint64_t pool_class = word >> SIGIL_CLOSURE_CLASS_SHIFT;
            if (header->destructor != NULL) {
                header->destructor(environment);
            }
#ifndef SIGIL_CLOSURE_POOL_OFF
            if (pool_class != 0 && pool_class <= SIGIL_CLOSURE_POOL_CLASSES &&
                closure_pool_count[pool_class] < SIGIL_CLOSURE_POOL_KEEP) {
                *(void **)header = closure_pool[pool_class];
                closure_pool[pool_class] = header;
                ++closure_pool_count[pool_class];
                return;
            }
#endif
            (void)pool_class;
            free(header);
        } else {
            header->references = (word & ~SIGIL_CLOSURE_REFERENCE_MASK) | (count - 1);
        }
    }
}

void sigil_runtime_error(const char *operation, int64_t index, uint64_t length, int problem, const char *file,
                         sigil_place place) {
    if (problem == SIGIL_BAD_NUMBER) {
        /* `length` is the largest number that the operation takes. */
        if (length < INT64_MAX) {
            sigil_report_at(file, place, "Runtime error: %s: %lld is not from 0 to %llu", operation, (long long)index,
                            (unsigned long long)length);
        } else {
            sigil_report_at(file, place, "Runtime error: %s: %lld must not be negative", operation, (long long)index);
        }
    } else if (problem == SIGIL_BAD_INDEX) {
        sigil_report_at(file, place, "Runtime error: %s: index %lld out of range for length %llu", operation,
                        (long long)index, (unsigned long long)length);
    } else {
        sigil_report_at(file, place, "Runtime error: %s: separator must not be empty", operation);
    }
    sigil_stop(1);
}

/* The same stop for the collections written in Sigil, in std.data.collections. Its position would be in std. */
void sigil_index_error(const sigil_string *operation, int64_t index, int64_t length) {
    sigil_runtime_error((const char *)sigil_string_bytes(operation), index, (uint64_t)length, SIGIL_BAD_INDEX, NULL, 0);
}
