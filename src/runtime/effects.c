#include "runtime_internal.h"

typedef struct sigil_effect_cleanup_context {
    sigil_effect_frame_action cleanup;
    void *context;
    struct sigil_effect_cleanup_context *next;
} sigil_effect_cleanup_context;

typedef struct sigil_effect_clone_entry {
    const void *source;
    void *copy;
    struct sigil_effect_clone_entry *next;
} sigil_effect_clone_entry;

typedef struct {
    sigil_effect_clone_entry **buckets;
    size_t capacity;
    size_t count;
} sigil_effect_clone_context;

typedef struct {
    void **items;
    size_t count;
    size_t capacity;
} sigil_effect_worklist;

/*
 * Generated frame callbacks report their children instead of visiting them, so
 * frame depth never grows the native stack. Each clone or release owns its list
 * and drains it before returning; a cleanup that starts another operation
 * therefore observes a finished frame graph.
 */
static _Thread_local sigil_effect_clone_context *active_clone;
static _Thread_local sigil_effect_worklist *clone_work;
static _Thread_local sigil_effect_worklist *release_work;

typedef union {
    struct {
        uint64_t size;
        uint64_t references;
        sigil_effect_frame_action retain;
        sigil_effect_frame_action release;
        sigil_effect_frame_action cleanup;
        sigil_effect_cleanup_context *cleanups;
        void *ancestor;
        void *release_next;
        sigil_effect_cleanup_context *release_cursor;
        sigil_effect_cleanup_context *release_current;
        size_t release_base;
        int release_phase;
    } fields;
    max_align_t alignment;
} sigil_effect_frame_header;

static sigil_effect_frame_header *header_for(const void *payload) {
    return ((sigil_effect_frame_header *)payload) - 1;
}

static void work_push(sigil_effect_worklist *work, void *item) {
    if (work->count == work->capacity) {
        if (work->capacity > SIZE_MAX / 2 / sizeof(*work->items)) sigil_abort_oom();
        size_t capacity = work->capacity == 0 ? 16 : work->capacity * 2;
        void **items = realloc(work->items, capacity * sizeof(*items));
        if (items == NULL) sigil_abort_oom();
        work->items = items;
        work->capacity = capacity;
    }
    work->items[work->count++] = item;
}

/* Items are popped from the end, so reverse a segment to keep its push order. */
static void work_reverse(sigil_effect_worklist *work, size_t base) {
    if (work->count - base < 2) return;
    for (size_t left = base, right = work->count - 1; left < right; ++left, --right) {
        void *item = work->items[left];
        work->items[left] = work->items[right];
        work->items[right] = item;
    }
}

static void run_retain(sigil_effect_frame_action retain, void *payload, sigil_effect_worklist *work) {
    sigil_effect_worklist *previous = clone_work;
    clone_work = work;
    retain(payload);
    clone_work = previous;
}

static void run_release(sigil_effect_frame_action release, void *payload, sigil_effect_worklist *work) {
    sigil_effect_worklist *previous = release_work;
    release_work = work;
    release(payload);
    release_work = previous;
}

/* Cleanups run user code, which must not join the operation that triggered it. */
static void run_cleanup(sigil_effect_frame_action cleanup, void *payload) {
    sigil_effect_clone_context *previous_clone = active_clone;
    sigil_effect_worklist *previous_clone_work = clone_work;
    sigil_effect_worklist *previous_release_work = release_work;
    active_clone = NULL;
    clone_work = NULL;
    release_work = NULL;
    cleanup(payload);
    active_clone = previous_clone;
    clone_work = previous_clone_work;
    release_work = previous_release_work;
}

static size_t clone_bucket(const void *source, size_t capacity) {
    uintptr_t hash = (uintptr_t)source >> 4;
    hash ^= hash >> 16;
    hash *= 0x9e3779b1u;
    hash ^= hash >> 16;
    return (size_t)hash & (capacity - 1);
}

static sigil_effect_clone_entry *clone_find(sigil_effect_clone_context *context, const void *source) {
    if (context->capacity == 0) return NULL;
    for (sigil_effect_clone_entry *entry = context->buckets[clone_bucket(source, context->capacity)]; entry != NULL;
         entry = entry->next) {
        if (entry->source == source) return entry;
    }
    return NULL;
}

static void clone_insert(sigil_effect_clone_context *context, const void *source, void *copy) {
    if (context->count >= context->capacity - context->capacity / 4) {
        if (context->capacity > SIZE_MAX / 2 / sizeof(*context->buckets)) sigil_abort_oom();
        size_t capacity = context->capacity == 0 ? 64 : context->capacity * 2;
        sigil_effect_clone_entry **buckets = calloc(capacity, sizeof(*buckets));
        if (buckets == NULL) sigil_abort_oom();
        for (size_t i = 0; i < context->capacity; ++i) {
            sigil_effect_clone_entry *entry = context->buckets[i];
            while (entry != NULL) {
                sigil_effect_clone_entry *next = entry->next;
                size_t index = clone_bucket(entry->source, capacity);
                entry->next = buckets[index];
                buckets[index] = entry;
                entry = next;
            }
        }
        free(context->buckets);
        context->buckets = buckets;
        context->capacity = capacity;
    }
    sigil_effect_clone_entry *entry = malloc(sizeof(*entry));
    if (entry == NULL) sigil_abort_oom();
    size_t index = clone_bucket(source, context->capacity);
    *entry = (sigil_effect_clone_entry){.source = source, .copy = copy, .next = context->buckets[index]};
    context->buckets[index] = entry;
    ++context->count;
}

