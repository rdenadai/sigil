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

void sigil_closure_release(void *environment) {
    free(environment);
}
