#include "runtime_internal.h"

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

typedef void (*sigil_closure_destructor)(void *environment);

typedef struct {
    uint64_t refcount;
    sigil_closure_destructor destructor;
} sigil_closure_header;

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