void *sigil_effect_frame_new_owned(const void *source, uint64_t size, sigil_effect_frame_action retain,
                                   sigil_effect_frame_action release) {
    if (size > SIZE_MAX - sizeof(sigil_effect_frame_header) || (size != 0 && source == NULL)) {
        sigil_abort_oom();
    }
    sigil_effect_frame_header *frame = malloc(sizeof(*frame) + (size_t)size);
    if (frame == NULL) sigil_abort_oom();
    frame->fields.size = size;
    frame->fields.references = 1;
    frame->fields.retain = retain;
    frame->fields.release = release;
    frame->fields.cleanup = NULL;
    frame->fields.cleanups = NULL;
    frame->fields.ancestor = NULL;
    void *payload = frame + 1;
    if (size != 0) memcpy(payload, source, (size_t)size);
    return payload;
}

void *sigil_effect_frame_new(const void *source, uint64_t size, sigil_effect_frame_action retain,
                             sigil_effect_frame_action release) {
    void *payload = sigil_effect_frame_new_owned(source, size, retain, release);
    if (retain != NULL) {
        sigil_effect_worklist work = {0};
        run_retain(retain, payload, &work);
        for (size_t i = 0; i < work.count; ++i) {
            void **slot = work.items[i];
            *slot = sigil_effect_frame_clone(*slot);
        }
        free(work.items);
    }
    return payload;
}

/* Every item is a slot that still holds the source frame to clone into it. */
static void clone_slots(sigil_effect_clone_context *context, sigil_effect_worklist *work) {
    while (work->count != 0) {
        void **slot = work->items[--work->count];
        void *source = *slot;
        if (source == NULL) continue;
        sigil_effect_clone_entry *entry = clone_find(context, source);
        if (entry != NULL) {
            *slot = sigil_effect_frame_hold(entry->copy);
            continue;
        }
        sigil_effect_frame_header *frame = header_for(source);
        void *copy = sigil_effect_frame_new_owned(source, frame->fields.size, frame->fields.retain, frame->fields.release);
        clone_insert(context, source, copy);
        *slot = copy;
        size_t base = work->count;
        if (frame->fields.retain != NULL) run_retain(frame->fields.retain, copy, work);
        sigil_effect_frame_header *cloned_frame = header_for(copy);
        cloned_frame->fields.ancestor = frame->fields.ancestor;
        work_push(work, &cloned_frame->fields.ancestor);
        cloned_frame->fields.cleanup = frame->fields.cleanup;
        sigil_effect_cleanup_context **tail = &cloned_frame->fields.cleanups;
        for (sigil_effect_cleanup_context *cleanup = frame->fields.cleanups; cleanup != NULL; cleanup = cleanup->next) {
            sigil_effect_cleanup_context *cloned = malloc(sizeof(*cloned));
            if (cloned == NULL) sigil_abort_oom();
            *cloned = (sigil_effect_cleanup_context){.cleanup = cleanup->cleanup, .context = cleanup->context};
            *tail = cloned;
            tail = &cloned->next;
            work_push(work, &cloned->context);
        }
        work_reverse(work, base);
    }
}

void *sigil_effect_frame_clone(const void *payload) {
    if (payload == NULL) return NULL;
    sigil_effect_clone_context root = {0};
    int is_root = active_clone == NULL;
    if (is_root) active_clone = &root;
    sigil_effect_worklist work = {0};
    void *copy = (void *)payload;
    work_push(&work, &copy);
    clone_slots(active_clone, &work);
    free(work.items);
    if (is_root) {
        for (size_t i = 0; i < root.capacity; ++i) {
            sigil_effect_clone_entry *entry = root.buckets[i];
            while (entry != NULL) {
                sigil_effect_clone_entry *next = entry->next;
                free(entry);
                entry = next;
            }
        }
        free(root.buckets);
        active_clone = NULL;
    }
    return copy;
}

void sigil_effect_frame_defer_clone(void **slot) {
    if (clone_work != NULL) {
        work_push(clone_work, slot);
    } else {
        *slot = sigil_effect_frame_clone(*slot);
    }
}

void sigil_effect_frame_retain(void *payload) {
    sigil_effect_frame_hold(payload);
}

/* A new frame holds the shared one; a clone gets the copy that belongs to the cloned graph. */
void sigil_effect_frame_defer_share(void **slot) {
    if (active_clone != NULL) {
        sigil_effect_frame_defer_clone(slot);
    } else {
        sigil_effect_frame_retain(*slot);
    }
}

