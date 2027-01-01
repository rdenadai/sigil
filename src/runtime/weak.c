/* The cells of std.language.weak: one for each object that a Weak refers to, with its address until it is gone.

   A flag in the count of an object tells that it has a cell, so an object without one pays nothing. A table leads from
   the object to the cell. Objects do not leave their thread, so each thread has a table of its own, without locks. */

#include "runtime_internal.h"

typedef struct sigil_weak_cell {
    uint64_t references;
    void *object;
    /* The number that identifies the object, which its frozen copies share. */
    uint64_t identity;
    struct sigil_weak_cell *next;
} sigil_weak_cell;

static SIGIL_THREAD_LOCAL struct {
    sigil_weak_cell **buckets;
    uint64_t capacity;
    uint64_t count;
} cells;

static sigil_weak_cell **bucket_of(const void *object) {
    /* The low bits of an address are always zero. */
    uint64_t mixed = (uint64_t)((uintptr_t)object >> 4) * UINT64_C(0x9E3779B97F4A7C15);
    return &cells.buckets[(mixed >> 32) & (cells.capacity - 1)];
}

static void grow(void) {
    sigil_weak_cell **old = cells.buckets;
    uint64_t old_capacity = cells.capacity;
    cells.capacity = old_capacity == 0 ? 16 : old_capacity * 2;
    cells.buckets = calloc((size_t)cells.capacity, sizeof(*cells.buckets));
    if (cells.buckets == NULL) sigil_abort_oom();
    for (uint64_t index = 0; index < old_capacity; ++index) {
        for (sigil_weak_cell *cell = old[index]; cell != NULL;) {
            sigil_weak_cell *next = cell->next, **bucket = bucket_of(cell->object);
            cell->next = *bucket;
            *bucket = cell;
            cell = next;
        }
    }
    free(old);
}

static void leave_table(sigil_weak_cell *cell) {
    sigil_weak_cell **place = bucket_of(cell->object);
    while (*place != cell) place = &(*place)->next;
    *place = cell->next;
    cell->object = NULL;
    if (--cells.count == 0) {
        free(cells.buckets);
        cells.buckets = NULL;
        cells.capacity = 0;
    }
}

/* The cell of an object, with a reference to it. */
sigil_weak_cell *sigil_weak_cell_of(void *object) {
    uint64_t *header = object;
    if (*header & SIGIL_CLASS_WATCHED) {
        sigil_weak_cell *cell = *bucket_of(object);
        while (cell->object != object) cell = cell->next;
        ++cell->references;
        return cell;
    }
    if (cells.count >= cells.capacity) grow();
    sigil_weak_cell *cell = malloc(sizeof(*cell)), **bucket = bucket_of(object);
    if (cell == NULL) sigil_abort_oom();
    /* An object starts with its count, its vtable and its number. */
    *cell = (sigil_weak_cell){1, object, header[2], *bucket};
    *bucket = cell;
    ++cells.count;
    *header |= SIGIL_CLASS_WATCHED;
    return cell;
}

/* The object with a reference to it, or NULL when it is gone. */
void *sigil_weak_object(const sigil_weak_cell *cell) {
    sigil_class_retain(cell->object);
    return cell->object;
}

int64_t sigil_weak_identity(const sigil_weak_cell *cell) {
    return (int64_t)cell->identity;
}

/* The last reference to an object ended. */
void sigil_weak_clear(void *object) {
    sigil_weak_cell *cell = *bucket_of(object);
    while (cell->object != object) cell = cell->next;
    leave_table(cell);
}

void sigil_weak_cell_retain(sigil_weak_cell *cell) {
    if (cell != NULL) ++cell->references;
}

void sigil_weak_cell_release(sigil_weak_cell *cell) {
    if (cell == NULL || --cell->references != 0) return;
    if (cell->object != NULL) {
        *(uint64_t *)cell->object &= ~SIGIL_CLASS_WATCHED;
        leave_table(cell);
    }
    free(cell);
}
