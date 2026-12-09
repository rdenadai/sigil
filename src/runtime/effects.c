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
    sigil_effect_clone_entry *entries;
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
    } fields;
    max_align_t alignment;
} sigil_effect_frame_header;

static sigil_effect_frame_header *header_for(const void *payload) {
    return ((sigil_effect_frame_header *)payload) - 1;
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
    sigil_effect_clone_context root = {0};
    int is_root = active_clone == NULL;
    if (is_root) active_clone = &root;
    for (sigil_effect_clone_entry *entry = active_clone->entries; entry != NULL; entry = entry->next) {
        if (entry->source == payload) return sigil_effect_frame_hold(entry->copy);
    }
    sigil_effect_frame_header *frame = header_for(payload);
    void *copy = sigil_effect_frame_new_owned(payload, frame->fields.size, frame->fields.retain, frame->fields.release);
    sigil_effect_clone_entry *entry = malloc(sizeof(*entry));
    if (entry == NULL) sigil_abort_oom();
    *entry = (sigil_effect_clone_entry){payload, copy, active_clone->entries};
    active_clone->entries = entry;
    if (frame->fields.retain != NULL) frame->fields.retain(copy);
    header_for(copy)->fields.ancestor = sigil_effect_frame_clone(frame->fields.ancestor);
    header_for(copy)->fields.cleanup = frame->fields.cleanup;
    sigil_effect_cleanup_context **slot = &header_for(copy)->fields.cleanups;
    for (sigil_effect_cleanup_context *entry = frame->fields.cleanups; entry != NULL; entry = entry->next) {
        sigil_effect_cleanup_context *cloned = malloc(sizeof(*cloned));
        if (cloned == NULL) sigil_abort_oom();
        cloned->cleanup = entry->cleanup;
        cloned->context = sigil_effect_frame_clone(entry->context);
        cloned->next = NULL;
        *slot = cloned;
        slot = &cloned->next;
    }
    if (is_root) {
        for (entry = root.entries; entry != NULL;) {
            sigil_effect_clone_entry *next = entry->next;
            free(entry);
            entry = next;
        }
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
    if (payload == NULL) return;
    sigil_effect_frame_header *frame = header_for(payload);
    if (--frame->fields.references != 0) return;
    if (frame->fields.cleanup != NULL) frame->fields.cleanup(payload);
    for (sigil_effect_cleanup_context *entry = frame->fields.cleanups; entry != NULL;) {
        sigil_effect_cleanup_context *next = entry->next;
        entry->cleanup(entry->context);
        sigil_effect_frame_release(entry->context);
        free(entry);
        entry = next;
    }
    if (frame->fields.release != NULL) frame->fields.release(payload);
    sigil_effect_frame_release(frame->fields.ancestor);
    free(frame);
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