void sigil_effect_frame_defer_release(void *payload) {
    if (payload == NULL) return;
    if (release_work != NULL) {
        work_push(release_work, payload);
    } else {
        sigil_effect_frame_release(payload);
    }
}

void sigil_effect_frame_set_cleanup(void *payload, sigil_effect_frame_action cleanup) {
    header_for(payload)->fields.cleanup = cleanup;
}

void sigil_effect_frame_set_cleanup_context(void *payload, sigil_effect_frame_action cleanup, void *context) {
    sigil_effect_cleanup_context *entry = malloc(sizeof(*entry));
    if (entry == NULL) sigil_abort_oom();
    entry->cleanup = cleanup;
    entry->context = context;
    entry->next = NULL;
    sigil_effect_cleanup_context **slot = &header_for(payload)->fields.cleanups;
    while (*slot != NULL) slot = &(*slot)->next;
    *slot = entry;
}

void sigil_effect_frame_discard_cleanup_context(void *payload, sigil_effect_frame_action cleanup) {
    sigil_effect_cleanup_context **slot = &header_for(payload)->fields.cleanups;
    while (*slot != NULL && (*slot)->cleanup != cleanup) slot = &(*slot)->next;
    if (*slot == NULL) abort();
    sigil_effect_cleanup_context *entry = *slot;
    *slot = entry->next;
    sigil_effect_frame_release(entry->context);
    free(entry);
}

void sigil_effect_frame_transfer_cleanup_context(void *source, void *destination) {
    if (source == NULL || destination == NULL || source == destination) return;
    sigil_effect_cleanup_context *pending = header_for(source)->fields.cleanups;
    if (pending == NULL) return;
    sigil_effect_cleanup_context **slot = &header_for(destination)->fields.cleanups;
    while (*slot != NULL) slot = &(*slot)->next;
    *slot = pending;
    header_for(source)->fields.cleanups = NULL;
}

void sigil_effect_frame_clear_cleanup(void *payload) {
    if (payload == NULL) return;
    header_for(payload)->fields.cleanup = NULL;
}

void *sigil_effect_frame_hold(void *payload) {
    if (payload == NULL) return NULL;
    sigil_effect_frame_header *frame = header_for(payload);
    if (frame->fields.references == UINT64_MAX) sigil_abort_oom();
    ++frame->fields.references;
    return payload;
}

void sigil_effect_frame_set_ancestor(void *payload, void *ancestor) {
    sigil_effect_frame_header *frame = header_for(payload);
    void *previous = frame->fields.ancestor;
    frame->fields.ancestor = sigil_effect_frame_hold(ancestor);
    sigil_effect_frame_release(previous);
}

void sigil_effect_frame_release(void *payload) {
    sigil_effect_frame_header *pending = NULL;
    sigil_effect_worklist work = {0};
    for (;;) {
        if (payload != NULL) {
            sigil_effect_frame_header *frame = header_for(payload);
            if (--frame->fields.references == 0) {
                if (frame->fields.cleanup != NULL) run_cleanup(frame->fields.cleanup, payload);
                frame->fields.release_next = pending;
                frame->fields.release_cursor = frame->fields.cleanups;
                frame->fields.release_current = NULL;
                frame->fields.release_phase = 0;
                pending = frame;
            }
            payload = NULL;
            continue;
        }
        if (pending == NULL) break;
        sigil_effect_frame_header *frame = pending;
        if (frame->fields.release_current != NULL) {
            free(frame->fields.release_current);
            frame->fields.release_current = NULL;
        }
        sigil_effect_cleanup_context *entry = frame->fields.release_cursor;
        if (entry != NULL) {
            frame->fields.release_cursor = entry->next;
            run_cleanup(entry->cleanup, entry->context);
            frame->fields.release_current = entry;
            payload = entry->context;
            continue;
        }
        if (frame->fields.release_phase == 0) {
            frame->fields.release_base = work.count;
            if (frame->fields.release != NULL) run_release(frame->fields.release, frame + 1, &work);
            work_reverse(&work, frame->fields.release_base);
            frame->fields.release_phase = 1;
        }
        if (frame->fields.release_phase == 1) {
            if (work.count > frame->fields.release_base) {
                payload = work.items[--work.count];
                continue;
            }
            frame->fields.release_phase = 2;
            payload = frame->fields.ancestor;
            continue;
        }
        pending = frame->fields.release_next;
        free(frame);
    }
    free(work.items);
}

struct sigil_effect_parked {
    void *frame;
};

sigil_effect_parked *sigil_effect_frame_park(void *payload) {
    if (payload == NULL) return NULL;
    sigil_effect_parked *parked = malloc(sizeof(*parked));
    if (parked == NULL) sigil_abort_oom();
    parked->frame = sigil_effect_frame_hold(payload);
    return parked;
}

void *sigil_effect_frame_wake(sigil_effect_parked *parked) {
    if (parked == NULL) return NULL;
    void *frame = parked->frame;
    parked->frame = NULL;
    return frame;
}

void sigil_effect_frame_park_release(sigil_effect_parked *parked) {
    if (parked == NULL) return;
    sigil_effect_frame_release(parked->frame);
    free(parked);
}
