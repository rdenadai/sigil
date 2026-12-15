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
    struct sigil_effect_clone_entry *pending;
    sigil_effect_cleanup_context *cleanup;
    sigil_effect_cleanup_context *cloned_cleanup;
    sigil_effect_cleanup_context **slot;
    int phase;
} sigil_effect_clone_entry;

typedef struct {
    sigil_effect_clone_entry **buckets;
    size_t capacity;
    size_t count;
} sigil_effect_clone_context;

static _Thread_local sigil_effect_clone_context *active_clone;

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
        int release_phase;
    } fields;
    max_align_t alignment;
} sigil_effect_frame_header;

static sigil_effect_frame_header *header_for(const void *payload) {
    return ((sigil_effect_frame_header *)payload) - 1;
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

static sigil_effect_clone_entry *clone_insert(sigil_effect_clone_context *context, const void *source, void *copy) {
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
    return entry;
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
    if (retain != NULL) retain(payload);
    return payload;
}

void *sigil_effect_frame_clone(const void *payload) {
    if (payload == NULL) return NULL;
    static _Thread_local sigil_effect_clone_context root;
    int is_root = active_clone == NULL;
    if (is_root) active_clone = &root;
    sigil_effect_clone_entry *pending = NULL;
    void *copy = NULL;
    for (;;) {
        if (payload != NULL) {
            sigil_effect_clone_entry *entry = clone_find(active_clone, payload);
            if (entry != NULL) {
                copy = sigil_effect_frame_hold(entry->copy);
                payload = NULL;
                continue;
            }
            sigil_effect_frame_header *frame = header_for(payload);
            copy = sigil_effect_frame_new_owned(payload, frame->fields.size, frame->fields.retain, frame->fields.release);
            entry = clone_insert(active_clone, payload, copy);
            if (frame->fields.retain != NULL) frame->fields.retain(copy);
            entry->pending = pending;
            pending = entry;
            payload = frame->fields.ancestor;
            copy = NULL;
            continue;
        }
        if (pending == NULL) break;
        sigil_effect_clone_entry *entry = pending;
        sigil_effect_frame_header *frame = header_for(entry->source);
        sigil_effect_frame_header *cloned_frame = header_for(entry->copy);
        if (entry->phase == 0) {
            cloned_frame->fields.ancestor = copy;
            cloned_frame->fields.cleanup = frame->fields.cleanup;
            entry->cleanup = frame->fields.cleanups;
            entry->slot = &cloned_frame->fields.cleanups;
            entry->phase = 1;
        } else if (entry->phase == 2) {
            entry->cloned_cleanup->context = copy;
            entry->cloned_cleanup->next = NULL;
            *entry->slot = entry->cloned_cleanup;
            entry->slot = &entry->cloned_cleanup->next;
            entry->cleanup = entry->cleanup->next;
            entry->phase = 1;
        }
        if (entry->cleanup != NULL) {
            entry->cloned_cleanup = malloc(sizeof(*entry->cloned_cleanup));
            if (entry->cloned_cleanup == NULL) sigil_abort_oom();
            entry->cloned_cleanup->cleanup = entry->cleanup->cleanup;
            entry->phase = 2;
            payload = entry->cleanup->context;
            copy = NULL;
            continue;
        }
        pending = entry->pending;
        copy = entry->copy;
    }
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
        root = (sigil_effect_clone_context){0};
        active_clone = NULL;
    }
    return copy;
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
    for (;;) {
        if (payload != NULL) {
            sigil_effect_frame_header *frame = header_for(payload);
            if (--frame->fields.references == 0) {
                if (frame->fields.cleanup != NULL) frame->fields.cleanup(payload);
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
            entry->cleanup(entry->context);
            frame->fields.release_current = entry;
            payload = entry->context;
            continue;
        }
        if (frame->fields.release_phase == 0) {
            if (frame->fields.release != NULL) frame->fields.release(frame + 1);
            frame->fields.release_phase = 1;
            payload = frame->fields.ancestor;
            continue;
        }
        pending = frame->fields.release_next;
        free(frame);
    }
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
