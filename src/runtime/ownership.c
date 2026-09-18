#include "runtime_internal.h"

uint64_t sigil_hash_string(const char *value) {
    uint64_t hash = 1469598103934665603ULL;
    if (value == NULL) return hash;
    while (*value != '\0') {
        hash ^= (uint8_t)*value++;
        hash *= 1099511628211ULL;
    }
    return hash;
}

void sigil_class_retain(void *object) {
    if (object != NULL) {
        ++((uint64_t *)object)[0];
    }
}

void sigil_class_release(void *object) {
    if (object != NULL && --((uint64_t *)object)[0] == 0) {
        void **vtable = ((void **)object)[1];
        if (vtable != NULL && vtable[0] != NULL) {
            ((void (*)(void *))vtable[0])(object);
        }
        free(object);
    }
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

typedef struct {
    uint64_t refcount;
    sigil_closure_destructor destructor;
} sigil_closure_header;

void *sigil_closure_alloc(uint64_t payload_size, sigil_closure_destructor destructor) {
    if (payload_size > SIZE_MAX - sizeof(sigil_closure_header)) {
        abort();
    }
    sigil_closure_header *header = malloc(sizeof(sigil_closure_header) + payload_size);
    if (header == NULL) {
        abort();
    }
    header->refcount = 1;
    header->destructor = destructor;
    return (char *)header + sizeof(sigil_closure_header);
}

static sigil_closure_header *sigil_closure_header_for(void *environment) {
    return (sigil_closure_header *)((char *)environment - sizeof(sigil_closure_header));
}

void sigil_closure_retain(void *environment) {
    if (environment != NULL) {
        ++sigil_closure_header_for(environment)->refcount;
    }
}

void sigil_closure_release(void *environment) {
    if (environment != NULL) {
        sigil_closure_header *header = sigil_closure_header_for(environment);
        if (--header->refcount == 0) {
            if (header->destructor != NULL) {
                header->destructor(environment);
            }
            free(header);
        }
    }
}
